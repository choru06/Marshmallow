// SPDX-License-Identifier: GPL-3.0-or-later
//! Scene composition, frame callbacks and PNG screenshots, generic over the
//! renderer so the GLES (winit) and pixman (headless) backends share it.
//
// Frame-callback / presentation-feedback helpers adapted from Smithay's anvil
// `state.rs` (MIT); see PROVENANCE.md.

mod cursor;
pub(crate) mod backdrop;
mod backdrop_origins;
pub(crate) mod gles_blur;
pub(crate) mod rounded_clip;
pub(crate) mod screencopy_target;
use rounded_clip::ClipRenderer;
pub use cursor::CursorPaint;

use std::{cell::RefCell, collections::HashMap, fs::File, io::BufWriter, path::Path, time::{Duration, Instant}};

use smithay::{
    backend::{
        allocator::Fourcc,
        renderer::{
            damage::OutputDamageTracker,
            element::{
                default_primary_scanout_output_compare, surface::render_elements_from_surface_tree,
                surface::WaylandSurfaceRenderElement, solid::SolidColorRenderElement,
                memory::MemoryRenderBufferRenderElement,
                render_elements, AsRenderElements, Element as RenderElementInfo, RenderElement, Id, Kind, RenderElementStates,
                utils::{CropRenderElement, Relocate, RelocateRenderElement, RescaleRenderElement},
                texture::TextureRenderElement,
            },
            utils::CommitCounter, Color32F, ExportMem, ImportAll, ImportMem, Offscreen, Renderer, Texture,
        },
    },
    desktop::{
        layer_map_for_output,
        utils::{
            send_frames_surface_tree, surface_presentation_feedback_flags_from_states,
            surface_primary_scanout_output, update_surface_primary_scanout_output,
            with_surfaces_surface_tree, take_presentation_feedback_surface_tree, OutputPresentationFeedback,
        },
        Space, Window,
    },
    output::Output,
    input::pointer::CursorIcon,
    reexports::wayland_server::{protocol::wl_surface::WlSurface, Resource},
    utils::{Buffer, Logical, Physical, Point, Rectangle, Scale, Size, Transform},
    wayland::{
        dmabuf::DmabufFeedback,
        fractional_scale::with_fractional_scale, session_lock::LockSurface,
        seat::WaylandFocus,
        shell::wlr_layer::Layer,
    },
};

/// Clear colour behind everything (a dark "marshmallow night" plum).
pub const CLEAR_COLOR: Color32F = Color32F::new(0.12, 0.10, 0.14, 1.0);
/// What a locked session shows where no lock surface has been drawn yet.
pub const LOCKED_COLOR: Color32F = Color32F::new(0.0, 0.0, 0.0, 1.0);

/// Everything visible on one output, borrowed from the compositor state.
/// Owned window handles avoid borrowing all of State during backend render.
/// Only one render instance of the dragged client's surfaces is emitted.
pub(crate) struct StripRenderPreview {
    pub geometry: crate::wm::geometry::StripDragPreview,
    pub dragged: Window,
    pub offsets: Vec<(Window, i32)>,
}

#[derive(Default)]
pub(crate) struct WindowFadeScene {
    pub entering: Vec<(Window, f32)>,
    pub leaving: Vec<LeavingWindow>,
    pub workspace: Option<WorkspaceScene>,
    pub modal_dim: Option<ModalDimScene>,
}

pub(crate) struct LeavingWindow {
    pub window: Window,
    pub rect: Rectangle<i32, Logical>,
    pub alpha: f32,
    /// Horizontal workspace-glide displacement in logical pixels.
    pub dx: i32,
}

/// Pose of the live windows of the workspace being entered.
pub(crate) struct WorkspaceScene {
    pub incoming_dx: i32,
    pub incoming_alpha: f32,
}

/// Scrim drawn over the parent's visual frame (including negotiated SSD).
pub(crate) struct ModalDimScene {
    pub parent: Window,
    pub rect: Rectangle<i32, Logical>,
    pub id: Id,
    pub commit: CommitCounter,
    pub color: [f32; 4],
}

pub struct Scene<'a> {
    pub output: &'a Output,
    pub space: &'a Space<Window>,
    /// Primary output area left after exclusive zones; the primary
    /// output's scrolling layout is laid out in it.
    pub usable: Rectangle<i32, Logical>,
    /// Transient offset of the primary output's scrolling layout.
    pub viewport_offset: i32,
    /// Tiles of other outputs' scrolling layouts with the usable area and
    /// transient offset of their own layout.
    pub(crate) secondary_strips: Vec<(Window, Rectangle<i32, Logical>, i32)>,
    pub(crate) strip_settle_offsets: Vec<(Window, i32)>,
    pub(crate) window_fades: WindowFadeScene,
    pub(crate) close_frames: Vec<crate::snapshot::CloseFrame>,
    /// Visible windows bottom to top.
    pub windows: Vec<&'a Window>,
    /// Active fullscreen root and its visible transient descendants, in stack
    /// order. Draw this family above the top layer and below the overlay layer.
    pub fullscreen: Vec<&'a Window>,
    /// `Some` while the session is locked (or being locked).
    pub lock: Option<Option<&'a LockSurface>>,
    /// Client cursor surface and the position of its top-left corner.
    pub cursor: Option<(&'a WlSurface, Point<i32, Logical>)>,
    /// Confined named cursor and its exact guest hotspot position.
    pub named_cursor: Option<(CursorIcon, Point<f64, Logical>)>,
    pub cursor_paint: &'a CursorPaint,
    pub cursor_size: i32,
    pub cursor_theme: Option<&'a str>,
    pub dnd_icon: Option<(&'a WlSurface, Point<i32, Logical>)>,
    pub previews: [Option<(Rectangle<i32, Logical>, &'a PreviewPaint)>; 2],
    pub assist_cards: Vec<crate::wm::snap_assist::Card<Window>>,
    pub thumbnail_paint: &'a ThumbnailPaint,
    pub overview: Option<(&'a crate::overview::Overview<Window>, &'a OverviewPaint)>,
    pub overview_exit: Option<(&'a OverviewExit, &'a OverviewPaint)>,
    pub(crate) strip_preview: Option<(StripRenderPreview, &'a PreviewPaint, &'a PreviewPaint)>,
    pub(crate) wallpaper: Option<&'a crate::wallpaper::WallpaperPaint>,
    pub(crate) focus_ring: Option<(&'a crate::focus_ring::FocusRingPaint, &'a crate::focus_ring::AppearanceConfig, Option<Window>)>,
    pub(crate) ssd_titlebars: Option<&'a crate::ssd::Titlebars>,
    pub(crate) ssd_hover: Option<(Window, crate::ssd::SsdButton)>,
    /// Live Alt+Tab HUD, drawn above windows and Top layers. Only the output
    /// the HUD opened on has one.
    pub(crate) switcher: Option<(&'a crate::switcher::WindowSwitcher, &'a crate::switcher::SwitcherPaint)>,
    /// Frosted OSD capsule with its current fade opacity and the usable area
    /// of the output it appeared on, above windows and below the cursor.
    /// Only that output has one.
    pub(crate) osd: Option<(&'a crate::osd::OsdKind, &'a crate::osd::OsdPaint, f32, Rectangle<i32, Logical>)>,
    /// Frosted drag-snap drop zone, drawn just beneath the dragged window.
    pub(crate) drop_preview: Option<(Window, Rectangle<i32, Logical>)>,
    /// Accessibility magnification and the global pointer it is centred on.
    pub(crate) zoom: Option<(f64, Point<f64, Logical>)>,
}

impl<'a> Scene<'a> {
    /// Pointer overlays use exactly the same visibility policy for drawing,
    /// primary output attribution, frame callbacks and presentation feedback.
    fn pointer_overlays(&self) -> [Option<(&'a WlSurface, Point<i32, Logical>)>; 2] {
        let cursor = self.cursor.filter(|(surface, _)| surface.is_alive());
        if let Some(lock) = self.lock {
            let cursor = cursor.filter(|(surface, _)| lock.is_some_and(|lock|
                surface.client().zip(lock.wl_surface().client())
                    .is_some_and(|(cursor, locker)| cursor.id() == locker.id())));
            return [cursor, None];
        }
        if self.overview.is_some() {
            return [None, None];
        }
        [cursor, self.dnd_icon.filter(|(surface, _)| surface.is_alive())]
    }

    pub fn clear_color(&self) -> Color32F {
        if self.lock.is_some() {
            LOCKED_COLOR
        } else {
            self.focus_ring
                .as_ref()
                .map_or(CLEAR_COLOR, |(_, appearance, _)| appearance.background_clear_color())
        }
    }
}

render_elements! {
    /// The elements a window's root surface can take: only these are clipped.
    pub ClipInner<R> where R: ImportAll + ImportMem + ClipRenderer, R::TextureId: 'static;
    Surface=WaylandSurfaceRenderElement<R>,
    Clipped=CropRenderElement<WaylandSurfaceRenderElement<R>>,
    Scaled=RescaleRenderElement<WaylandSurfaceRenderElement<R>>,
    SsdClient=CropRenderElement<RescaleRenderElement<CropRenderElement<WaylandSurfaceRenderElement<R>>>>,
}

render_elements! {
    pub SceneElement<R> where R: ImportAll + ImportMem + ClipRenderer, R::TextureId: 'static;
    Rounded=rounded_clip::RoundedClip<ClipInner<R>>,
    Surface=WaylandSurfaceRenderElement<R>,
    Clipped=CropRenderElement<WaylandSurfaceRenderElement<R>>,
    Scaled=RescaleRenderElement<WaylandSurfaceRenderElement<R>>,
    Preview=SolidColorRenderElement,
    Label=MemoryRenderBufferRenderElement<R>,
    Titlebar=CropRenderElement<RelocateRenderElement<RescaleRenderElement<MemoryRenderBufferRenderElement<R>>>>,
    SsdClient=CropRenderElement<RescaleRenderElement<CropRenderElement<WaylandSurfaceRenderElement<R>>>>,
    SsdOverlay=CropRenderElement<RescaleRenderElement<WaylandSurfaceRenderElement<R>>>,
    Backdrop=backdrop::BackdropElement<R>,
    Thumbnail=CropRenderElement<RelocateRenderElement<RescaleRenderElement<WaylandSurfaceRenderElement<R>>>>,
    AssistThumbnail=ThumbnailElement<R>,
    Snapshot=TextureRenderElement<R::TextureId>,
}

type Element<R> = WaylandSurfaceRenderElement<R>;
type Fitted<E> = CropRenderElement<RelocateRenderElement<RescaleRenderElement<CropRenderElement<E>>>>;
type ThumbnailElement<R> = ThumbnailCopy<Fitted<Element<R>>>;
const MAX_THUMBNAIL_ELEMENTS: usize = 48;

/// The same surface can be visible in both its real window and the chooser.
/// Use a separate render identity and do not offer transformed copies for
/// direct scanout or client presentation feedback.
pub struct ThumbnailCopy<E> {
    id: Id,
    element: E,
}
impl<E: RenderElementInfo> RenderElementInfo for ThumbnailCopy<E> {
    fn id(&self) -> &Id { &self.id }
    fn current_commit(&self) -> CommitCounter { self.element.current_commit() }
    fn src(&self) -> Rectangle<f64, Buffer> { self.element.src() }
    fn geometry(&self, scale: Scale<f64>) -> Rectangle<i32, Physical> { self.element.geometry(scale) }
    fn transform(&self) -> Transform { self.element.transform() }
    fn alpha(&self) -> f32 { self.element.alpha() }
}
impl<R: Renderer, E: RenderElement<R>> RenderElement<R> for ThumbnailCopy<E> {
    fn draw(&self, frame: &mut R::Frame<'_, '_>, src: Rectangle<f64, Buffer>,
        dst: Rectangle<i32, Physical>, damage: &[Rectangle<i32, Physical>],
        opaque: &[Rectangle<i32, Physical>]) -> Result<(), R::Error> {
        self.element.draw(frame, src, dst, damage, opaque)
    }
}

pub struct ThumbnailPaint {
    ids: RefCell<HashMap<Id, Id>>,
    backgrounds: [Id; crate::wm::snap_assist::MAX_CARDS],
    selected: PreviewPaint,
}
impl Default for ThumbnailPaint {
    fn default() -> Self {
        Self { ids: RefCell::new(HashMap::new()), backgrounds: std::array::from_fn(|_| Id::new()),
            selected: PreviewPaint::candidate() }
    }
}
impl ThumbnailPaint {
    fn elements<R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer>(&self, renderer: &mut R, scene: &Scene<'_>, scale: Scale<f64>)
        -> Vec<SceneElement<R>>
    where R::TextureId: Clone + Texture + Send + 'static {
        // Every output's scene shares this paint, but only the output the
        // chooser is on has cards. The others must not reset the identities,
        // or that output would repaint its cards on every frame.
        if scene.assist_cards.is_empty() {
            return Vec::new();
        }
        let mut previous = std::mem::take(&mut *self.ids.borrow_mut());
        let mut next = HashMap::new();
        let mut result = Vec::new();
        for (i, card) in scene.assist_cards.iter().take(self.backgrounds.len()).enumerate() {
            let Some(outer) = preview_physical_rect(card.rect, scale) else { continue; };
            if outer.size.w <= 12 || outer.size.h <= 12 { continue; }
            let inner = Rectangle::new((outer.loc.x+6,outer.loc.y+6).into(),
                (outer.size.w-12,outer.size.h-12).into());
            if card.selected {
                result.extend(self.selected.elements::<R>(card.rect, scale));
            }
            if let Some(source) = preview_physical_rect(card.choice.source, scale) {
                let ratio = (f64::from(inner.size.w)/f64::from(source.size.w))
                    .min(f64::from(inner.size.h)/f64::from(source.size.h)).min(1.0);
                let dx = ((f64::from(inner.size.w)-f64::from(source.size.w)*ratio)/2.0).round() as i32;
                let dy = ((f64::from(inner.size.h)-f64::from(source.size.h)*ratio)/2.0).round() as i32;
                let offset = inner.loc.x.checked_add(dx).and_then(|x| x.checked_sub(source.loc.x))
                    .zip(inner.loc.y.checked_add(dy).and_then(|y| y.checked_sub(source.loc.y)));
                let Some(offset) = offset.map(Point::from) else { continue; };
                // Crop before and after scaling: decorations, child surfaces
                // and fractional rounding cannot escape the card.
                for element in window_elements(renderer, scene.space, &card.choice.window, scale, 1.0)
                    .into_iter().take(MAX_THUMBNAIL_ELEMENTS)
                {
                    let original = element.id().clone();
                    let Some(cropped) = CropRenderElement::from_element(element, scale, source) else { continue; };
                    let resized = RescaleRenderElement::from_element(cropped, source.loc, ratio);
                    let moved = RelocateRenderElement::from_element(resized, offset, Relocate::Relative);
                    let Some(fitted) = CropRenderElement::from_element(moved, scale, inner) else { continue; };
                    let id = previous.remove(&original).unwrap_or_else(Id::new);
                    next.insert(original, id.clone());
                    result.push(SceneElement::AssistThumbnail(ThumbnailCopy { id, element: fitted }));
                }
            }
            result.push(SolidColorRenderElement::new(self.backgrounds[i].clone(),outer,
                CommitCounter::default(),Color32F::new(0.14,0.12,0.16,1.0),Kind::Unspecified).into());
        }
        *self.ids.borrow_mut() = next;
        result
    }
}

// Stable identities let the damage tracker invalidate old and new bounds
// without allocating textures or invalidating the whole output every frame.
pub struct PreviewPaint {
    ids: [Id; 9],
    candidate: bool,
}

impl Default for PreviewPaint {
    fn default() -> Self {
        Self { ids: std::array::from_fn(|_| Id::new()), candidate: false }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum PreviewTone {
    Dark,
    Light,
    Fill,
}

impl PreviewTone {
    fn color(self) -> Color32F {
        // Neutral contrast rather than a hard-coded theme accent.
        // Color32F uses premultiplied RGBA.
        match self {
            Self::Dark => Color32F::new(0.0, 0.0, 0.0, 1.0),
            Self::Light => Color32F::new(1.0, 1.0, 1.0, 1.0),
            Self::Fill => Color32F::new(0.12, 0.12, 0.12, 0.12),
        }
    }
}

// Two high-contrast 2px outlines and a translucent interior. Every piece
// stays inside the exact target and does not overlap the other pieces.
fn preview_pieces(rect: Rectangle<i32, Logical>) -> Vec<(Rectangle<i32, Logical>, PreviewTone)> {
    let mut pieces = Vec::with_capacity(9);
    let (mut x, mut y, mut w, mut h) = (rect.loc.x, rect.loc.y, rect.size.w, rect.size.h);
    if w <= 0 || h <= 0 || x.checked_add(w).is_none() || y.checked_add(h).is_none() {
        return pieces;
    }
    for tone in [PreviewTone::Dark, PreviewTone::Light] {
        let t = 2.min(w / 3).min(h / 3);
        if t == 0 {
            pieces.push((Rectangle::new((x, y).into(), (w, h).into()), tone));
            return pieces;
        }
        for (px, py, pw, ph) in [(x, y, w, t), (x, y + h - t, w, t),
                                 (x, y + t, t, h - 2 * t), (x + w - t, y + t, t, h - 2 * t)] {
            pieces.push((Rectangle::new((px, py).into(), (pw, ph).into()), tone));
        }
        x += t;
        y += t;
        w -= 2 * t;
        h -= 2 * t;
    }
    if w > 0 && h > 0 {
        pieces.push((Rectangle::new((x, y).into(), (w, h).into()), PreviewTone::Fill));
    }
    pieces
}

// Reject invalid coordinates rather than relying on saturating float casts
// or overflowing i32 additions/subtractions in renderer geometry.
fn checked_scaled_coordinate(value: i32, factor: f64) -> Option<i32> {
    if !factor.is_finite() || factor <= 0.0 { return None; }
    let physical = (f64::from(value) * factor).round();
    if !(f64::from(i32::MIN)..=f64::from(i32::MAX)).contains(&physical) { return None; }
    Some(physical as i32)
}

fn checked_physical_point(point: Point<i32, Logical>, scale: Scale<f64>) -> Option<Point<i32, Physical>> {
    Some((checked_scaled_coordinate(point.x, scale.x)?,
        checked_scaled_coordinate(point.y, scale.y)?).into())
}

// Round absolute edges so neighbouring pieces meet at fractional scales.
fn preview_physical_rect(rect: Rectangle<i32, Logical>, scale: Scale<f64>) -> Option<Rectangle<i32, Physical>> {
    if rect.size.w <= 0 || rect.size.h <= 0 { return None; }
    let start = checked_physical_point(rect.loc, scale)?;
    let end = checked_physical_point(
        (rect.loc.x.checked_add(rect.size.w)?, rect.loc.y.checked_add(rect.size.h)?).into(), scale)?;
    let w = end.x.checked_sub(start.x)?;
    let h = end.y.checked_sub(start.y)?;
    if w <= 0 || h <= 0 { return None; }
    Some(Rectangle::new(start, (w, h).into()))
}

impl PreviewPaint {
    pub fn candidate() -> Self {
        Self { candidate: true, ..Self::default() }
    }

    fn elements<R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer>(&self, rect: Rectangle<i32, Logical>, scale: Scale<f64>) -> Vec<SceneElement<R>>
    where R::TextureId: 'static
    {
        preview_pieces(rect).into_iter().zip(&self.ids).filter_map(|((rect, tone), id)| {
            let geometry = preview_physical_rect(rect, scale)?;
            (geometry.size.w > 0 && geometry.size.h > 0).then(|| {
                let color = if self.candidate {
                    match tone {
                        PreviewTone::Light => Color32F::new(1.0, 0.72, 0.2, 1.0),
                        PreviewTone::Fill => Color32F::new(0.16, 0.10, 0.02, 0.18),
                        PreviewTone::Dark => tone.color(),
                    }
                } else { tone.color() };
                SolidColorRenderElement::new(id.clone(), geometry, CommitCounter::default(), color, Kind::Unspecified).into()
            })
        }).collect()
    }
}

fn surface_tree<R>(
    renderer: &mut R,
    surface: &WlSurface,
    location: Point<i32, Logical>,
    scale: Scale<f64>,
) -> Vec<Element<R>>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer,
    R::TextureId: Clone + Texture + Send + 'static,
{
    render_elements_from_surface_tree(
        renderer,
        surface,
        location.to_physical_precise_round(scale),
        scale,
        1.0,
        Kind::Unspecified,
    )
}

fn layer_elements<R>(renderer: &mut R, output: &Output, origin: Point<i32, Logical>, layer: Layer, scale: Scale<f64>, alpha: f32) -> Vec<Element<R>>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer,
    R::TextureId: Clone + Texture + Send + 'static,
{
    let map = layer_map_for_output(output);
    // `layers_on` yields bottom-to-top; render elements are front-to-back.
    let surfaces: Vec<_> = map.layers_on(layer).rev().cloned().collect();
    let mut elements = Vec::new();
    for surface in surfaces {
        let Some(geometry) = map.layer_geometry(&surface) else {
            continue;
        };
        elements.extend(surface.render_elements::<Element<R>>(
            renderer,
            (geometry.loc + origin).to_physical_precise_round(scale),
            scale,
            alpha,
        ));
    }
    elements
}

// Raw native elements are also used as thumbnail sources. Scene clipping and
// lifecycle opacity belong only to the native desktop pass below.
fn window_elements<R>(renderer: &mut R, space: &Space<Window>, window: &Window, scale: Scale<f64>, alpha: f32) -> Vec<Element<R>>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer,
    R::TextureId: Clone + Texture + Send + 'static,
{
    let Some(location) = space.element_location(window) else { return Vec::new(); };
    let Some(render_location) = native_root(location, window.geometry().loc, scale) else { return Vec::new(); };
    window.render_elements::<Element<R>>(renderer, render_location, scale, alpha)
}

/// Usable area and transient offset of the scrolling layout `window` is
/// laid out in. Windows outside a scrolling layout ignore both.
fn scene_strip(scene: &Scene<'_>, window: &Window) -> (Rectangle<i32, Logical>, i32) {
    scene.secondary_strips.iter().find(|(candidate, _, _)| candidate == window)
        .map_or((scene.usable, scene.viewport_offset), |(_, area, offset)| (*area, *offset))
}

fn scene_strip_area(scene: &Scene<'_>, window: &Window) -> Rectangle<i32, Logical> {
    scene_strip(scene, window).0
}

fn scene_window_offset(scene: &Scene<'_>, window: &Window) -> Option<i32> {
    let extra = scene.strip_preview.as_ref().and_then(|(preview, _, _)| {
        preview.offsets.iter().find(|(candidate, _)| candidate == window).map(|(_, offset)| *offset)
    }).unwrap_or_else(|| scene.strip_settle_offsets.iter()
        .find(|(candidate, _)| candidate == window).map_or(0, |(_, offset)| *offset));
    scene_strip(scene, window).1.checked_add(extra)
}

/// Displacement and opacity of a window on the workspace being entered.
/// Pinned windows travel with the user and never glide.
fn incoming_glide(scene: &Scene<'_>, window: &Window) -> (i32, f32) {
    match &scene.window_fades.workspace {
        Some(glide) if !crate::shell::is_window_pinned(window) => (glide.incoming_dx, glide.incoming_alpha),
        _ => (0, 1.0),
    }
}

/// Decorations use the same centred opening pose as the live surface tree.
fn opening_rect(rect: Rectangle<i32, Logical>, alpha: f32) -> Option<Rectangle<i32, Logical>> {
    let factor = f64::from(crate::wm::animation::open_scale(alpha));
    let w = (f64::from(rect.size.w) * factor).round().max(1.0) as i32;
    let h = (f64::from(rect.size.h) * factor).round().max(1.0) as i32;
    Some(Rectangle::new((rect.loc.x.checked_add((rect.size.w - w) / 2)?,
        rect.loc.y.checked_add((rect.size.h - h) / 2)?).into(), (w, h).into()))
}

/// Shared physical pivot for client trees and their explicit backdrop regions.
fn scene_opening_pose(scene: &Scene<'_>, window: &Window, location: Point<i32, Logical>, scale: Scale<f64>)
    -> Option<(Point<i32, Physical>, f64)>
{
    let offset = scene_window_offset(scene, window)?;
    if crate::shell::viewport_clip(window, scene_strip_area(scene, window), offset) != crate::wm::geometry::ViewportClip::Unrestricted {
        return None;
    }
    let factor = scene.window_fades.entering.iter().find(|(candidate, _)| candidate == window)
        .map(|(_, alpha)| crate::wm::animation::open_scale(*alpha))
        .filter(|factor| *factor < 1.0)?;
    let frame = crate::ssd::visual_frame_rect(Rectangle::new(location, window.geometry().size),
        crate::ssd::window_has_ssd(window, crate::shell::window_is_fullscreen(window)));
    let center = checked_physical_point((frame.loc.x.checked_add(frame.size.w / 2)?,
        frame.loc.y.checked_add(frame.size.h / 2)?).into(), scale)?;
    Some((center, f64::from(factor)))
}

fn scene_window_elements<R>(renderer: &mut R, scene: &Scene<'_>, window: &Window, scale: Scale<f64>, opacity: f32) -> Vec<SceneElement<R>>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer + rounded_clip::ClipRenderer,
    R::TextureId: Clone + Texture + Send + 'static,
{
    use crate::wm::geometry::ViewportClip;
    let Some(offset) = scene_window_offset(scene, window) else { return Vec::new(); };
    let clip = crate::shell::viewport_clip(window, scene_strip_area(scene, window), offset);
    if clip == ViewportClip::Hidden { return Vec::new(); }
    let Some(mut location) = scene.space.element_location(window) else { return Vec::new(); };
    let (glide_dx, glide_alpha) = incoming_glide(scene, window);
    let Some(x) = location.x
        .checked_add(crate::shell::viewport_render_offset(window, offset))
        .and_then(|x| x.checked_add(glide_dx)) else { return Vec::new(); };
    location.x = x;
    let Some(render_location) = native_root(location, window.geometry().loc, scale) else { return Vec::new(); };
    let inactive_dim = if scene.lock.is_none()
        && scene.overview.is_none()
        && !scene.fullscreen.contains(&window)
    {
        scene
            .focus_ring
            .as_ref()
            .filter(|(_, _, focused)| focused.as_ref() != Some(window))
            .map_or(1.0, |(_, appearance, _)| appearance.inactive_opacity)
    } else {
        1.0
    };
    let entering = scene.window_fades.entering.iter()
        .find(|(candidate, _)| candidate == window).map(|(_, alpha)| *alpha);
    let alpha = opacity
        * inactive_dim
        * glide_alpha
        * crate::shell::window_rule_opacity(window)
        * entering.unwrap_or(1.0);
    let elements = window.render_elements::<Element<R>>(renderer, render_location, scale, alpha);
    if crate::ssd::window_has_ssd(window, crate::shell::window_is_fullscreen(window)) {
        let client = Rectangle::new(location, window.geometry().size);
        let Some(client_crop) = preview_physical_rect(client, scale) else { return Vec::new(); };
        let Some(root) = window.wl_surface() else { return Vec::new(); };
        let root_id = Id::from_wayland_resource(root.as_ref());
        let (center, factor) = scene_opening_pose(scene, window, location, scale).unwrap_or((Point::default(), 1.0));
        let viewport_crop = match clip {
            ViewportClip::Cell(rect) => {
                let Some(x) = rect.loc.x.checked_add(glide_dx) else { return Vec::new(); };
                let Some(rect) = preview_physical_rect(Rectangle::new((x, rect.loc.y).into(), rect.size), scale) else { return Vec::new(); };
                Some(rect)
            }
            _ => None,
        };
        let wrapped: Vec<SceneElement<R>> = elements.into_iter().filter_map(|element| {
            if element.id() == &root_id {
                // Root-buffer shadows must never cover compositor chrome.
                // Popups/subsurfaces keep their existing front-to-back order.
                let cropped = CropRenderElement::from_element(element, scale, client_crop)?;
                let scaled = RescaleRenderElement::from_element(cropped, center, factor);
                let crop = viewport_crop.unwrap_or_else(|| scaled.geometry(scale));
                CropRenderElement::from_element(scaled, scale, crop).map(SceneElement::SsdClient)
            } else {
                let scaled = RescaleRenderElement::from_element(element, center, factor);
                if let Some(crop) = viewport_crop {
                    CropRenderElement::from_element(scaled, scale, crop).map(SceneElement::SsdOverlay)
                } else { Some(SceneElement::Scaled(scaled)) }
            }
        }).collect();
        return round_root(renderer, scene, window, location, scale, wrapped);
    }
    let wrapped: Vec<SceneElement<R>> = match clip {
        ViewportClip::Unrestricted => {
            // Opening windows grow from 94% around their own center.
            match scene_opening_pose(scene, window, location, scale) {
                Some((center, factor)) => elements.into_iter().map(|element|
                    SceneElement::Scaled(RescaleRenderElement::from_element(element, center, factor))).collect(),
                _ => elements.into_iter().map(SceneElement::Surface).collect(),
            }
        }
        ViewportClip::Hidden => Vec::new(),
        ViewportClip::Cell(rect) => {
            let rect = Rectangle::new((rect.loc.x.saturating_add(glide_dx), rect.loc.y).into(), rect.size);
            let Some(crop) = preview_physical_rect(rect, scale) else { return Vec::new(); };
            elements.into_iter().filter_map(|element| {
                CropRenderElement::from_element(element, scale, crop).map(SceneElement::Clipped)
            }).collect()
        }
    };
    round_root(renderer, scene, window, location, scale, wrapped)
}

/// Logical position at which the native pass draws `window`'s root surface,
/// with the same workspace, strip and glide offsets as
/// `scene_window_elements`. `None` while the window is clipped, faded or
/// still growing in, because the picture then differs from the bare buffer.
pub(crate) fn scene_window_root_origin(scene: &Scene<'_>, window: &Window) -> Option<Point<i32, Logical>> {
    let offset = scene_window_offset(scene, window)?;
    if crate::shell::viewport_clip(window, scene_strip_area(scene, window), offset) != crate::wm::geometry::ViewportClip::Unrestricted {
        return None;
    }
    let mut location = scene.space.element_location(window)?;
    let (glide_dx, glide_alpha) = incoming_glide(scene, window);
    if glide_alpha < 1.0 { return None; }
    location.x = location.x
        .checked_add(crate::shell::viewport_render_offset(window, offset))?
        .checked_add(glide_dx)?;
    let scale = Scale::from(scene.output.current_scale().fractional_scale());
    if scene_opening_pose(scene, window, location, scale).is_some() { return None; }
    let geometry = window.geometry().loc;
    Some((location.x.checked_sub(geometry.x)?, location.y.checked_sub(geometry.y)?).into())
}

/// Clip the window's root surface to its rounded outline when
/// `content_clip_applies`. Child surfaces and popups are never clipped; CSD
/// windows round all four corners, SSD windows only the bottom two (the
/// titlebar already owns the top pair).
fn round_root<R>(renderer: &mut R, scene: &Scene<'_>, window: &Window, location: Point<i32, Logical>,
    scale: Scale<f64>, elements: Vec<SceneElement<R>>) -> Vec<SceneElement<R>>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer + rounded_clip::ClipRenderer,
    R::TextureId: Clone + Texture + Send + 'static,
{
    let Some((_, appearance, _)) = scene.focus_ring.as_ref() else { return elements; };
    let fullscreen = scene.fullscreen.contains(&window) || crate::shell::window_is_fullscreen(window);
    let (tiled, maximized) = decoration_states(window);
    if scene.lock.is_some()
        || !crate::window_effects::content_clip_applies(appearance, fullscreen, maximized, tiled) {
        return elements;
    }
    let Some(root) = window.wl_surface() else { return elements; };
    let root_id = Id::from_wayland_resource(root.as_ref());
    if !elements.iter().any(|element| element.id() == &root_id) { return elements; }
    let Some(mut visible) = preview_physical_rect(Rectangle::new(location, window.geometry().size), scale) else {
        return elements;
    };
    let mut factor = 1.0;
    if let Some((center, pose)) = scene_opening_pose(scene, window, location, scale) {
        let at = |value: i32, middle: i32| middle + (f64::from(value - middle) * pose).round() as i32;
        visible = Rectangle::new((at(visible.loc.x, center.x), at(visible.loc.y, center.y)).into(),
            ((f64::from(visible.size.w) * pose).round() as i32, (f64::from(visible.size.h) * pose).round() as i32).into());
        factor = pose;
    }
    let radius = (f64::from(appearance.corner_radius) * scale.x * factor).round() as i32;
    let radii = if crate::ssd::window_has_ssd(window, false) { [0, 0, radius, radius] } else { [radius; 4] };
    let program = renderer.clip_program();
    let context = renderer.context_id();
    let tex_size = smithay::backend::renderer::utils::with_renderer_surface_state(root.as_ref(), |state| {
        state.texture::<R::TextureId>(context).map(|texture| texture.size())
    }).flatten().unwrap_or((1, 1).into());
    elements.into_iter().map(|element| {
        if element.id() != &root_id { return element; }
        let inner = match element {
            SceneElement::Surface(inner) => ClipInner::Surface(inner),
            SceneElement::Clipped(inner) => ClipInner::Clipped(inner),
            SceneElement::Scaled(inner) => ClipInner::Scaled(inner),
            SceneElement::SsdClient(inner) => ClipInner::SsdClient(inner),
            other => return other,
        };
        let geometry = inner.geometry(scale);
        let spec = rounded_clip::ClipSpec {
            rect: Rectangle::new(visible.loc - geometry.loc, visible.size), radii, tex_size,
        };
        SceneElement::Rounded(rounded_clip::RoundedClip::new(inner, spec, program.clone()))
    }).collect()
}

/// Relocate the live surface tree from the unclipped origin before cropping.
/// Its normal native instance is omitted, keeping one ID per client surface.
fn strip_ghost_elements<R>(renderer: &mut R, preview: &StripRenderPreview, scale: Scale<f64>) -> Vec<SceneElement<R>>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer,
    R::TextureId: Clone + Texture + Send + 'static,
{
    let Some(location) = native_root(preview.geometry.ghost_origin, preview.dragged.geometry().loc, scale) else { return Vec::new(); };
    let Some(crop) = preview_physical_rect(preview.geometry.ghost, scale) else { return Vec::new(); };
    preview.dragged.render_elements::<Element<R>>(renderer, location, scale, 0.82)
        .into_iter().filter_map(|element| {
            CropRenderElement::from_element(element, scale, crop).map(SceneElement::Clipped)
        }).collect()
}

/// Minimized windows have already left Space and input routing. Only render
/// their live surface trees inside the captured bounds below interactive ones.
fn leaving_window_elements<R>(renderer: &mut R, leaving: &LeavingWindow, scale: Scale<f64>, opacity: f32) -> Vec<SceneElement<R>>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer,
    R::TextureId: Clone + Texture + Send + 'static,
{
    if leaving.alpha <= 0.0 { return Vec::new(); }
    let rect = Rectangle::new((leaving.rect.loc.x.saturating_add(leaving.dx), leaving.rect.loc.y).into(), leaving.rect.size);
    let Some(location) = native_root(rect.loc, leaving.window.geometry().loc, scale) else { return Vec::new(); };
    let Some(crop) = preview_physical_rect(rect, scale) else { return Vec::new(); };
    leaving.window.render_elements::<Element<R>>(renderer, location, scale, leaving.alpha * opacity)
        .into_iter().filter_map(|element| CropRenderElement::from_element(element, scale, crop).map(SceneElement::Clipped))
        .collect()
}

/// Stable IDs for the solid gallery furniture. The two border IDs per card
/// ensure color-only selection changes damage both old and new borders.
pub struct OverviewPaint {
    ids: [Id; 252],
    labels: crate::overview_text::Labels,
    skins: crate::overview_skin::Skins,
    /// Shared with the switcher paint so each app ID is resolved once.
    pub(crate) icons: std::rc::Rc<crate::app_icons::AppIcons>,
    // Fixed per-workspace slots: background, minimized badge, and two
    // identities per projected window (normal/selected).
    minimap_ids: [[Id; 2 + 2 * crate::overview::MINIMAP_WINDOWS]; 9],
    // Separate stable IDs for glyphs, minimize/restore, and armed close.
    control_ids: [[Id; 24]; crate::overview::PAGE_SIZE],
}

impl Default for OverviewPaint {
    fn default() -> Self {
        Self { ids: std::array::from_fn(|_| Id::new()), labels: Default::default(), skins: Default::default(),
            icons: Default::default(),
            minimap_ids: std::array::from_fn(|_| std::array::from_fn(|_| Id::new())),
            control_ids: std::array::from_fn(|_| std::array::from_fn(|_| Id::new())) }
    }
}

fn gallery_solid<R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer>(
    elements: &mut Vec<SceneElement<R>>, id: &Id, rect: Rectangle<i32, Logical>,
    scale: Scale<f64>, opacity: f32, color: Color32F,
) where R::TextureId: 'static {
    if opacity <= 0.0 { return; }
    if let Some(rect) = preview_physical_rect(rect, scale) {
        elements.push(SolidColorRenderElement::new(id.clone(), rect, CommitCounter::default(), color * opacity, Kind::Unspecified).into());
    }
}

impl OverviewPaint {
    /// Paint sharing `icons` with the switcher, so each app ID is resolved once.
    pub fn with_icons(icons: std::rc::Rc<crate::app_icons::AppIcons>) -> Self {
        Self { icons, ..Self::default() }
    }

    #[cfg(test)]
    fn with_icon_roots(roots: Vec<std::path::PathBuf>) -> Self {
        Self::with_icons(std::rc::Rc::new(crate::app_icons::AppIcons::with_roots(roots)))
    }
}

/// Cached antialiased plate; retain the solid path on import failure.
fn append_skin<R>(
    renderer: &mut R, elements: &mut Vec<SceneElement<R>>, paint: &OverviewPaint,
    slot: usize, rect: Rectangle<i32, Logical>, style: crate::overview_skin::Style,
    scale: Scale<f64>, opacity: f32,
) -> bool where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: Clone + Send + 'static {
    if opacity <= 0.0 { return true; }
    let Some(bounds) = style.bounds(rect) else { return false; };
    let Some(physical) = preview_physical_rect(bounds, scale) else { return false; };
    let loc = physical.loc.to_f64();
    let raster_scale = scale.x.ceil().clamp(1.0, 4.0) as i32;
    if let Some(Ok(element)) = paint.skins.with_buffer(slot, rect, style, raster_scale, |buffer, (w, h)|
        MemoryRenderBufferRenderElement::from_buffer(renderer, loc, buffer, Some(opacity),
            Some(Rectangle::from_size((f64::from(w), f64::from(h)).into())), Some(bounds.size), Kind::Unspecified)) {
        elements.push(SceneElement::Label(element));
        true
    } else { false }
}

/// Compute the destination translation for a uniformly scaled thumbnail.
/// Do not enlarge small windows. Reject degenerate/sub-pixel geometry and
/// unrepresentable translations rather than panicking on client coordinates.
fn fit_thumbnail(
    source: Rectangle<i32, Physical>,
    target: Rectangle<i32, Physical>,
    reveal: f64,
) -> Option<(f64, Point<i32, Physical>)> {
    if source.size.w <= 0 || source.size.h <= 0 || target.size.w <= 0 || target.size.h <= 0 {
        return None;
    }
    let factor = (f64::from(target.size.w) / f64::from(source.size.w))
        .min(f64::from(target.size.h) / f64::from(source.size.h)).min(1.0)
        * reveal_scale(reveal);
    let width = (f64::from(source.size.w) * factor).round() as i32;
    let height = (f64::from(source.size.h) * factor).round() as i32;
    if width == 0 || height == 0 { return None; }
    let dx = i64::from(target.loc.x) + i64::from((target.size.w - width) / 2) - i64::from(source.loc.x);
    let dy = i64::from(target.loc.y) + i64::from((target.size.h - height) / 2) - i64::from(source.loc.y);
    Some((factor, (i32::try_from(dx).ok()?, i32::try_from(dy).ok()?).into()))
}

/// Scale the fitted thumbnail itself, not its available card. This also
/// animates windows smaller than the available card without ever upscaling.
fn reveal_scale(reveal: f64) -> f64 {
    if reveal.is_finite() { 0.68 + 0.32 * reveal.clamp(0.0, 1.0) } else { 1.0 }
}

/// Fit a lightweight drag card below the contact, clamped to the output.
/// Use i64 for positioning, including extreme device coordinates. Do not
/// enlarge tiny source cards or distort the card's aspect ratio.
fn drag_rect(
    area: Rectangle<i32, Logical>,
    card: Rectangle<i32, Logical>,
    position: (i32, i32),
) -> Option<Rectangle<i32, Logical>> {
    let (aw, ah) = (i64::from(area.size.w), i64::from(area.size.h));
    if aw < 24 || ah < 24 || card.size.w <= 0 || card.size.h <= 0 { return None; }
    let ax = i64::from(area.loc.x);
    let ay = i64::from(area.loc.y);
    let right = ax + aw;
    let bottom = ay + ah;
    i32::try_from(right).ok()?;
    i32::try_from(bottom).ok()?;
    let max_w = (aw - 16).min(220);
    let max_h = (ah - 16).min(148);
    let factor = (max_w as f64 / f64::from(card.size.w))
        .min(max_h as f64 / f64::from(card.size.h)).min(1.0);
    let w = ((f64::from(card.size.w) * factor).round() as i64).max(1);
    let h = ((f64::from(card.size.h) * factor).round() as i64).max(1);
    let x = (i64::from(position.0) - w / 2).clamp(ax + 8, right - w - 8);
    let preferred_y = i64::from(position.1) + 18;
    let y = if preferred_y + h + 8 <= bottom { preferred_y }
        else { i64::from(position.1) - h - 18 };
    let y = y.clamp(ay + 8, bottom - h - 8);
    Some(Rectangle::new((i32::try_from(x).ok()?, i32::try_from(y).ok()?).into(), (w as i32, h as i32).into()))
}

fn card_inner(card: Rectangle<i32, Logical>, inset: i32) -> Rectangle<i32, Logical> {
    Rectangle::new(
        card.loc + Point::from((inset, inset)),
        (card.size.w - 2 * inset, card.size.h - 2 * inset).into(),
    )
}

/// The scale and translated geometry origin of a window in output pixels.
#[derive(Clone, Copy, Debug, PartialEq)]
struct WindowTransform {
    factor: f64,
    origin: Point<i32, Physical>,
}

impl WindowTransform {
    fn mix(self, to: Self, t: f64) -> Self {
        let t = if t.is_finite() { t.clamp(0.0, 1.0) } else { 1.0 };
        if t == 0.0 { return self; }
        if t == 1.0 { return to; }
        let blend = |a: i32, b: i32| (f64::from(a) + (f64::from(b) - f64::from(a)) * t).round() as i32;
        Self { factor: self.factor + (to.factor - self.factor) * t,
            origin: (blend(self.origin.x, to.origin.x), blend(self.origin.y, to.origin.y)).into() }
    }
}

/// Use the same rounded root origin as native rendering, not two
/// independently rounded logical coordinates added together. They can
/// differ by one physical pixel on fractional-scale outputs.
fn native_origin(location: Point<i32, Logical>, geometry: Point<i32, Logical>, scale: Scale<f64>) -> Option<Point<i32, Physical>> {
    let local = local_window_origin(geometry, scale)?;
    let root = native_root(location, geometry, scale)?;
    Some((root.x.checked_sub(local.x)?, root.y.checked_sub(local.y)?).into())
}

fn native_root(location: Point<i32, Logical>, geometry: Point<i32, Logical>, scale: Scale<f64>) -> Option<Point<i32, Physical>> {
    checked_physical_point((location.x.checked_sub(geometry.x)?, location.y.checked_sub(geometry.y)?).into(), scale)
}

fn local_window_origin(geometry: Point<i32, Logical>, scale: Scale<f64>) -> Option<Point<i32, Physical>> {
    checked_physical_point((geometry.x.checked_neg()?, geometry.y.checked_neg()?).into(), scale)
}

fn native_transform(space: &Space<Window>, window: &Window, scale: Scale<f64>) -> Option<WindowTransform> {
    let location = space.element_location(window)?;
    Some(WindowTransform { factor: 1.0, origin: native_origin(location, window.geometry().loc, scale)? })
}

/// Clip the moving window tree along with its geometry. Interpolate the
/// four edges (not a rounded origin plus a separately rounded size).
/// Keep exact endpoints so popup/shadow overflow doesn't appear/disappear
/// abruptly at the boundary between animation and stable thumbnail.
#[derive(Clone, Copy, Debug, PartialEq)]
struct WindowPose {
    transform: WindowTransform,
    clip: Rectangle<i32, Physical>,
}

impl WindowPose {
    fn mix(self, to: Self, t: f64) -> Self {
        let t = if t.is_finite() { t.clamp(0.0, 1.0) } else { 1.0 };
        if t == 0.0 { return self; }
        if t == 1.0 { return to; }
        let edges = |rect: Rectangle<i32, Physical>| {
            let x = i64::from(rect.loc.x);
            let y = i64::from(rect.loc.y);
            [x, y, x + i64::from(rect.size.w), y + i64::from(rect.size.h)]
        };
        let a = edges(self.clip);
        let b = edges(to.clip);
        let [left, top, right, bottom]: [i64; 4] = std::array::from_fn(|i|
            (a[i] as f64 + (b[i] - a[i]) as f64 * t).round() as i64);
        let clip = Rectangle::new(
            (left as i32, top as i32).into(),
            ((right - left).clamp(1, i64::from(i32::MAX)) as i32,
             (bottom - top).clamp(1, i64::from(i32::MAX)) as i32).into(),
        );
        Self { transform: self.transform.mix(to.transform, t), clip }
    }
}

fn fitted_transform(window: &Window, target: Rectangle<i32, Logical>, scale: Scale<f64>, reveal: f64) -> Option<WindowTransform> {
    let source = preview_physical_rect(Rectangle::new(Point::default(), window.geometry().size), scale)?;
    let (factor, origin) = fit_thumbnail(source, preview_physical_rect(target, scale)?, reveal)?;
    Some(WindowTransform { factor, origin })
}

fn thumbnail_rect(card: Rectangle<i32, Logical>) -> Rectangle<i32, Logical> {
    let inset = 8.min(card.size.w / 5).min(card.size.h / 5);
    let mut rect = card_inner(card, inset);
    if rect.size.h >= 48 { rect.size.h -= 26; }
    rect
}

fn overview_pose(space: &Space<Window>, view: &crate::overview::Overview<Window>,
    entry: &crate::overview::Entry<Window>, target: Rectangle<i32, Logical>, area: Rectangle<i32, Logical>,
    scale: Scale<f64>) -> Option<WindowPose> {
    let clip = preview_physical_rect(target, scale)?;
    if view.entering && !entry.minimized && entry.workspace == view.active_workspace {
        if let Some(native) = native_transform(space, &entry.window, scale) {
            let from = WindowPose { transform: native, clip: preview_physical_rect(area, scale)? };
            let to = WindowPose { transform: fitted_transform(&entry.window, target, scale, 1.0)?, clip };
            return Some(from.mix(to, view.reveal));
        }
    }
    Some(WindowPose { transform: fitted_transform(&entry.window, target, scale, view.reveal)?, clip })
}

/// A captured start transform (not a copied texture). No hidden window is
/// rendered on exit unless it has become visible in the actual destination.
struct ExitCard {
    window: Window,
    from: WindowPose,
}

/// Retain only the model and geometry, not framebuffer pixels. The exit
/// gallery is furniture-only; no old client surfaces are rendered.
pub struct ExitSnapshot {
    view: crate::overview::Overview<Window>,
    cards: Vec<ExitCard>,
    opacity: f32,
}

pub struct OverviewExit {
    snapshot: ExitSnapshot,
    area: Rectangle<i32, Logical>,
    workspace: u8,
    visible: Vec<Window>,
    started: Instant,
    progress: f64,
}

const EXIT_DURATION: Duration = Duration::from_millis(180);

impl OverviewExit {
    pub fn new(mut snapshot: ExitSnapshot, area: Rectangle<i32, Logical>, workspace: u8,
        visible: Vec<Window>, now: Instant) -> Self {
        snapshot.cards.retain(|card| visible.contains(&card.window));
        // Empty workspaces and searches still fade out their furniture.
        Self { snapshot, area, workspace, visible, started: now, progress: 0.0 }
    }

    fn opacity(&self) -> f32 {
        exit_opacity(self.snapshot.opacity, self.progress)
    }

    fn contains(&self, window: &Window) -> bool {
        self.snapshot.cards.iter().any(|card| &card.window == window)
    }

    pub fn matches<'a>(&self, area: Rectangle<i32, Logical>, workspace: u8, visible: impl Iterator<Item = &'a Window>) -> bool {
        self.area == area && self.workspace == workspace && self.visible.iter().eq(visible)
    }

    pub fn advance(&mut self, now: Instant) -> bool {
        let elapsed = now.saturating_duration_since(self.started);
        self.progress = exit_progress(elapsed);
        elapsed < EXIT_DURATION
    }

    fn pose(&self, space: &Space<Window>, window: &Window, scale: Scale<f64>) -> Option<WindowPose> {
        let from = self.snapshot.cards.iter().find(|card| &card.window == window)?.from;
        let to = WindowPose { transform: native_transform(space, window, scale)?,
            clip: preview_physical_rect(self.area, scale)? };
        Some(from.mix(to, self.progress))
    }
}

fn exit_progress(elapsed: Duration) -> f64 {
    let t = (elapsed.as_secs_f64() / EXIT_DURATION.as_secs_f64()).clamp(0.0, 1.0);
    1.0 - (1.0 - t).powi(3)
}

fn entry_opacity(entering: bool, reveal: f64) -> f32 {
    if !entering || !reveal.is_finite() { 1.0 } else { reveal.clamp(0.0, 1.0) as f32 }
}

fn exit_opacity(initial: f32, progress: f64) -> f32 {
    initial.clamp(0.0, 1.0) * (1.0 - entry_opacity(true, progress))
}

const BACKDROP: Color32F = Color32F::new(0.09, 0.07, 0.11, 1.0);
const DIM_STRENGTH: f32 = 0.88;

pub fn capture_exit_snapshot(space: &Space<Window>, output: &Output,
    view: &crate::overview::Overview<Window>) -> Option<ExitSnapshot> {
    let area = space.output_geometry(output)?;
    let layout = view.layout(area)?;
    let scale = Scale::from(output.current_scale().fractional_scale());
    let cards = layout.cards.iter().filter_map(|(index, card)| {
        let entry = view.entry(*index)?;
        // Skip the card whose source is only a placeholder during a drag.
        if view.drag.is_some_and(|drag| drag.index == *index) { return None; }
        let from = overview_pose(space, view, entry, thumbnail_rect(*card), area, scale)?;
        Some(ExitCard { window: entry.window.clone(), from })
    }).collect();
    Some(ExitSnapshot { view: view.clone(), cards, opacity: entry_opacity(view.entering, view.reveal) })
}

fn append_transformed<R>(
    renderer: &mut R, elements: &mut Vec<SceneElement<R>>, window: &Window,
    transform: WindowTransform, clip: Rectangle<i32, Physical>, scale: Scale<f64>, alpha: f32,
) where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: Clone + Texture + Send + 'static {
    if alpha <= 0.0 { return; }
    let Some(local) = local_window_origin(window.geometry().loc, scale) else { return; };
    for element in window.render_elements::<Element<R>>(renderer, local, scale, alpha) {
        let scaled = RescaleRenderElement::from_element(element, Point::default(), transform.factor);
        let moved = RelocateRenderElement::from_element(scaled, transform.origin, Relocate::Relative);
        if let Some(cropped) = CropRenderElement::from_element(moved, scale, clip) {
            elements.push(SceneElement::Thumbnail(cropped));
        }
    }
}

/// Render one window tree in local coordinates without copying its texture
/// or requiring a Space mapping. Never render the same tree twice for a drag:
/// Smithay damage/presentation tracking keys on the underlying surface IDs.
fn append_thumbnail<R>(
    renderer: &mut R, elements: &mut Vec<SceneElement<R>>, window: &Window,
    target: Rectangle<i32, Logical>, scale: Scale<f64>, reveal: f64, opacity: f32,
) where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: Clone + Texture + Send + 'static {
    if let (Some(transform), Some(clip)) = (fitted_transform(window, target, scale, reveal), preview_physical_rect(target, scale)) {
        append_transformed(renderer, elements, window, transform, clip, scale, opacity);
    }
}

fn append_label<R>(
    renderer: &mut R, elements: &mut Vec<SceneElement<R>>, paint: &OverviewPaint,
    slot: usize, text: &str, rect: Rectangle<i32, Logical>, scale: Scale<f64>, opacity: f32,
) where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: Clone + Send + 'static {
    if opacity <= 0.0 || rect.size.h < 22 || rect.size.w < 16 { return; }
    let Some(physical) = preview_physical_rect(rect, scale) else { return; };
    let loc = physical.loc.to_f64();
    let raster_scale = scale.x.ceil().clamp(1.0, 4.0) as i32;
    if let Some(Ok(element)) = paint.labels.with_buffer(slot, text, rect.size.w, raster_scale, |buffer|
        MemoryRenderBufferRenderElement::from_buffer(renderer, loc, buffer, Some(opacity), None, None, Kind::Unspecified)) {
        elements.push(SceneElement::Label(element));
    }
}

/// Split a card's title row into an icon square and the remaining text row.
/// Without room for a readable title beside it, the row is unchanged.
fn card_title_layout(label: Rectangle<i32, Logical>) -> Option<(Rectangle<i32, Logical>, Rectangle<i32, Logical>)> {
    const ICON: i32 = crate::app_icons::ICON_SIZE;
    const GAP: i32 = 4;
    const MIN_TEXT: i32 = 64;
    let shift = ICON + GAP;
    if label.size.h < 22 || label.size.w.checked_sub(shift)? < MIN_TEXT { return None; }
    let icon = Rectangle::new((label.loc.x.checked_add(3)?, label.loc.y.checked_add((label.size.h - ICON) / 2)?).into(),
        (ICON, ICON).into());
    let text = Rectangle::new((label.loc.x.checked_add(shift)?, label.loc.y).into(), (label.size.w - shift, label.size.h).into());
    Some((icon, text))
}

/// Card title with the window's icon: the one the client set through
/// xdg-toplevel-icon, else the installed application's icon. A missing
/// icon, an import failure or a narrow card keeps the plain title row.
#[allow(clippy::too_many_arguments)]
fn append_card_title<R>(
    renderer: &mut R, elements: &mut Vec<SceneElement<R>>, paint: &OverviewPaint,
    slot: usize, app_id: Option<&str>, client: Option<&dyn crate::app_icons::ClientIconSource>, text: &str,
    rect: Rectangle<i32, Logical>, scale: Scale<f64>, opacity: f32,
) where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: Clone + Send + 'static {
    let mut text_rect = rect;
    let wanted = opacity > 0.0 && (app_id.is_some() || client.is_some());
    if let (Some((icon, shifted)), true) = (card_title_layout(rect), wanted) {
        if let Some(physical) = preview_physical_rect(icon, scale) {
            let loc = physical.loc.to_f64();
            let raster_scale = scale.x.ceil().clamp(1.0, 4.0) as i32;
            if let Some(Ok(element)) = paint.icons.with_window_buffer(app_id, client, crate::app_icons::ICON_SIZE,
                raster_scale, |buffer|
                MemoryRenderBufferRenderElement::from_buffer(renderer, loc, buffer, Some(opacity), None, None, Kind::Unspecified)) {
                elements.push(SceneElement::Label(element));
                text_rect = shifted;
            }
        }
    }
    append_label(renderer, elements, paint, slot, text, text_rect, scale, opacity);
}

/// Fit a whole output into a workspace tile while preserving its aspect
/// ratio. A 22px header remains available for the number and minimized marker.
fn minimap_frame(area: Rectangle<i32, Logical>, tab: Rectangle<i32, Logical>) -> Option<Rectangle<i32, Logical>> {
    let (aw, ah) = (i64::from(area.size.w), i64::from(area.size.h));
    let (w, h) = (i64::from(tab.size.w) - 8, i64::from(tab.size.h) - 30);
    if aw <= 0 || ah <= 0 || w < 8 || h < 8 { return None; }
    let (fw, fh) = if w * ah <= h * aw { (w, (w * ah / aw).max(1)) }
        else { ((h * aw / ah).max(1), h) };
    let x = i64::from(tab.loc.x) + (i64::from(tab.size.w) - fw) / 2;
    let y = i64::from(tab.loc.y) + 22 + (h - fh) / 2;
    i32::try_from(x + fw).ok()?;
    i32::try_from(y + fh).ok()?;
    Some(Rectangle::new((i32::try_from(x).ok()?, i32::try_from(y).ok()?).into(),
        (fw as i32, fh as i32).into()))
}

/// Intersect a window with the output first, then project its two edges.
/// Floor the leading edge and ceil the trailing edge so any visible sliver
/// remains at least one logical pixel. No overflow on hostile coordinates.
fn project_minimap(area: Rectangle<i32, Logical>, frame: Rectangle<i32, Logical>,
    window: Rectangle<i32, Logical>) -> Option<Rectangle<i32, Logical>> {
    let axis = |origin: i32, extent: i32, start: i32, length: i32, dst: i32, span: i32| {
        if extent <= 0 || length <= 0 || span <= 0 { return None; }
        let (origin, extent, start, length, dst, span) =
            (i64::from(origin), i64::from(extent), i64::from(start), i64::from(length), i64::from(dst), i64::from(span));
        let lo = (start - origin).clamp(0, extent);
        let hi = (start + length - origin).clamp(0, extent);
        if lo >= hi { return None; }
        let a = dst + lo * span / extent;
        let b = dst + (hi * span + extent - 1) / extent;
        i32::try_from(b).ok()?;
        Some((i32::try_from(a).ok()?, i32::try_from(b - a).ok()?))
    };
    let (x, w) = axis(area.loc.x, area.size.w, window.loc.x, window.size.w, frame.loc.x, frame.size.w)?;
    let (y, h) = axis(area.loc.y, area.size.h, window.loc.y, window.size.h, frame.loc.y, frame.size.h)?;
    Some(Rectangle::new((x, y).into(), (w, h).into()))
}

fn append_minimap<R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer>(
    elements: &mut Vec<SceneElement<R>>, scene: &Scene<'_>, view: &crate::overview::Overview<Window>,
    paint: &OverviewPaint, number: u8, area: Rectangle<i32, Logical>, tab: Rectangle<i32, Logical>, scale: Scale<f64>, opacity: f32,
) where R::TextureId: 'static {
    let Some(frame) = minimap_frame(area, tab) else { return; };
    let Some(ids) = paint.minimap_ids.get(usize::from(number) - 1) else { return; };
    let selected = view.entry(view.selected).map(|entry| &entry.window);
    // Geometry only: never import a second copy of a client surface, and
    // never wake an inactive client for the workspace strip.
    for (slot, (entry, rect)) in view.workspace_windows(number)
        .filter_map(|entry| {
            let geometry = crate::shell::overview_window_geometry(scene.space, &entry.window)?;
            Some((entry, project_minimap(area, frame, geometry)?))
        }).take(crate::overview::MINIMAP_WINDOWS).enumerate()
    {
        let focused = selected == Some(&entry.window);
        // Different shades distinguish overlapping windows at a glance.
        // Tone depends only on fixed slot/selection, so ID transitions
        // correctly invalidate color-only damage.
        let tone = if focused { Color32F::new(0.96, 0.70, 0.83, 1.0) }
            else if slot == 0 { Color32F::new(0.70, 0.62, 0.77, 1.0) }
            else if slot % 2 == 1 { Color32F::new(0.48, 0.40, 0.55, 1.0) }
            else { Color32F::new(0.58, 0.50, 0.65, 1.0) };
        gallery_solid(elements, &ids[2 + slot * 2 + if focused { 1 } else { 0 }], rect, scale, opacity, tone);
    }
    gallery_solid(elements, &ids[0], frame, scale, opacity, Color32F::new(0.12, 0.10, 0.15, 1.0));
    let minimized = view.minimized_count(number);
    if minimized > 0 {
        // A bounded gold occupancy bar in the number header, separate from
        // actual window rectangles (minimized windows are not on the desktop).
        let width = (minimized.min(6) as i32 * 3).min((tab.size.w / 3).max(1));
        let marker = Rectangle::new((tab.loc.x + tab.size.w - width - 4, tab.loc.y + 19).into(), (width, 3).into());
        gallery_solid(elements, &ids[1], marker, scale, opacity, Color32F::new(0.92, 0.73, 0.41, 1.0));
    }
}

fn append_card_controls<R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer>(
    renderer: &mut R, elements: &mut Vec<SceneElement<R>>, paint: &OverviewPaint, slot: usize,
    controls: crate::overview::CardControls, minimized: bool, armed: bool, scale: Scale<f64>, opacity: f32,
) where R::TextureId: Clone + Send + 'static {
    let ids = &paint.control_ids[slot];
    let ink = Color32F::new(0.98, 0.95, 0.98, 1.0);
    let dark = Color32F::new(0.23, 0.19, 0.27, 1.0);
    let close = controls.close;
    let (cx, cy) = (close.loc.x + close.size.w / 2, close.loc.y + close.size.h / 2);
    // A small vector X, drawn in front of its opaque button background.
    for (n, step) in (-3i32..=3).enumerate() {
        let a = Rectangle::new((cx + step * 2 - 1, cy + step * 2 - 1).into(), (2, 2).into());
        gallery_solid(elements, &ids[n], a, scale, opacity, ink);
        if step != 0 {
            let b = Rectangle::new((cx + step * 2 - 1, cy - step * 2 - 1).into(), (2, 2).into());
            gallery_solid(elements, &ids[7 + n], b, scale, opacity, ink);
        }
    }
    let close_tone = if armed { Color32F::new(0.70, 0.20, 0.25, 1.0) } else { dark };
    if !append_skin(renderer, elements, paint, 20 + slot * 2, close,
        crate::overview_skin::Style::flat(close_tone, 8), scale, opacity) {
        gallery_solid(elements, &ids[if armed { 15 } else { 14 }], close, scale, opacity, close_tone);
    }

    let rect = controls.minimize;
    let (x, y) = (rect.loc.x + (rect.size.w - 14) / 2, rect.loc.y + (rect.size.h - 14) / 2);
    if minimized {
        // Restore: outlined square; distinct ID from the minus glyph.
        for (n, (dx, dy, w, h)) in [(0, 0, 14, 2), (0, 12, 14, 2), (0, 2, 2, 10), (12, 2, 2, 10)].into_iter().enumerate() {
            gallery_solid(elements, &ids[17 + n], Rectangle::new((x + dx, y + dy).into(), (w, h).into()), scale, opacity, ink);
        }
    } else {
        gallery_solid(elements, &ids[16], Rectangle::new((x, y + 6).into(), (14, 2).into()), scale, opacity, ink);
    }
    let tone = if minimized { Color32F::new(0.36, 0.30, 0.20, 1.0) } else { dark };
    if !append_skin(renderer, elements, paint, 21 + slot * 2, rect,
        crate::overview_skin::Style::flat(tone, 8), scale, opacity) {
        gallery_solid(elements, &ids[if minimized { 22 } else { 21 }], rect, scale, opacity, tone);
    }
}

fn overview_elements<R>(
    renderer: &mut R, scene: &Scene<'_>, view: &crate::overview::Overview<Window>,
    paint: &OverviewPaint, scale: Scale<f64>, opacity: f32, furniture_only: bool,
) -> Option<(Vec<SceneElement<R>>, Vec<SceneElement<R>>)>
where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: Clone + Texture + Send + 'static {
    let area = scene.space.output_geometry(scene.output)?;
    let layout = view.layout(area)?;
    let mut elements = Vec::new();
    let selected = Color32F::new(0.96, 0.70, 0.83, 1.0);
    let muted = Color32F::new(0.32, 0.27, 0.36, 1.0);
    let card_bg = Color32F::new(0.15, 0.12, 0.18, 1.0);
    let backdrop = BACKDROP;

    let mut moving = Vec::new();
    let mut decorations = Vec::new();
    for (slot, (index, card)) in layout.cards.iter().enumerate() {
        let inset = 8.min(card.size.w / 5).min(card.size.h / 5);
        let inner = card_inner(*card, inset);
        let thumbnail = thumbnail_rect(*card);
        let entry = view.entry(*index)?;
        let dragging = view.drag.is_some_and(|drag| drag.index == *index);
        let armed = view.armed_close() == Some(*index);
        if let Some(controls) = crate::overview::card_controls(*card) {
            append_card_controls(renderer, &mut decorations, paint, slot, controls, entry.minimized, armed, scale, opacity);
        }
        if inner.size.h >= 48 {
            let label_rect = Rectangle::new((inner.loc.x, inner.loc.y + inner.size.h - 24).into(), (inner.size.w, 22).into());
            if let Some(label) = view.label(*index) {
                let label = if armed { format!("Close? Repeat within 4s / Esc: {label}") } else { label };
                let client: &dyn crate::app_icons::ClientIconSource = &entry.window;
                append_card_title(renderer, &mut decorations, paint, slot, view.app_id(*index), Some(client), &label,
                    label_rect, scale, opacity);
            }
        }
        // Leave a highlighted placeholder at the source during a drag.
        // The single copy of its actual content is drawn in the floating card.
        if !furniture_only && !dragging {
            if view.entering && !entry.minimized && entry.workspace == view.active_workspace
                && native_transform(scene.space, &entry.window, scale).is_some() {
                if let Some(pose) = overview_pose(scene.space, view, entry, thumbnail, area, scale) {
                    append_transformed(renderer, &mut moving, &entry.window, pose.transform,
                        pose.clip, scale, 1.0);
                }
            } else {
                append_thumbnail(renderer, &mut elements, &entry.window, thumbnail, scale, view.reveal, opacity);
            }
        }
        if entry.minimized {
            // A gold dash outside the thumbnail identifies minimized cards.
            let marker = Rectangle::new((inner.loc.x + (inner.size.w / 16).max(1), card.loc.y + card.size.h - inset).into(),
                ((inner.size.w / 4).max(1), (inset / 2).max(1)).into());
            gallery_solid(&mut elements, &paint.ids[219 + slot], marker, scale, opacity, Color32F::new(0.92, 0.73, 0.41, 1.0));
        }
        let active = *index == view.selected;
        let (border, color) = if view.drag.is_some_and(|drag| drag.index == *index) {
            (232 + slot, Color32F::new(0.48, 0.86, 0.74, 1.0))
        } else if active { (slot * 3 + 1, selected) } else { (slot * 3, muted) };
        let style = crate::overview_skin::Style::new(card_bg, color, 12.min(inset * 2), if active || dragging { 3 } else { 1 }, true);
        if !append_skin(renderer, &mut elements, paint, slot, *card, style, scale, opacity) {
            gallery_solid(&mut elements, &paint.ids[slot * 3 + 2], inner, scale, opacity, card_bg);
            gallery_solid(&mut elements, &paint.ids[border], *card, scale, opacity, color);
        }
    }

    // Workspace controls must stay above the floating drag card so its
    // target highlight and number remain legible.
    let cards = std::mem::take(&mut elements);

    // Compact 3x5 vector-pixel numbers: no font dependency, no texture upload.
    const DIGITS: [u16; 9] = [
        0b010_110_010_010_111, 0b110_001_010_100_111, 0b110_001_010_001_110,
        0b101_101_111_001_001, 0b111_100_110_001_110, 0b011_100_111_101_111,
        0b111_001_010_010_010, 0b111_101_111_101_111, 0b111_101_111_001_110,
    ];
    for (number, rect) in &layout.workspaces {
        let base = 48 + (usize::from(*number) - 1) * 19;
        let header_height = if layout.minimaps { 22 } else { rect.size.h };
        let unit = (rect.size.w / 5).min(header_height / 6).clamp(1, 4);
        let x = rect.loc.x + (rect.size.w - 3 * unit) / 2;
        let y = rect.loc.y + (header_height - 5 * unit) / 2;
        if layout.minimaps {
            append_minimap(&mut elements, scene, view, paint, *number, area, *rect, scale, opacity);
        }
        for bit in 0..15usize {
            if DIGITS[usize::from(*number) - 1] & (1 << (14 - bit)) != 0 {
                let part = Rectangle::new((x + (bit % 3) as i32 * unit, y + (bit / 3) as i32 * unit).into(), (unit, unit).into());
                gallery_solid(&mut elements, &paint.ids[base + bit], part, scale, opacity, backdrop);
            }
        }
        if *number == view.active_workspace {
            let inset = (rect.size.w / 5).clamp(1, 8);
            let mark = Rectangle::new((rect.loc.x + inset, rect.loc.y + rect.size.h - 3).into(), ((rect.size.w - 2 * inset).max(1), 2).into());
            gallery_solid(&mut elements, &paint.ids[base + 15], mark, scale, opacity, Color32F::new(0.96, 0.96, 0.96, 1.0));
        }
        // Stable distinct IDs make color-only transitions visible even
        // when closing and reopening is coalesced into a single frame.
        let (tone, variant) = if *number == view.workspace { (selected, 18) }
            else if view.has_windows(*number) { (Color32F::new(0.72, 0.63, 0.74, 1.0), 17) }
            else { (Color32F::new(0.48, 0.42, 0.52, 1.0), 16) };
        let (id, tone) = if view.drag.is_some_and(|drag| drag.target == Some(*number)) {
            (238 + usize::from(*number) - 1, Color32F::new(0.48, 0.86, 0.74, 1.0))
        } else { (base + variant, tone) };
        if !append_skin(renderer, &mut elements, paint, 6 + usize::from(*number) - 1, *rect,
            crate::overview_skin::Style::flat(tone, 8), scale, opacity) {
            gallery_solid(&mut elements, &paint.ids[id], *rect, scale, opacity, tone);
        }
    }
    if let Some(rect) = layout.search {
        let label_rect = |r: Rectangle<i32, Logical>| Rectangle::new(
            (r.loc.x + 4, r.loc.y + (r.size.h - 22) / 2).into(), ((r.size.w - 8).max(1), 22).into());
        if let Some(query) = &view.search {
            if let Some(parts) = crate::overview::search_parts(rect) {
                let label = if query.is_empty() { "Type to search windows".to_owned() }
                    else { format!("Search: {query}") };
                append_label(renderer, &mut elements, paint, 6, &label, label_rect(parts.query), scale, opacity);
                let count = format!("{} results", view.result_count());
                append_label(renderer, &mut elements, paint, 7, &count, label_rect(parts.count), scale, opacity);
                append_label(renderer, &mut elements, paint, 9, "X", label_rect(parts.clear), scale, opacity);
                gallery_solid(&mut elements, &paint.ids[251], parts.clear, scale, opacity, muted);
            } else {
                let label = format!("{} results | {query}", view.result_count());
                append_label(renderer, &mut elements, paint, 6, &label, label_rect(rect), scale, opacity);
            }
        } else {
            append_label(renderer, &mut elements, paint, 6, "Search all windows / Ctrl+F", label_rect(rect), scale, opacity);
        }
        if !append_skin(renderer, &mut elements, paint, 15, rect,
            crate::overview_skin::Style::new(card_bg, muted, 8, 1, false), scale, opacity) {
            gallery_solid(&mut elements, &paint.ids[250], rect, scale, opacity, card_bg);
        }
    }
    if let Some(rect) = layout.empty.filter(|_| layout.searching) {
        if rect.size.h >= 22 {
            let label = Rectangle::new((rect.loc.x + 4, rect.loc.y + (rect.size.h - 22) / 2).into(), ((rect.size.w - 8).max(1), 22).into());
            append_label(renderer, &mut elements, paint, 8, "No matching windows / Esc: back", label, scale, opacity);
        }
    }
    if let Some(rect) = layout.empty.filter(|_| !layout.searching) {
        // Enter arrow in an otherwise empty workspace; clicking the card
        // is an explicit workspace switch, not a window activation.
        let unit = (rect.size.h / 8).min(rect.size.w / 8).clamp(2, 10);
        let cx = rect.loc.x + rect.size.w / 2;
        let cy = rect.loc.y + rect.size.h / 2;
        for (n, (dx, dy)) in [(-2, 0), (-1, 0), (0, 0), (1, 0), (0, -1), (0, 1)].iter().enumerate() {
            let part = Rectangle::new((cx + *dx * unit - unit / 2, cy + *dy * unit - unit / 2).into(), (unit, unit).into());
            gallery_solid(&mut elements, &paint.ids[225 + n], part, scale, opacity, selected);
        }
        if !append_skin(renderer, &mut elements, paint, 19, rect,
            crate::overview_skin::Style::new(card_bg, muted, 12, 1, true), scale, opacity) {
            gallery_solid(&mut elements, &paint.ids[231], rect, scale, opacity, card_bg);
        }
    }

    for (index, rect, left, enabled) in [
        (0, layout.previous, true, view.page() > 0),
        (1, layout.next, false, view.page() + 1 < view.pages()),
    ] {
        if let Some(rect) = rect {
            let unit = (rect.size.h / 7).clamp(2, 5);
            let cx = rect.loc.x + rect.size.w / 2;
            let cy = rect.loc.y + rect.size.h / 2;
            let color = if enabled { selected } else { muted };
            let base = 18 + index * 11;
            for (i, dy) in (-2i32..=2).enumerate() {
                let dx = if left { dy.abs() - 1 } else { 1 - dy.abs() };
                let part = Rectangle::new((cx + dx * unit - unit / 2, cy + dy * unit - unit / 2).into(), (unit, unit).into());
                gallery_solid(&mut elements, &paint.ids[base + i + if enabled { 5 } else { 0 }], part, scale, opacity, color);
            }
            if !append_skin(renderer, &mut elements, paint, 17 + index, rect,
                crate::overview_skin::Style::flat(card_bg, 8), scale, opacity) {
                gallery_solid(&mut elements, &paint.ids[base + 10], rect, scale, opacity, card_bg);
            }
        }
    }
    if let Some(footer) = layout.progress {
        // The indicator is a direct page jump target over the whole footer.
        // Draw a moving segment rather than a cumulative completion bar.
        let tall = footer.size.h >= 34;
        let track = Rectangle::new(
            (footer.loc.x, footer.loc.y + if tall { footer.size.h - 10 } else { (footer.size.h - 4) / 2 }).into(),
            (footer.size.w, 4).into());
        if tall {
            let width = footer.size.w.min(180);
            let label_rect = Rectangle::new((footer.loc.x + (footer.size.w - width) / 2, footer.loc.y).into(), (width, 22).into());
            let label = format!("Page {} / {}", view.page() + 1, view.pages());
            append_label(renderer, &mut elements, paint, 10, &label, label_rect, scale, opacity);
        }
        if let Some(fill) = crate::overview::progress_segment(track, view.pages(), view.page()) {
            gallery_solid(&mut elements, &paint.ids[40], fill, scale, opacity, selected);
        }
        gallery_solid(&mut elements, &paint.ids[41], track, scale, opacity, muted);
    }
    if let Some(drag) = view.drag.filter(|_| !furniture_only) {
        if let Some((_, source)) = layout.cards.iter().find(|(index, _)| *index == drag.index) {
            if let (Some(entry), Some(rect)) = (view.entry(drag.index), drag_rect(area, *source, drag.position)) {
                let inset = 5.min(rect.size.w / 4).min(rect.size.h / 4);
                let inner = card_inner(rect, inset);
                append_thumbnail(renderer, &mut elements, &entry.window, inner, scale, 1.0, 1.0);
                let (id, tone) = if drag.target.is_some() { (249, Color32F::new(0.48, 0.86, 0.74, 1.0)) }
                    else { (248, selected) };
                if !append_skin(renderer, &mut elements, paint, 16, rect,
                    crate::overview_skin::Style::new(card_bg, tone, 8.min(inset * 2), 2, true), scale, opacity) {
                    gallery_solid(&mut elements, &paint.ids[247], inner, scale, opacity, card_bg);
                    gallery_solid(&mut elements, &paint.ids[id], rect, scale, opacity, tone);
                }
            }
        }
    }
    // Moving previews cross card boundaries. Draw above gallery furniture,
    // below workspace controls, with exactly one instance per surface.
    elements.extend(decorations);
    elements.extend(moving);
    Some((elements, cards))
}

render_elements! {
    /// What the damage tracker receives: the relocated scene, optionally
    /// magnified as a whole around the pointer.
    pub OutputElement<R> where R: ImportAll + ImportMem + ClipRenderer, R::TextureId: 'static;
    Plain=RelocateRenderElement<SceneElement<R>>,
    Zoomed=RescaleRenderElement<RelocateRenderElement<SceneElement<R>>>,
}

/// Output-local physical pivot for a magnified scene: the pointer, clamped
/// into the output. `None` for 100%, the lock screen or an unusable mode.
/// Built by [`crate::zoom::OutputZoom`], whose inverse maps touch and pen
/// input, so what is drawn and what is hit never disagree.
fn zoom_pivot(scene: &Scene<'_>, origin: Point<i32, Logical>, scale: Scale<f64>) -> Option<(f64, Point<i32, Physical>)> {
    let (factor, pointer) = scene.zoom?;
    if scene.lock.is_some() { return None; }
    let zoom = crate::zoom::OutputZoom::for_output(scene.output, factor, pointer, origin, scale.x)?;
    Some((zoom.magnifier.factor, zoom.magnifier.pivot.into()))
}

pub fn scene_elements<R>(renderer: &mut R, scene: &Scene<'_>) -> Vec<OutputElement<R>>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer + crate::snapshot::SnapshotRenderer,
    R::TextureId: Clone + Texture + Send + 'static,
{
    let scale = Scale::from(scene.output.current_scale().fractional_scale());
    let origin = scene.space.output_geometry(scene.output)
        .map(|geometry| geometry.loc).unwrap_or_else(|| scene.output.current_location());
    let physical: Point<i32, Physical> = origin.to_physical_precise_round(scale);
    let offset: Point<i32, Physical> = (physical.x.saturating_neg(), physical.y.saturating_neg()).into();
    let mut elements = global_scene_elements(renderer, scene, origin);
    backdrop::compose(renderer, scene, &mut elements);
    let zoom = zoom_pivot(scene, origin, scale);
    elements.into_iter()
        .map(|element| match (zoom, element) {
            // The clip outline is element-local and must grow with the magnification.
            (Some((factor, _)), SceneElement::Rounded(clip)) => SceneElement::Rounded(clip.scaled(factor)),
            (_, element) => element,
        })
        .map(|element| RelocateRenderElement::from_element(element, offset, Relocate::Relative))
        .map(|element| match zoom {
            Some((factor, pivot)) => OutputElement::Zoomed(RescaleRenderElement::from_element(element, pivot, factor)),
            None => OutputElement::Plain(element),
        })
        .collect()
}

fn global_scene_elements<R>(renderer: &mut R, scene: &Scene<'_>, origin: Point<i32, Logical>) -> Vec<SceneElement<R>>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer + crate::snapshot::SnapshotRenderer,
    R::TextureId: Clone + Texture + Send + 'static,
{
    let scale = Scale::from(scene.output.current_scale().fractional_scale());
    let mut elements = Vec::new();

    if let Some(lock_surface) = scene.lock {
        // Never composite an old desktop client's cursor or drag icon over
        // the lock screen. Only a cursor belonging to the current locker
        // is allowed on this branch.
        if let Some(lock_surface) = lock_surface {
            if let Some((icon, location)) = scene.named_cursor {
                if let Ok(element) = scene.cursor_paint.element_themed(renderer, icon, location, scale, scene.cursor_size, scene.cursor_theme) {
                    elements.push(SceneElement::Label(element));
                }
            }
            if let Some((surface, location)) = scene.pointer_overlays()[0] {
                elements.extend(surface_tree(renderer, surface, location, scale).into_iter().map(SceneElement::Surface));
            }
            elements.extend(surface_tree(
                renderer,
                lock_surface.wl_surface(),
                origin,
                scale,
            ).into_iter().map(SceneElement::Surface));
        }
        return elements;
    }

    if scene.overview.is_none() {
        if let Some((icon, location)) = scene.named_cursor {
            if let Ok(element) = scene.cursor_paint.element_themed(renderer, icon, location, scale, scene.cursor_size, scene.cursor_theme) {
                elements.push(SceneElement::Label(element));
            }
        }
    }
    for (surface, location) in scene.pointer_overlays().into_iter().flatten() {
        elements.extend(surface_tree(renderer, surface, location, scale).into_iter().map(SceneElement::Surface));
    }

    if let Some((view, paint)) = scene.overview {
        let opacity = entry_opacity(view.entering, view.reveal);
        if let Some((front, cards)) = overview_elements(renderer, scene, view, paint, scale, opacity, false) {
            elements.extend(front);
            elements.extend(cards);
            if let Some(area) = scene.space.output_geometry(scene.output) {
                gallery_solid(&mut elements, &paint.ids[42], area, scale, opacity * DIM_STRENGTH, BACKDROP);
            }
            // Keep the actual wallpaper behind the dim veil. During entry,
            // fade only the native surfaces not already represented in the
            // gallery, so every Wayland surface ID is drawn at most once.
            append_native_scene(renderer, &mut elements, scene, scale, 1.0 - opacity,
                |window| view.shows_live(window));
            return elements;
        }
    }
    if let Some((exit, paint)) = scene.overview_exit {
        let opacity = exit.opacity();
        if let Some((front, cards)) = overview_elements(renderer, scene, &exit.snapshot.view, paint, scale, opacity, true) {
            elements.extend(front);
            // Native destination windows remain live, on top of the faded
            // card backs; no surface from the old workspace is sampled here.
            for window in scene.windows.iter().rev() {
                if let Some(pose) = exit.pose(scene.space, window, scale) {
                    append_transformed(renderer, &mut elements, window, pose.transform,
                        pose.clip, scale, 1.0);
                }
            }
            elements.extend(cards);
            gallery_solid(&mut elements, &paint.ids[42], exit.area, scale, opacity * DIM_STRENGTH, BACKDROP);
            append_native_scene(renderer, &mut elements, scene, scale, 1.0 - opacity,
                |window| exit.contains(window));
            return elements;
        }
    }
    elements.extend(switcher_elements(renderer, scene, scale));
    elements.extend(osd_elements(renderer, scene, scale));
    append_native_scene(renderer, &mut elements, scene, scale, 1.0, |_| false);
    elements
}

/// Centered frosted Alt+Tab panel. Records the panel's identity and global
/// rectangle so the backdrop pass can blur directly behind it.
fn switcher_elements<R>(renderer: &mut R, scene: &Scene<'_>, scale: Scale<f64>) -> Vec<SceneElement<R>>
where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: Clone + Send + 'static {
    let Some((switcher, paint)) = scene.switcher else { return Vec::new(); };
    *paint.panel.borrow_mut() = None;
    if scene.lock.is_some() { return Vec::new(); }
    let Some(output_area) = scene.space.output_geometry(scene.output) else { return Vec::new(); };
    let zoom = zoom_logical_pivot(scene);
    let area = zoom.map_or(output_area, |(factor, pivot)| unzoomed_rect(output_area, factor, pivot));
    let raster_scale = (scale.x * zoom.map_or(1.0, |(factor, _)| factor)).ceil().clamp(1.0, 4.0) as i32;
    let mut elements = Vec::new();
    append_switcher_hud(renderer, &mut elements, switcher, paint, area, scale, raster_scale);
    elements
}

/// The HUD centered in `area`, with each visible card's app icon (from the
/// cache shared with the Overview) over its badge slot. A card whose icon is
/// missing or fails to import keeps its letter badge in the raster.
fn append_switcher_hud<R, W: PartialEq + crate::app_icons::ClientIconSource>(
    renderer: &mut R, elements: &mut Vec<SceneElement<R>>, switcher: &crate::switcher::WindowSwitcher<W>,
    paint: &crate::switcher::SwitcherPaint, area: Rectangle<i32, Logical>, scale: Scale<f64>, raster_scale: i32,
) where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: Clone + Send + 'static {
    use crate::switcher::{badge_rect, hud_size, BADGE, MINIMIZED_DIM};
    let range = switcher.visible_range();
    let (w, h) = hud_size(range.len());
    let (Some(x), Some(y)) = (area.loc.x.checked_add(((area.size.w - w) / 2).max(0)),
        area.loc.y.checked_add(((area.size.h - h) / 2).max(0))) else { return; };
    // Icons are in front of the HUD (earlier elements draw on top).
    let start = elements.len();
    let mut icons = Vec::with_capacity(range.len());
    for (slot, index) in range.enumerate() {
        let entry = &switcher.entries[index];
        let (bx, by, _, _) = badge_rect(slot);
        let drawn = Rectangle::<i32, Logical>::new((x.saturating_add(bx as i32), y.saturating_add(by as i32)).into(),
            (BADGE, BADGE).into());
        let alpha = if entry.minimized { MINIMIZED_DIM } else { 1.0 };
        let element = preview_physical_rect(drawn, scale).and_then(|physical|
            paint.icons.with_window_buffer(Some(entry.app_id.as_str()).filter(|app_id| !app_id.is_empty()),
                Some(&entry.window as &dyn crate::app_icons::ClientIconSource), BADGE, raster_scale, |buffer|
                MemoryRenderBufferRenderElement::from_buffer(renderer, physical.loc.to_f64(), buffer, Some(alpha),
                    None, None, Kind::Unspecified).ok()).flatten());
        icons.push(element.is_some());
        elements.extend(element.map(SceneElement::Label));
    }
    let hud = paint.with_hud(switcher, raster_scale, &icons, |buffer, geometry| {
        let bounds = Rectangle::new((x, y).into(), geometry.size.into());
        let physical = preview_physical_rect(bounds, scale)?;
        let (rw, rh) = geometry.raster;
        let element = MemoryRenderBufferRenderElement::from_buffer(
            renderer, physical.loc.to_f64(), buffer, Some(1.0),
            Some(Rectangle::from_size((f64::from(rw), f64::from(rh)).into())), Some(bounds.size),
            Kind::Unspecified).ok()?;
        let id = RenderElementInfo::id(&element).clone();
        let panel = Rectangle::new((x + geometry.panel.loc.x, y + geometry.panel.loc.y).into(), geometry.panel.size);
        *paint.panel.borrow_mut() = Some((id, panel));
        Some(SceneElement::Label(element))
    }).flatten();
    match hud {
        Some(hud) => elements.push(hud),
        // Without the panel, no icon floats on its own.
        None => elements.truncate(start),
    }
}

/// Bottom-center frosted OSD capsule. Records the capsule's identity and
/// global rectangle so the backdrop pass can blur directly behind it.
/// Zoom factor and logical pivot (pointer clamped into the output). The
/// OSD is part of the magnified scene, so it is placed where the *screen's*
/// usable bottom edge lands in unzoomed coordinates and scales up with it.
fn zoom_logical_pivot(scene: &Scene<'_>) -> Option<(f64, Point<f64, Logical>)> {
    let (factor, pointer) = scene.zoom?;
    if scene.lock.is_some() || !crate::zoom::is_zoomed(factor) { return None; }
    let area = scene.space.output_geometry(scene.output)?;
    let pivot = Point::from((pointer.x.clamp(f64::from(area.loc.x), f64::from(area.loc.x + area.size.w)),
        pointer.y.clamp(f64::from(area.loc.y), f64::from(area.loc.y + area.size.h))));
    Some((crate::zoom::clamp(factor), pivot))
}

/// Preimage of a screen rectangle under the magnification.
fn unzoomed_rect(rect: Rectangle<i32, Logical>, factor: f64, pivot: Point<f64, Logical>) -> Rectangle<i32, Logical> {
    let at = |value: i32, middle: f64| (middle + (f64::from(value) - middle) / factor).round() as i32;
    Rectangle::new((at(rect.loc.x, pivot.x), at(rect.loc.y, pivot.y)).into(),
        (((f64::from(rect.size.w) / factor).round() as i32).max(1), ((f64::from(rect.size.h) / factor).round() as i32).max(1)).into())
}

fn osd_elements<R>(renderer: &mut R, scene: &Scene<'_>, scale: Scale<f64>) -> Vec<SceneElement<R>>
where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: Clone + Send + 'static {
    let Some((kind, paint, opacity, area)) = scene.osd else { return Vec::new(); };
    *paint.pill.borrow_mut() = None;
    if scene.lock.is_some() || !(opacity > 0.0) { return Vec::new(); }
    let zoom = zoom_logical_pivot(scene);
    let usable = zoom.map_or(area, |(factor, pivot)| unzoomed_rect(area, factor, pivot));
    let raster_scale = (scale.x * zoom.map_or(1.0, |(factor, _)| factor)).ceil().clamp(1.0, 4.0) as i32;
    paint.with_osd(kind, raster_scale, |buffer, geometry| {
        let (x, y) = crate::osd::buffer_origin(usable, &geometry)?;
        let (w, h) = geometry.size;
        let bounds = Rectangle::new((x, y).into(), (w, h).into());
        let physical = preview_physical_rect(bounds, scale)?;
        let (rw, rh) = geometry.raster;
        let element = MemoryRenderBufferRenderElement::from_buffer(
            renderer, physical.loc.to_f64(), buffer, Some(opacity.clamp(0.0, 1.0)),
            Some(Rectangle::from_size((f64::from(rw), f64::from(rh)).into())), Some(bounds.size),
            Kind::Unspecified).ok()?;
        let id = RenderElementInfo::id(&element).clone();
        let pill = Rectangle::new((x + geometry.panel.loc.x, y + geometry.panel.loc.y).into(), geometry.panel.size);
        *paint.pill.borrow_mut() = Some((id, pill));
        Some(SceneElement::Label(element))
    }).flatten().into_iter().collect()
}

/// Frosted lavender drop zone inset from the snap target.
fn drop_preview_element<R>(renderer: &mut R, scene: &Scene<'_>, target: Rectangle<i32, Logical>,
    scale: Scale<f64>, opacity: f32) -> Option<SceneElement<R>>
where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: Clone + Send + 'static {
    let (paint, appearance, _) = scene.focus_ring.as_ref()?;
    let inset = 6.min(target.size.w / 4).min(target.size.h / 4).max(0);
    let rect = Rectangle::new((target.loc.x.checked_add(inset)?, target.loc.y.checked_add(inset)?).into(),
        (target.size.w - 2 * inset, target.size.h - 2 * inset).into());
    if rect.size.w <= 0 || rect.size.h <= 0 { return None; }
    let radius = appearance.corner_radius.max(12);
    let raster_scale = scale.x.ceil().clamp(1.0, 4.0) as i32;
    let element = paint.effects.with_drop_preview(rect.size.w, rect.size.h, radius, raster_scale,
        |buffer, placement| effect_element(renderer, buffer, placement, rect, scale, opacity)).flatten()?;
    *paint.effects.drop_panel.borrow_mut() = Some((RenderElementInfo::id(&element).clone(), rect));
    Some(element)
}

/// Anti-aliased rounded focus ring (with a liquid-glass glint when active).
#[allow(clippy::too_many_arguments)]
fn rounded_ring_element<R>(
    renderer: &mut R, paint: &crate::focus_ring::FocusRingPaint, rect: Rectangle<i32, Logical>,
    scale: Scale<f64>, opacity: f32, appearance: &crate::focus_ring::AppearanceConfig,
    active: bool, slot: usize,
) -> Option<SceneElement<R>> where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: Clone + Send + 'static {
    if !(opacity > 0.0) || (!active && slot >= crate::focus_ring::MAX_INACTIVE_SLOTS) { return None; }
    let color = if active { appearance.focus_ring_color } else { appearance.inactive_border_color };
    let raster_scale = scale.x.ceil().clamp(1.0, 4.0) as i32;
    paint.effects.with_ring(
        slot, rect.size.w, rect.size.h, appearance.corner_radius, appearance.focus_ring_width,
        appearance.focus_ring_gap, color, raster_scale, active,
        |buffer, placement| effect_element(renderer, buffer, placement, rect, scale, opacity),
    ).flatten()
}

/// Soft multi-layer drop shadow beneath a window.
#[allow(clippy::too_many_arguments)]
fn shadow_element<R>(
    renderer: &mut R, paint: &crate::focus_ring::FocusRingPaint, rect: Rectangle<i32, Logical>,
    scale: Scale<f64>, opacity: f32, appearance: &crate::focus_ring::AppearanceConfig,
    active: bool, slot: usize,
) -> Option<SceneElement<R>> where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: Clone + Send + 'static {
    if !(opacity > 0.0) || (!active && slot >= crate::focus_ring::MAX_INACTIVE_SLOTS) { return None; }
    let params = crate::window_effects::ShadowParams::from_config(appearance)?;
    let raster_scale = scale.x.ceil().clamp(1.0, 4.0) as i32;
    paint.effects.with_shadow(
        slot, rect.size.w, rect.size.h, &params, raster_scale, active,
        |buffer, placement| effect_element(renderer, buffer, placement, rect, scale, opacity),
    ).flatten()
}

/// Place a padded effect buffer around the window rectangle.
fn effect_element<R>(
    renderer: &mut R, buffer: &smithay::backend::renderer::element::memory::MemoryRenderBuffer,
    placement: crate::window_effects::Placement, rect: Rectangle<i32, Logical>,
    scale: Scale<f64>, opacity: f32,
) -> Option<SceneElement<R>> where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: Clone + Send + 'static {
    let m = placement.margin;
    let bounds = Rectangle::new(
        (rect.loc.x.checked_sub(m)?, rect.loc.y.checked_sub(m)?).into(),
        (rect.size.w.checked_add(2 * m)?, rect.size.h.checked_add(2 * m)?).into(),
    );
    bounds.loc.x.checked_add(bounds.size.w)?;
    bounds.loc.y.checked_add(bounds.size.h)?;
    let physical = preview_physical_rect(bounds, scale)?;
    let (w, h) = placement.raster;
    MemoryRenderBufferRenderElement::from_buffer(
        renderer, physical.loc.to_f64(), buffer, Some(opacity.min(1.0)),
        Some(Rectangle::from_size((f64::from(w), f64::from(h)).into())), Some(bounds.size),
        Kind::Unspecified,
    ).ok().map(SceneElement::Label)
}

/// Chrome shares the client's physical opening pivot and lifecycle opacity.
#[allow(clippy::too_many_arguments)]
fn append_ssd_titlebar<R>(
    renderer: &mut R, elements: &mut Vec<SceneElement<R>>, scene: &Scene<'_>, window: &Window,
    client: Rectangle<i32, Logical>, scale: Scale<f64>, alpha: f32, entering: f32,
    clip: Option<Rectangle<i32, Physical>>, active: bool, hover: bool,
    client_pose: Option<Rectangle<i32, Physical>>,
) where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: Clone + Send + 'static {
    if alpha <= 0.0 || scene.lock.is_some()
        || !crate::ssd::window_has_ssd(window, crate::shell::window_is_fullscreen(window)) { return; }
    let Some(paint) = scene.ssd_titlebars else { return; };
    let Some(surface) = window.wl_surface() else { return; };
    use std::hash::{Hash, Hasher};
    let mut hash = std::collections::hash_map::DefaultHasher::new();
    surface.id().hash(&mut hash);
    let slot = hash.finish() as usize;
    let fallback = crate::focus_ring::AppearanceConfig::default();
    let appearance = scene.focus_ring.as_ref().map_or(&fallback, |(_, appearance, _)| *appearance);
    let (tiled, maximized) = decoration_states(window);
    let radius = if maximized || (tiled && appearance.inner_gap == 0 && appearance.outer_gap == 0) {
        0
    } else { appearance.corner_radius };
    let title = crate::shell::title_and_app_id(window).0;
    let hovered = scene.ssd_hover.as_ref().filter(|(candidate, _)| hover && candidate == window)
        .map(|(_, button)| *button);
    let rect = crate::ssd::titlebar_rect(client);
    let Some(location) = checked_physical_point(rect.loc, scale) else { return; };
    let frame = crate::ssd::visual_frame_rect(client, true);
    let Some(center) = frame.loc.x.checked_add(frame.size.w / 2)
        .zip(frame.loc.y.checked_add(frame.size.h / 2))
        .and_then(|point| checked_physical_point(point.into(), scale)) else { return; };
    let raster_scale = scale.x.ceil().clamp(1.0, 4.0) as i32;
    if let Some(Ok(element)) = paint.with_buffer(slot, &title, rect.size.w, raster_scale,
        radius, active, maximized, hovered, |buffer|
            MemoryRenderBufferRenderElement::from_buffer(renderer, location.to_f64(), buffer, Some(alpha),
                None, Some(rect.size), Kind::Unspecified)) {
        let scaled = RescaleRenderElement::from_element(element, center,
            f64::from(crate::wm::animation::open_scale(entering)));
        let geometry = scaled.geometry(scale);
        let offset: Point<i32, Physical> = client_pose.and_then(|client| {
            Some((client.loc.x.checked_sub(geometry.loc.x)?,
                client.loc.y.checked_sub(geometry.loc.y.checked_add(geometry.size.h)?)?).into())
        }).unwrap_or_default();
        let moved = RelocateRenderElement::from_element(scaled, offset, Relocate::Relative);
        let bounds = clip.unwrap_or_else(|| moved.geometry(scale));
        if let Some(element) = CropRenderElement::from_element(moved, scale, bounds) {
            elements.push(SceneElement::Titlebar(element));
        }
    }
}

fn decoration_states(window: &Window) -> (bool, bool) {
    use smithay::reexports::wayland_protocols::xdg::shell::server::xdg_toplevel::State;
    window.toplevel().map_or((false, false), |toplevel| {
        let states = toplevel.current_state().states;
        (states.contains(State::TiledLeft) || states.contains(State::TiledRight)
            || states.contains(State::TiledTop) || states.contains(State::TiledBottom),
            states.contains(State::Maximized))
    })
}

fn append_live_titlebar<R>(renderer: &mut R, elements: &mut Vec<SceneElement<R>>, scene: &Scene<'_>,
    window: &Window, scale: Scale<f64>, opacity: f32, client_pose: Option<Rectangle<i32, Physical>>)
where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: Clone + Send + 'static {
    use crate::wm::geometry::ViewportClip;
    let Some(offset) = scene_window_offset(scene, window) else { return; };
    let clip = crate::shell::viewport_clip(window, scene_strip_area(scene, window), offset);
    if clip == ViewportClip::Hidden { return; }
    let Some(mut location) = scene.space.element_location(window) else { return; };
    let (dx, glide_alpha) = incoming_glide(scene, window);
    let Some(x) = location.x.checked_add(crate::shell::viewport_render_offset(window, offset))
        .and_then(|x| x.checked_add(dx)) else { return; };
    location.x = x;
    let crop = match clip {
        ViewportClip::Cell(rect) => {
            let Some(x) = rect.loc.x.checked_add(dx) else { return; };
            let Some(rect) = preview_physical_rect(Rectangle::new((x, rect.loc.y).into(), rect.size), scale) else { return; };
            Some(rect)
        }
        _ => None,
    };
    let active = scene.focus_ring.as_ref().is_some_and(|(_, _, focused)| focused.as_ref() == Some(window));
    let inactive = if !active && scene.overview.is_none() && !scene.fullscreen.contains(&window) {
        scene.focus_ring.as_ref().map_or(1.0, |(_, appearance, _)| appearance.inactive_opacity)
    } else { 1.0 };
    let entering = scene.window_fades.entering.iter().find(|(candidate, _)| candidate == window)
        .map_or(1.0, |(_, alpha)| *alpha);
    let opening = if clip == ViewportClip::Unrestricted { entering } else { 1.0 };
    append_ssd_titlebar(renderer, elements, scene, window, Rectangle::new(location, window.geometry().size),
        scale, opacity * inactive * glide_alpha * entering * crate::shell::window_rule_opacity(window),
        opening, crop, active, scene.overview.is_none() && scene.overview_exit.is_none(),
        client_pose.filter(|_| clip == ViewportClip::Unrestricted));
}

fn append_window_and_chrome<R>(renderer: &mut R, elements: &mut Vec<SceneElement<R>>, scene: &Scene<'_>,
    window: &Window, scale: Scale<f64>, opacity: f32, mut surfaces: Vec<SceneElement<R>>)
where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: Clone + Send + 'static {
    let root_id = window.wl_surface().map(|root| Id::from_wayland_resource(root.as_ref()));
    let root = surfaces.iter().position(|element| root_id.as_ref() == Some(element.id()));
    let client_pose = root.map(|index| surfaces[index].geometry(scale));
    if let Some(index) = root {
        elements.extend(surfaces.drain(..index));
    }
    append_live_titlebar(renderer, elements, scene, window, scale, opacity, client_pose);
    elements.extend(surfaces);
}

/// Draw the rest of the live desktop once. Background layers remain
/// visible underneath the dim veil, while panels and off-page windows fade.
fn append_native_scene<R>(
    renderer: &mut R, elements: &mut Vec<SceneElement<R>>, scene: &Scene<'_>,
    scale: Scale<f64>, opacity: f32, omit: impl Fn(&Window) -> bool,
) where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer + crate::snapshot::SnapshotRenderer, R::TextureId: Clone + Texture + Send + 'static {
    let output = scene.output;
    let origin = scene.space.output_geometry(output)
        .map(|geometry| geometry.loc).unwrap_or_else(|| output.current_location());
    if opacity > 0.0 {
        elements.extend(layer_elements(renderer, output, origin, Layer::Overlay, scale, opacity).into_iter().map(SceneElement::Surface));
        for window in scene.fullscreen.iter().rev().filter(|window| !omit(window)) {
            let surfaces = scene_window_elements(renderer, scene, window, scale, opacity);
            append_window_and_chrome(renderer, elements, scene, window, scale, opacity, surfaces);
        }
        elements.extend(layer_elements(renderer, output, origin, Layer::Top, scale, opacity).into_iter().map(SceneElement::Surface));
        // Snap Assist and drag previews sit below shell layers and fullscreen.
        // Overview's entry and exit can paint the desktop without either chooser.
        if scene.overview.is_none() && scene.overview_exit.is_none() {
            if let Some((preview, ghost_paint, marker_paint)) = &scene.strip_preview {
                if let Some(marker) = preview.geometry.marker {
                    elements.extend(marker_paint.elements::<R>(marker, scale));
                }
                elements.extend(ghost_paint.elements::<R>(preview.geometry.ghost, scale));
                elements.extend(strip_ghost_elements(renderer, preview, scale));
            }
            elements.extend(scene.thumbnail_paint.elements::<R>(renderer, scene, scale));
            for (rect, paint) in scene.previews.into_iter().flatten() {
                elements.extend(paint.elements::<R>(rect, scale));
            }
        }
        let mut inactive_slot = 0usize;
        let show_rings = scene.overview.is_none()
            && scene.overview_exit.is_none()
            && scene.lock.is_none()
            && scene.fullscreen.is_empty()
            && scene.strip_preview.is_none();
        for window in scene.windows.iter().rev() {
            if !scene.fullscreen.contains(window) && !omit(window)
                && !scene.strip_preview.as_ref().is_some_and(|(preview, _, _)| &preview.dragged == *window) {
                let surfaces = scene_window_elements(renderer, scene, window, scale, opacity);
                // Front-to-back: focus ring, window surfaces, drop shadow.
                let mut ring = Vec::new();
                let mut shadow = Vec::new();
                if let Some(dim) = scene.window_fades.modal_dim.as_ref().filter(|dim| &dim.parent == *window) {
                    // Front-to-back order: this lands over the parent and
                    // under any window already pushed (the modal dialog).
                    let (dx, alpha) = incoming_glide(scene, window);
                    let dim_rect = dim.rect.loc.x.checked_add(dx)
                        .map(|x| Rectangle::new((x, dim.rect.loc.y).into(), dim.rect.size));
                    if let Some(rect) = dim_rect {
                        let [r, g, b, a] = dim.color;
                        let rounded = scene.focus_ring.as_ref().and_then(|(paint, appearance, _)| {
                            paint.effects.with_modal_scrim(rect.size.w, rect.size.h, appearance.corner_radius,
                                [r, g, b, 1.0], scale.x.ceil().clamp(1.0, 4.0) as i32,
                                |buffer, placement| effect_element(renderer, buffer, placement, rect, scale,
                                    a * opacity * alpha)).flatten()
                        });
                        if let Some(element) = rounded {
                            elements.push(element);
                        } else if let Some(rect) = preview_physical_rect(rect, scale) {
                            elements.push(SolidColorRenderElement::new(dim.id.clone(), rect, dim.commit,
                                Color32F::new(r, g, b, 1.0) * (a * opacity * alpha), Kind::Unspecified).into());
                        }
                    }
                }

                if show_rings {
                    let (tiled, maximized) = decoration_states(window);
                    if let Some((paint, appearance, ref focused)) = scene.focus_ring {
                        let wants_shadow = crate::window_effects::shadow_applies(appearance, false, maximized, tiled);
                        if !tiled || wants_shadow {
                            if let (Some(offset), Some(mut location)) = (scene_window_offset(scene, window), scene.space.element_location(window)) {
                                if matches!(crate::shell::viewport_clip(window, scene_strip_area(scene, window), offset), crate::wm::geometry::ViewportClip::Unrestricted) {
                                    let (glide_dx, glide_alpha) = incoming_glide(scene, window);
                                    if let Some(x) = location.x.checked_add(crate::shell::viewport_render_offset(window, offset))
                                        .and_then(|x| x.checked_add(glide_dx)) {
                                        location.x = x;
                                        let base_rect = crate::ssd::visual_frame_rect(Rectangle::new(location, window.geometry().size),
                                            crate::ssd::window_has_ssd(window, crate::shell::window_is_fullscreen(window)));
                                        let entering = scene.window_fades.entering.iter()
                                            .find(|(candidate, _)| candidate == *window).map_or(1.0, |(_, a)| *a);
                                        let Some(rect) = opening_rect(base_rect, entering) else { continue; };
                                        let active = focused.as_ref() == Some(*window);
                                        let slot = if active { 0 } else {
                                            let current = inactive_slot;
                                            inactive_slot = inactive_slot.saturating_add(1);
                                            current
                                        };
                                        let ring_alpha = opacity * glide_alpha * entering
                                            * crate::shell::window_rule_opacity(window)
                                            * if active { 1.0 } else { appearance.inactive_opacity };
                                        if !tiled {
                                            if crate::window_effects::rounded_ring_applies(appearance) {
                                                ring.extend(rounded_ring_element(
                                                    renderer, paint, rect, scale, ring_alpha, appearance, active, slot));
                                            } else {
                                                ring.extend(
                                                    crate::focus_ring::build_ring_elements(
                                                        paint, rect, scale, ring_alpha, appearance, active, slot,
                                                    )
                                                    .into_iter()
                                                    .map(SceneElement::Preview),
                                                );
                                            }
                                        }
                                        if wants_shadow {
                                            shadow.extend(shadow_element(
                                                renderer, paint, rect, scale, ring_alpha, appearance, active, slot));
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                elements.extend(ring);
                append_window_and_chrome(renderer, elements, scene, window, scale, opacity, surfaces);
                elements.extend(shadow);
                if let Some((_, target)) = scene.drop_preview.as_ref().filter(|(dragged, _)| dragged == *window) {
                    if scene.lock.is_none() {
                        elements.extend(drop_preview_element(renderer, scene, *target, scale, opacity));
                    }
                }
            }
        }
        if scene.fullscreen.is_empty() {
            for (index, frame) in scene.close_frames.iter().rev().enumerate() {
                let faded = crate::snapshot::CloseFrame { alpha: frame.alpha * opacity, ..frame.clone() };
                // Separate cache slots keep closing snapshots independent of
                // the newly focused live window's effect identities.
                let slot = crate::focus_ring::MAX_INACTIVE_SLOTS + index + 1;
                if show_rings {
                    if let Some((paint, appearance, _)) = scene.focus_ring.as_ref() {
                        elements.extend(rounded_ring_element(renderer, paint, frame.rect, scale,
                            faded.alpha, appearance, true, slot));
                    }
                }
                if let Some(element) = renderer.close_element(&faded, scale) {
                    elements.push(SceneElement::Snapshot(element));
                }
                if show_rings {
                    if let Some((paint, appearance, _)) = scene.focus_ring.as_ref() {
                        elements.extend(shadow_element(renderer, paint, frame.rect, scale,
                            faded.alpha, appearance, true, slot));
                    }
                }
            }
            for leaving in scene.window_fades.leaving.iter().rev() {
                if !scene.windows.contains(&&leaving.window) && !omit(&leaving.window) {
                    let client_rect = leaving.rect.loc.x.checked_add(leaving.dx)
                        .map(|x| Rectangle::new((x, leaving.rect.loc.y).into(), leaving.rect.size));
                    let rect = client_rect.map(|rect| crate::ssd::visual_frame_rect(rect,
                        crate::ssd::window_has_ssd(&leaving.window, crate::shell::window_is_fullscreen(&leaving.window))));
                    let slot = inactive_slot;
                    inactive_slot = inactive_slot.saturating_add(1);
                    if show_rings {
                        if let (Some(rect), Some((paint, appearance, _))) = (rect, scene.focus_ring.as_ref()) {
                            elements.extend(rounded_ring_element(renderer, paint, rect, scale,
                                leaving.alpha * opacity, appearance, false, slot));
                        }
                    }
                    elements.extend(leaving_window_elements(renderer, leaving, scale, opacity));
                    if let Some(client) = client_rect {
                        append_ssd_titlebar(renderer, elements, scene, &leaving.window, client, scale,
                            leaving.alpha * opacity, 1.0, None, false, false, None);
                    }
                    if show_rings {
                        if let (Some(rect), Some((paint, appearance, _))) = (rect, scene.focus_ring.as_ref()) {
                            elements.extend(shadow_element(renderer, paint, rect, scale,
                                leaving.alpha * opacity, appearance, false, slot));
                        }
                    }
                }
            }
        }
        elements.extend(layer_elements(renderer, output, origin, Layer::Bottom, scale, opacity).into_iter().map(SceneElement::Surface));
    }
    elements.extend(layer_elements(renderer, output, origin, Layer::Background, scale, 1.0).into_iter().map(SceneElement::Surface));
    if scene.lock.is_none() {
        if let (Some(paint), Some((_, config, _)), Some(area)) =
            (scene.wallpaper, scene.focus_ring.as_ref(), scene.space.output_geometry(output))
        {
            if let Some(Ok(element)) = paint.with_buffer(config, area.size, |buffer| {
                MemoryRenderBufferRenderElement::from_buffer(renderer,
                    area.loc.to_f64().to_physical(scale), buffer, None,
                    Some(Rectangle::new((1.0, 1.0).into(), area.size.to_f64())),
                    Some(area.size), Kind::Unspecified)
            }) {
                elements.push(SceneElement::Label(element));
            }
        }
    }
}

/// Records which output each surface is primarily shown on and updates the
/// preferred fractional scale accordingly.
pub fn update_primary_outputs(scene: &Scene<'_>, states: &RenderElementStates) {
    let output = scene.output;
    let update = |surface: &WlSurface, data: &smithay::wayland::compositor::SurfaceData| {
        update_surface_primary_scanout_output(
            surface,
            output,
            data,
            states,
            |current, previous, candidate, rendered| {
                // Output-management heads can keep a retired Output alive.
                // It will never render again to clear its old primary role.
                // Compare identities, not names: a replug may reuse the name.
                if scene.space.outputs().any(|mapped| mapped == current) {
                    default_primary_scanout_output_compare(current, previous, candidate, rendered)
                } else {
                    candidate
                }
            },
        );
        if let Some(primary) = surface_primary_scanout_output(surface, data) {
            with_fractional_scale(data, |fractional| {
                fractional.set_preferred_scale(primary.current_scale().fractional_scale());
            });
        }
    };
    for window in &scene.windows {
        window.with_surfaces(update);
    }
    for layer in layer_map_for_output(output).layers() {
        layer.with_surfaces(update);
    }
    if let Some(Some(lock_surface)) = scene.lock {
        with_surfaces_surface_tree(lock_surface.wl_surface(), update);
    }
    for (surface, _) in scene.pointer_overlays().into_iter().flatten() {
        with_surfaces_surface_tree(surface, update);
    }
}

/// Whether a mapped native window is actually represented in the current scene.
fn window_visible_in_scene(scene: &Scene<'_>, window: &Window) -> bool {
    scene.lock.is_none()
        && scene.overview.map_or(true, |(view, _)| view.shows_live(window) || entry_opacity(view.entering, view.reveal) < 1.0)
        && scene.overview_exit.map_or(true, |(exit, _)| exit.contains(window) || exit.opacity() < 1.0)
        // The dragged tile is sampled at the ghost origin even when its
        // original viewport cell is hidden. Keep its callbacks/feedback live.
        && (scene.overview.is_some() || scene.overview_exit.is_some()
            || scene.strip_preview.as_ref().is_some_and(|(preview, _, _)| &preview.dragged == window)
            || scene_window_offset(scene, window).is_some_and(|offset|
                crate::shell::viewport_clip(window, scene_strip_area(scene, window), offset) != crate::wm::geometry::ViewportClip::Hidden))
}

fn layer_visible_in_scene(scene: &Scene<'_>, layer: Layer) -> bool {
    scene.lock.is_none() && (layer == Layer::Background
        || (scene.overview.map_or(true, |(view, _)| entry_opacity(view.entering, view.reveal) < 1.0)
            && scene.overview_exit.map_or(true, |(exit, _)| exit.opacity() < 1.0)))
}

/// Service occluded surfaces independently of render damage. The closure
/// deliberately returns no primary output, so an old scanout record cannot
/// bypass the one-second Smithay per-surface throttle.
pub fn send_occluded_frames(scene: &Scene<'_>, time: Duration) {
    let output = scene.output;
    let throttle = Some(Duration::from_secs(1));
    for window in &scene.windows {
        if !window_visible_in_scene(scene, window) {
            window.send_frame(output, time, throttle, |_, _| None);
        }
    }
    for layer in layer_map_for_output(output).layers() {
        if !layer_visible_in_scene(scene, layer.layer()) {
            layer.send_frame(output, time, throttle, |_, _| None);
        }
    }
}

/// Give hidden native windows throttled callbacks even if their old primary
/// output is still recorded. The visible live thumbnails stay responsive.
pub fn send_frames(scene: &Scene<'_>, time: Duration) {
    let output = scene.output;
    // Surfaces that are not primarily on this output get at most one callback a second.
    let throttle = Some(Duration::from_secs(1));
    // A rendered frame services both categories in one traversal. The
    // immutable scene's visibility (including viewport geometry) need not
    // be evaluated twice. Keep hidden surfaces on the non-primary path.
    for window in &scene.windows {
        if window_visible_in_scene(scene, window) {
            window.send_frame(output, time, throttle, surface_primary_scanout_output);
        } else {
            window.send_frame(output, time, throttle, |_, _| None);
        }
    }
    for layer in layer_map_for_output(output).layers() {
        if layer_visible_in_scene(scene, layer.layer()) {
            layer.send_frame(output, time, throttle, surface_primary_scanout_output);
        } else {
            layer.send_frame(output, time, throttle, |_, _| None);
        }
    }
    if let Some(Some(lock_surface)) = scene.lock {
        send_frames_surface_tree(
            lock_surface.wl_surface(),
            output,
            time,
            throttle,
            surface_primary_scanout_output,
        );
    }
    for (surface, _) in scene.pointer_overlays().into_iter().flatten() {
        send_frames_surface_tree(surface, output, time, throttle, surface_primary_scanout_output);
    }
}

/// Release fifo and commit-timing barriers for the frame just submitted.
/// Surfaces this frame shows follow the output's refresh; hidden ones fall
/// back to the once-a-second release, the same split as `send_frames`.
pub fn release_frame_barriers(scene: &Scene<'_>, time: Duration, period: Duration) -> crate::frame_barriers::Released {
    use crate::frame_barriers::{release_surface, Frame, Released};
    let frame = Frame { output: scene.output, target: time + period, period };
    let mut out = Released::default();
    for window in &scene.windows {
        let frame = window_visible_in_scene(scene, window).then_some(frame);
        window.with_surfaces(|surface, states| release_surface(surface, states, time, frame, &mut out));
    }
    for layer in layer_map_for_output(scene.output).layers() {
        let frame = layer_visible_in_scene(scene, layer.layer()).then_some(frame);
        layer.with_surfaces(|surface, states| release_surface(surface, states, time, frame, &mut out));
    }
    if let Some(Some(lock_surface)) = scene.lock {
        with_surfaces_surface_tree(lock_surface.wl_surface(), |surface, states| {
            release_surface(surface, states, time, Some(frame), &mut out);
        });
    }
    for (root, _) in scene.pointer_overlays().into_iter().flatten() {
        with_surfaces_surface_tree(root, |surface, states| {
            release_surface(surface, states, time, Some(frame), &mut out);
        });
    }
    out
}

/// Sends dmabuf feedback to the windows shown on this output. The
/// fullscreen window gets `scanout`, everything else `default`, so a client
/// leaving fullscreen goes back to the render node's formats. Smithay only
/// resends feedback that changed, and only to surfaces that asked for it.
pub fn send_dmabuf_feedback(scene: &Scene<'_>, default: &DmabufFeedback, scanout: &DmabufFeedback) {
    let output = scene.output;
    let fullscreen = scene.fullscreen.first().copied();
    for window in &scene.windows {
        let chosen = if fullscreen == Some(*window) { scanout } else { default };
        window.send_dmabuf_feedback(output, surface_primary_scanout_output, |_, _| chosen);
    }
    if let Some(window) = fullscreen {
        if !scene.windows.contains(&window) {
            window.send_dmabuf_feedback(output, surface_primary_scanout_output, |_, _| scanout);
        }
    }
}

/// Collects wp_presentation feedback for surfaces drawn in this frame.
pub fn take_presentation_feedback(
    scene: &Scene<'_>,
    states: &RenderElementStates,
) -> OutputPresentationFeedback {
    let output = scene.output;
    let mut feedback = OutputPresentationFeedback::new(output);
    let primary = |surface: &WlSurface, data: &smithay::wayland::compositor::SurfaceData| {
        if states.element_was_presented(surface) {
            surface_primary_scanout_output(surface, data)
        } else {
            None
        }
    };
    let flags = |surface: &WlSurface, _: &smithay::wayland::compositor::SurfaceData| {
        surface_presentation_feedback_flags_from_states(surface, states)
    };
    for (surface, _) in scene.pointer_overlays().into_iter().flatten() {
        take_presentation_feedback_surface_tree(surface, &mut feedback,
            primary, flags);
    }
    if let Some(lock_surface) = scene.lock {
        if let Some(lock_surface) = lock_surface {
            take_presentation_feedback_surface_tree(lock_surface.wl_surface(), &mut feedback,
                primary, flags);
        }
        return feedback;
    }
    for window in &scene.windows {
        if !window_visible_in_scene(scene, window) { continue; }
        window.take_presentation_feedback(&mut feedback, primary, flags);
    }
    for layer in layer_map_for_output(output).layers() {
        if layer_visible_in_scene(scene, layer.layer()) {
            layer.take_presentation_feedback(&mut feedback, primary, flags);
        }
    }
    feedback
}

/// Direct scanout bypasses the renderer. Report its one eligible
/// root to the same primary-output and presentation paths as a composed
/// frame, before frame callbacks and FIFO barriers consult that ownership.
/// The backend presents feedback only on an actual KMS page flip and
/// discards it when the same buffer is already on screen.
pub fn take_direct_scanout_feedback(scene: &Scene<'_>, window: &Window) -> OutputPresentationFeedback {
    use smithay::backend::renderer::element::{RenderElementPresentationState, RenderElementState};

    // The scanout gate requires an untransformed, opaque buffer exactly
    // matching the mode. No child, popup or other surface was scanned out.
    let (Some(root), Some(mode)) = (window.wl_surface(), scene.output.current_mode()) else {
        return OutputPresentationFeedback::new(scene.output);
    };
    let Ok(visible_area) = usize::try_from(i64::from(mode.size.w) * i64::from(mode.size.h)) else {
        return OutputPresentationFeedback::new(scene.output);
    };
    let mut states = RenderElementStates::default();
    states.states.insert(root.as_ref().into(), RenderElementState {
        visible_area,
        presentation_state: RenderElementPresentationState::ZeroCopy,
    });
    update_primary_outputs(scene, &states);
    take_presentation_feedback(scene, &states)
}

#[derive(Debug)]
pub enum ScreenshotError {
    Render(String),
    Encode(String),
}

impl std::fmt::Display for ScreenshotError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Render(err) => write!(f, "cannot render screenshot: {err}"),
            Self::Encode(err) => write!(f, "cannot write screenshot: {err}"),
        }
    }
}

impl std::error::Error for ScreenshotError {}

// A single bounded, tightly packed top-down frame. Keep acquisition separate
// from compression and publication so recording can consume pixels directly.
pub struct CapturedFrame {
    pub size: Size<i32, Physical>,
    pub rgba: Vec<u8>,
}

const MAX_CAPTURE_PIXELS: usize = 16_000_000;
static CAPTURE_SEQUENCE: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

fn rgba_byte_len(width: i32, height: i32) -> Result<usize, ScreenshotError> {
    let pixels = usize::try_from(width).ok().zip(usize::try_from(height).ok())
        .and_then(|(w, h)| w.checked_mul(h))
        .filter(|pixels| (1..=MAX_CAPTURE_PIXELS).contains(pixels));
    pixels.and_then(|n| n.checked_mul(4))
        .ok_or_else(|| ScreenshotError::Render("capture size exceeds 16 million pixels".into()))
}

pub fn capture_id() -> String {
    let timestamp = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default();
    let sequence = CAPTURE_SEQUENCE.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    format!("{}-{:09}-{}-{sequence}", timestamp.as_secs(), timestamp.subsec_nanos(), std::process::id())
}

/// A recording owns exactly one offscreen target and its damage history.
pub struct CaptureTarget<T> {
    target: T,
    tracker: OutputDamageTracker,
    size: Size<i32, Physical>,
    scale: f64,
}

/// One-shot captures never share pixels or damage history with a recording.
pub fn capture_rgba<R, T>(renderer: &mut R, scene: &Scene<'_>) -> Result<CapturedFrame, ScreenshotError>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer + crate::snapshot::SnapshotRenderer + Offscreen<T> + ExportMem,
    R::TextureId: Clone + Texture + Send + 'static,
{
    capture_rgba_inner::<R, T>(renderer, scene, &mut None, true)?
        .ok_or_else(|| ScreenshotError::Render("initial capture had no pixels".into()))
}

/// Return None only if the retained target has no new visible damage.
/// Any failure invalidates the target and its associated damage history.
pub fn capture_rgba_cached<R, T>(
    renderer: &mut R, scene: &Scene<'_>, cache: &mut Option<CaptureTarget<T>>,
) -> Result<Option<CapturedFrame>, ScreenshotError>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer + crate::snapshot::SnapshotRenderer + Offscreen<T> + ExportMem,
    R::TextureId: Clone + Texture + Send + 'static,
{
    capture_rgba_inner(renderer, scene, cache, false)
}

fn capture_rgba_inner<R, T>(
    renderer: &mut R, scene: &Scene<'_>, cache: &mut Option<CaptureTarget<T>>, allow_locked: bool,
) -> Result<Option<CapturedFrame>, ScreenshotError>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer + crate::snapshot::SnapshotRenderer + Offscreen<T> + ExportMem,
    R::TextureId: Clone + Texture + Send + 'static,
{
    let previous = cache.take();
    let render_err = |err: &dyn std::fmt::Display| ScreenshotError::Render(err.to_string());
    if scene.lock.is_some() && !allow_locked {
        return Err(ScreenshotError::Render("capture is disabled while locking or locked".into()));
    }
    let output = scene.output;
    let mode = output.current_mode()
        .ok_or_else(|| ScreenshotError::Render("output has no mode".into()))?;
    let size = mode.size;
    let byte_len = rgba_byte_len(size.w, size.h)?;
    let scale = output.current_scale().fractional_scale();
    let (mut target, age) = match previous {
        Some(target) if target.size == size && target.scale == scale => (target, 1),
        _ => {
            let target = renderer
                .create_buffer(Fourcc::Abgr8888, size.to_logical(1).to_buffer(1, Transform::Normal))
                .map_err(|err| render_err(&err))?;
            (CaptureTarget { target, tracker: OutputDamageTracker::new(size, scale, Transform::Normal),
                             size, scale }, 0)
        }
    };
    let elements = scene_elements(renderer, scene);
    let mapping = {
        let mut framebuffer = renderer.bind(&mut target.target).map_err(|err| render_err(&err))?;
        let changed = target.tracker
            .render_output(renderer, &mut framebuffer, age, &elements, scene.clear_color())
            .map_err(|err| render_err(&format!("{err:?}")))?.damage.is_some();
        if age == 1 && !changed {
            None
        } else {
            let region = Rectangle::from_size(size.to_logical(1).to_buffer(1, Transform::Normal));
            Some(renderer.copy_framebuffer(&framebuffer, region, Fourcc::Abgr8888)
                .map_err(|err| render_err(&err))?)
        }
    };
    let frame = if let Some(mapping) = mapping {
        // Keep the established top-down RGBA readback convention.
        let pixels = renderer.map_texture(&mapping).map_err(|err| render_err(&err))?;
        let pixels = pixels.get(..byte_len)
            .ok_or_else(|| ScreenshotError::Render("short pixel read-back".into()))?;
        Some(CapturedFrame { size, rgba: pixels.to_vec() })
    } else {
        None
    };
    *cache = Some(target);
    Ok(frame)
}

impl CapturedFrame {
    /// Publish a completed private file without truncating an existing path.
    /// The stage is in the destination directory; a hard link publishes it
    /// atomically without replacing a file or following a final symlink.
    pub fn save_png(&self, path: &Path) -> Result<(), ScreenshotError> {
        use std::{io::Write, os::unix::fs::OpenOptionsExt};
        let encode_err = |err: &dyn std::fmt::Display| ScreenshotError::Encode(err.to_string());
        if self.rgba.len() != rgba_byte_len(self.size.w, self.size.h)? {
            return Err(ScreenshotError::Encode("invalid frame length".into()));
        }
        let parent = path.parent().filter(|parent| !parent.as_os_str().is_empty())
            .unwrap_or_else(|| Path::new("."));
        let stage = parent.join(format!(".marshmallow-shot-{}.tmp", capture_id()));
        let file = std::fs::OpenOptions::new().write(true).create_new(true).mode(0o600)
            .open(&stage).map_err(|err| encode_err(&err))?;
        let result = (|| {
            let mut output = BufWriter::new(file);
            let width = u32::try_from(self.size.w).map_err(|err| encode_err(&err))?;
            let height = u32::try_from(self.size.h).map_err(|err| encode_err(&err))?;
            let mut encoder = png::Encoder::new(&mut output, width, height);
            encoder.set_color(png::ColorType::Rgba);
            encoder.set_depth(png::BitDepth::Eight);
            let mut writer = encoder.write_header().map_err(|err| encode_err(&err))?;
            writer.write_image_data(&self.rgba).map_err(|err| encode_err(&err))?;
            writer.finish().map_err(|err| encode_err(&err))?;
            output.flush().map_err(|err| encode_err(&err))?;
            output.get_ref().sync_all().map_err(|err| encode_err(&err))?;
            std::fs::hard_link(&stage, path).map_err(|err| encode_err(&err))
        })();
        // Never remove the destination, even on failure. Only our exclusive stage.
        let cleanup = std::fs::remove_file(&stage).map_err(|err| encode_err(&err));
        result.and(cleanup)
    }
}

/// Renders the scene into an offscreen buffer and writes it as an RGBA PNG.
pub fn capture_png<R, T>(renderer: &mut R, scene: &Scene<'_>, path: &Path) -> Result<Size<i32, Physical>, ScreenshotError>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer + crate::snapshot::SnapshotRenderer + Offscreen<T> + ExportMem,
    R::TextureId: Clone + Texture + Send + 'static,
{
    let render_err = |err: &dyn std::fmt::Display| ScreenshotError::Render(err.to_string());
    let output = scene.output;
    let mode = output
        .current_mode()
        .ok_or_else(|| ScreenshotError::Render("output has no mode".into()))?;
    let size = mode.size;
    let scale = output.current_scale().fractional_scale();

    let elements = scene_elements(renderer, scene);
    let mut target = renderer
        .create_buffer(Fourcc::Abgr8888, size.to_logical(1).to_buffer(1, Transform::Normal))
        .map_err(|err| render_err(&err))?;
    let mapping = {
        let mut framebuffer = renderer.bind(&mut target).map_err(|err| render_err(&err))?;
        let mut tracker = OutputDamageTracker::new(size, scale, Transform::Normal);
        tracker
            .render_output(renderer, &mut framebuffer, 0, &elements, scene.clear_color())
            .map_err(|err| render_err(&format!("{err:?}")))?;
        let region = Rectangle::from_size(size.to_logical(1).to_buffer(1, Transform::Normal));
        renderer
            .copy_framebuffer(&framebuffer, region, Fourcc::Abgr8888)
            .map_err(|err| render_err(&err))?
    };
    // Offscreen targets are rendered top-down by Smithay's damage tracker, so
    // the read-back rows are already in image order (GLES mappings report
    // `flipped()` for the raw GL convention, which does not apply here).
    let pixels = renderer.map_texture(&mapping).map_err(|err| render_err(&err))?;

    let width = usize::try_from(size.w).map_err(|err| render_err(&err))?;
    let height = usize::try_from(size.h).map_err(|err| render_err(&err))?;
    let stride = width * 4;
    if pixels.len() < stride * height {
        return Err(ScreenshotError::Render("short pixel read-back".into()));
    }
    let mut rgba = Vec::with_capacity(stride * height);
    for row in 0..height {
        rgba.extend_from_slice(&pixels[row * stride..(row + 1) * stride]);
    }

    write_png(path, size, &rgba)?;
    Ok(size)
}

fn write_png(path: &Path, size: Size<i32, Physical>, rgba: &[u8]) -> Result<(), ScreenshotError> {
    let encode_err = |err: &dyn std::fmt::Display| ScreenshotError::Encode(err.to_string());
    let width = u32::try_from(size.w).map_err(|err| encode_err(&err))?;
    let height = u32::try_from(size.h).map_err(|err| encode_err(&err))?;
    let file = File::create(path).map_err(|err| encode_err(&err))?;
    let mut encoder = png::Encoder::new(BufWriter::new(file), width, height);
    encoder.set_color(png::ColorType::Rgba);
    encoder.set_depth(png::BitDepth::Eight);
    let mut writer = encoder.write_header().map_err(|err| encode_err(&err))?;
    writer.write_image_data(rgba).map_err(|err| encode_err(&err))?;
    writer.finish().map_err(|err| encode_err(&err))
}

#[cfg(test)]
mod tests {
    use super::*;
    mod desktop_perf;

    #[test]
    fn ssd_titlebar_tracks_opening_workspace_and_minimize_without_decorating_csd() {
        let mut server = crate::test_support::TestServer::new();
        let mut client = server.connect();
        let csd = server.window(&mut client, 180, 120);
        let ssd = server.ssd_window(&mut client, 180, 120);
        assert!(crate::ssd::window_has_ssd(&ssd.window, false));
        server.state.space.map_element(ssd.window.clone(), (100, 100), false);
        server.state.space.map_element(csd.window.clone(), (400, 100), false);
        let (mut backend, _) = crate::backend::headless::init((800, 600), 60_000).unwrap();
        let cursor = CursorPaint::default();
        let thumbnails = ThumbnailPaint::default();
        let titlebars = crate::ssd::Titlebars::default();
        let paint = crate::focus_ring::FocusRingPaint::default();
        let appearance = crate::focus_ring::AppearanceConfig::default();
        let mut scene = Scene {
            usable: Rectangle::from_size((800, 600).into()), viewport_offset: 0, secondary_strips: Vec::new(),
            strip_settle_offsets: vec![], strip_preview: None, window_fades: Default::default(), close_frames: vec![],
            output: &server.state.output, space: &server.state.space,
            windows: vec![&csd.window, &ssd.window], fullscreen: vec![],
            lock: None, cursor: None, named_cursor: None, cursor_paint: &cursor, cursor_size: 24, cursor_theme: None,
            dnd_icon: None, previews: [None, None], assist_cards: vec![], thumbnail_paint: &thumbnails,
            overview: None, overview_exit: None, wallpaper: None,
            focus_ring: Some((&paint, &appearance, Some(ssd.window.clone()))),
            ssd_titlebars: Some(&titlebars), ssd_hover: None, switcher: None, osd: None, drop_preview: None, zoom: None,
        };
        let scale = Scale::from(1.0);
        let stable = global_scene_elements(backend.renderer(), &scene, (0, 0).into());
        let bars: Vec<_> = stable.iter().filter(|e| matches!(e, SceneElement::Titlebar(_))).collect();
        assert_eq!(bars.len(), 1, "CSD must never acquire compositor chrome");
        assert_eq!(bars[0].geometry(scale), Rectangle::new((100, 68).into(), (180, 32).into()));
        let undimmed = capture_rgba::<_, smithay::reexports::pixman::Image<'static, 'static>>(
            backend.renderer(), &scene).unwrap();
        scene.window_fades.modal_dim = Some(ModalDimScene {
            parent: ssd.window.clone(), rect: Rectangle::new((100, 68).into(), (180, 152).into()),
            id: Id::new(), commit: CommitCounter::default(), color: [0.08, 0.05, 0.09, 0.4],
        });
        let dimmed = capture_rgba::<_, smithay::reexports::pixman::Image<'static, 'static>>(
            backend.renderer(), &scene).unwrap();
        for (x, y) in [(190, 84), (190, 150)] {
            let pixel = (y * 800 + x) * 4;
            assert!(dimmed.rgba[pixel] < undimmed.rgba[pixel], "modal scrim covers chrome and client");
        }
        scene.window_fades.modal_dim = None;

        scene.window_fades.entering.push((ssd.window.clone(), 0.5));
        let opening = global_scene_elements(backend.renderer(), &scene, (0, 0).into());
        let bar = opening.iter().find(|e| matches!(e, SceneElement::Titlebar(_))).unwrap();
        let surface = opening.iter().find(|e| matches!(e, SceneElement::SsdClient(_) | SceneElement::Rounded(_))).unwrap();
        assert_eq!(bar.alpha(), 0.5);
        assert_eq!(bar.geometry(scale).loc.y + bar.geometry(scale).size.h, surface.geometry(scale).loc.y,
            "opening chrome must meet the scaled client without a seam");
        for factor in [1.0, 1.25, 1.5, 1.75, 2.0] {
            for alpha in [0.1, 0.5, 0.9, 0.999] {
                scene.window_fades.entering[0].1 = alpha;
                let scale = Scale::from(factor);
                let surfaces = scene_window_elements(backend.renderer(), &scene, &ssd.window, scale, 1.0);
                let mut elements = Vec::new();
                append_window_and_chrome(backend.renderer(), &mut elements, &scene, &ssd.window, scale, 1.0, surfaces);
                let bar = elements.iter().find(|e| matches!(e, SceneElement::Titlebar(_))).unwrap().geometry(scale);
                let client = elements.iter().find(|e| matches!(e, SceneElement::SsdClient(_) | SceneElement::Rounded(_))).unwrap().geometry(scale);
                assert_eq!(bar.loc.y + bar.size.h, client.loc.y, "scale {factor}, alpha {alpha}");
                assert_eq!(bar.loc.x, client.loc.x, "scale {factor}, alpha {alpha}");
            }
        }

        scene.window_fades.entering.clear();
        scene.window_fades.workspace = Some(WorkspaceScene { incoming_dx: 40, incoming_alpha: 0.7 });
        let sliding = global_scene_elements(backend.renderer(), &scene, (0, 0).into());
        let bar = sliding.iter().find(|e| matches!(e, SceneElement::Titlebar(_))).unwrap();
        assert_eq!(bar.geometry(scale).loc, (140, 68).into());
        assert_eq!(bar.alpha(), 0.7);

        scene.windows.clear();
        scene.window_fades = WindowFadeScene::default();
        scene.window_fades.leaving.push(LeavingWindow {
            window: ssd.window.clone(), rect: Rectangle::new((100, 100).into(), (180, 120).into()),
            alpha: 0.4, dx: -40,
        });
        let leaving = global_scene_elements(backend.renderer(), &scene, (0, 0).into());
        let bar = leaving.iter().find(|e| matches!(e, SceneElement::Titlebar(_))).unwrap();
        assert_eq!(bar.geometry(scale).loc, (60, 68).into());
        assert_eq!(bar.alpha(), 0.4);
        scene.lock = Some(None);
        assert!(global_scene_elements(backend.renderer(), &scene, (0, 0).into()).is_empty());
    }

    #[test]
    fn ssd_chrome_covers_root_buffer_extents_but_popups_stay_above_it() {
        use wayland_protocols::xdg::shell::client::xdg_positioner::{Anchor, Gravity};
        let mut server = crate::test_support::TestServer::new();
        let mut client = server.connect();
        let ssd = server.ssd_window(&mut client, 200, 160);
        let csd = server.window(&mut client, 200, 160);
        let red = server.buffer_color(&client, 200, 160, 0xff_ff_00_00);
        for window in [&ssd, &csd] {
            window.xdg.set_window_geometry(10, 50, 180, 100);
            window.surface.attach(Some(&red), 0, 0);
            window.surface.damage_buffer(0, 0, 200, 160);
            window.surface.commit();
        }
        server.roundtrip(&mut client);
        let qh = client.queue.handle();
        let positioner = client.data.wm_base.as_ref().unwrap().create_positioner(&qh, ());
        positioner.set_size(30, 30);
        positioner.set_anchor_rect(80, 0, 1, 1);
        positioner.set_anchor(Anchor::BottomRight);
        positioner.set_gravity(Gravity::BottomRight);
        positioner.set_offset(0, -20);
        let popup_surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
        let popup_xdg = client.data.wm_base.as_ref().unwrap().get_xdg_surface(&popup_surface, &qh, ());
        let popup = popup_xdg.get_popup(Some(&ssd.xdg), &positioner, &qh, ());
        popup_surface.commit();
        server.roundtrip(&mut client);
        popup_xdg.ack_configure(client.latest_configure(&popup_xdg));
        let green = server.buffer_color(&client, 30, 30, 0xff_00_ff_00);
        popup_xdg.set_window_geometry(0, 0, 30, 30);
        popup_surface.attach(Some(&green), 0, 0);
        popup_surface.commit();
        server.roundtrip(&mut client);
        server.state.space.map_element(ssd.window.clone(), (100, 100), false);
        server.state.space.map_element(csd.window.clone(), (400, 100), false);
        let (_, (popup_x, popup_y, _, _)) = client.data.popup_configures.iter().rev()
            .find(|(role, _)| role == &popup).unwrap();
        assert!((-32..0).contains(&(popup_y + 5)), "popup must overlap titlebar in this fixture");
        let (mut backend, _) = crate::backend::headless::init((800, 600), 60_000).unwrap();
        let cursor = CursorPaint::default();
        let thumbnails = ThumbnailPaint::default();
        let titlebars = crate::ssd::Titlebars::default();
        let scene = Scene {
            usable: Rectangle::from_size((800, 600).into()), viewport_offset: 0, secondary_strips: Vec::new(),
            strip_settle_offsets: vec![], strip_preview: None, window_fades: Default::default(), close_frames: vec![],
            output: &server.state.output, space: &server.state.space,
            windows: vec![&csd.window, &ssd.window], fullscreen: vec![],
            lock: None, cursor: None, named_cursor: None, cursor_paint: &cursor, cursor_size: 24, cursor_theme: None,
            dnd_icon: None, previews: [None, None], assist_cards: vec![], thumbnail_paint: &thumbnails,
            overview: None, overview_exit: None, wallpaper: None, focus_ring: None,
            ssd_titlebars: Some(&titlebars), ssd_hover: None, switcher: None, osd: None, drop_preview: None, zoom: None,
        };
        let frame = capture_rgba::<_, smithay::reexports::pixman::Image<'static, 'static>>(
            backend.renderer(), &scene).unwrap();
        let at = |x: usize, y: usize| &frame.rgba[(y * 800 + x) * 4..][..4];
        assert_ne!(at(130, 75), &[255, 0, 0, 255], "root overflow cannot cover SSD");
        assert_eq!(at(430, 75), &[255, 0, 0, 255], "CSD root extents remain untouched");
        assert_eq!(at((105 + popup_x) as usize, (105 + popup_y) as usize), &[0, 255, 0, 255],
            "popup stays above chrome");
    }

    #[test]
    fn lifecycle_effects_follow_open_close_and_workspace_poses() {
        let mut server = crate::test_support::TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 100, 80);
        server.state.space.map_element(window.window.clone(), (100, 100), false);
        let (mut backend, _) = crate::backend::headless::init((800, 600), 60_000).unwrap();
        let cursor = CursorPaint::default();
        let thumbnails = ThumbnailPaint::default();
        let paint = crate::focus_ring::FocusRingPaint::default();
        let appearance = crate::focus_ring::AppearanceConfig::default();
        let rect = Rectangle::new((100, 100).into(), (100, 80).into());
        let mut scene = Scene {
            usable: Rectangle::from_size((800, 600).into()), viewport_offset: 0, secondary_strips: Vec::new(),
            strip_settle_offsets: vec![], strip_preview: None, window_fades: Default::default(), close_frames: vec![],
            output: &server.state.output, space: &server.state.space, windows: vec![], fullscreen: vec![],
            lock: None, cursor: None, named_cursor: None, cursor_paint: &cursor, cursor_size: 24, cursor_theme: None,
            dnd_icon: None, previews: [None, None], assist_cards: vec![], thumbnail_paint: &thumbnails,
            overview: None, overview_exit: None, wallpaper: None,
            focus_ring: Some((&paint, &appearance, Some(window.window.clone()))),
            ssd_titlebars: None, ssd_hover: None, switcher: None, osd: None, drop_preview: None, zoom: None,
        };
        scene.window_fades.leaving.push(LeavingWindow {
            window: window.window.clone(), rect, alpha: 0.5, dx: -40,
        });
        let scale = Scale::from(1.0);
        let outgoing = global_scene_elements(backend.renderer(), &scene, (0, 0).into());
        let labels: Vec<_> = outgoing.iter().filter(|e| matches!(e, SceneElement::Label(_))).collect();
        assert_eq!(labels.len(), 2, "outgoing workspace retains ring and shadow");
        assert!(labels.iter().all(|e| e.alpha() == 0.5));
        assert!(labels.iter().all(|e| e.geometry(scale).loc.x < 60));

        scene.window_fades = WindowFadeScene::default();
        let texture = crate::snapshot::CloseTexture::capture_pixman(backend.renderer(), &window.window, rect.size, None).unwrap();
        scene.close_frames.push(crate::snapshot::CloseFrame { texture, rect, alpha: 0.4 });
        let closing = global_scene_elements(backend.renderer(), &scene, (0, 0).into());
        let labels: Vec<_> = closing.iter().filter(|e| matches!(e, SceneElement::Label(_))).collect();
        assert_eq!(labels.len(), 2, "closed snapshot retains fading ring and shadow");
        assert!(labels.iter().all(|e| e.alpha() == 0.4));

        scene.close_frames.clear();
        scene.windows.push(&window.window);
        scene.window_fades.entering.push((window.window.clone(), 0.0));
        let opening = global_scene_elements(backend.renderer(), &scene, (0, 0).into());
        assert!(opening.iter().all(|e| !matches!(e, SceneElement::Label(_))), "zero opacity hides decorations");
        scene.window_fades.entering[0].1 = 0.5;
        let opening = global_scene_elements(backend.renderer(), &scene, (0, 0).into());
        let surface = opening.iter().find(|e| matches!(e, SceneElement::Scaled(_) | SceneElement::Rounded(_))).unwrap();
        let ring = opening.iter().find(|e| matches!(e, SceneElement::Label(_))).unwrap();
        assert_eq!(ring.geometry(scale).size.w - surface.geometry(scale).size.w, 4,
            "opening ring follows scaled window bounds with a two-pixel rim");
        scene.window_fades = WindowFadeScene::default();
        let undimmed = capture_rgba::<_, smithay::reexports::pixman::Image<'static, 'static>>(
            backend.renderer(), &scene).unwrap();
        scene.window_fades.modal_dim = Some(ModalDimScene {
            parent: window.window.clone(), rect, id: Id::new(), commit: CommitCounter::default(),
            color: [0.08, 0.05, 0.09, 0.28],
        });
        let dimmed = capture_rgba::<_, smithay::reexports::pixman::Image<'static, 'static>>(
            backend.renderer(), &scene).unwrap();
        let corner = (100 * 800 + 100) * 4;
        let center = (140 * 800 + 150) * 4;
        assert_eq!(&dimmed.rgba[corner..corner + 4], &undimmed.rgba[corner..corner + 4],
            "modal dimming must preserve the parent's rounded corner cutout");
        assert!(dimmed.rgba[center] < undimmed.rgba[center], "parent interior must still dim");
        scene.lock = Some(None);
        assert!(global_scene_elements(backend.renderer(), &scene, (0, 0).into()).is_empty());
    }

    /// Capture one frame of `windows` (bottom to top) on a pixman 800x600 head.
    fn capture_windows(server: &crate::test_support::TestServer, backend: &mut crate::backend::headless::HeadlessBackend,
        appearance: &crate::focus_ring::AppearanceConfig, windows: &[&Window], fullscreen: Vec<&Window>,
        ssd: bool, drop_preview: Option<(Window, Rectangle<i32, Logical>)>) -> CapturedFrame {
        capture_windows_with(server, backend, &crate::focus_ring::FocusRingPaint::default(), appearance,
            windows, fullscreen, ssd, drop_preview)
    }

    #[allow(clippy::too_many_arguments)]
    fn capture_windows_with(server: &crate::test_support::TestServer, backend: &mut crate::backend::headless::HeadlessBackend,
        paint: &crate::focus_ring::FocusRingPaint,
        appearance: &crate::focus_ring::AppearanceConfig, windows: &[&Window], fullscreen: Vec<&Window>,
        ssd: bool, drop_preview: Option<(Window, Rectangle<i32, Logical>)>) -> CapturedFrame {
        let cursor = CursorPaint::default();
        let thumbnails = ThumbnailPaint::default();
        let titlebars = crate::ssd::Titlebars::default();
        let scene = Scene {
            usable: Rectangle::from_size((800, 600).into()), viewport_offset: 0, secondary_strips: Vec::new(),
            strip_settle_offsets: vec![], strip_preview: None, window_fades: Default::default(), close_frames: vec![],
            output: &server.state.output, space: &server.state.space, windows: windows.to_vec(), fullscreen,
            lock: None, cursor: None, named_cursor: None, cursor_paint: &cursor, cursor_size: 24, cursor_theme: None,
            dnd_icon: None, previews: [None, None], assist_cards: vec![], thumbnail_paint: &thumbnails,
            overview: None, overview_exit: None, wallpaper: None,
            focus_ring: Some((paint, appearance, windows.last().map(|window| (*window).clone()))),
            ssd_titlebars: ssd.then_some(&titlebars), ssd_hover: None, switcher: None, osd: None, drop_preview, zoom: None,
        };
        backend.capture_rgba(&scene).unwrap()
    }

    fn solid_window(server: &mut crate::test_support::TestServer, client: &mut crate::test_support::TestClient,
        ssd: bool, size: (i32, i32), argb: u32, at: (i32, i32)) -> crate::test_support::TestWindow {
        let window = if ssd { server.ssd_window(client, size.0, size.1) } else { server.window(client, size.0, size.1) };
        let buffer = server.buffer_color(client, size.0, size.1, argb);
        window.surface.attach(Some(&buffer), 0, 0);
        window.surface.damage_buffer(0, 0, size.0, size.1);
        window.surface.commit();
        server.roundtrip(client);
        server.state.space.map_element(window.window.clone(), at, false);
        window
    }

    fn rounded_appearance(radius: i32) -> crate::focus_ring::AppearanceConfig {
        crate::focus_ring::AppearanceConfig {
            corner_radius: radius, focus_ring_width: 0, shadow_enabled: false, inactive_opacity: 1.0,
            ..Default::default()
        }
    }

    fn pixel_at(frame: &CapturedFrame, x: usize, y: usize) -> [u8; 4] {
        let i = (y * 800 + x) * 4;
        [frame.rgba[i], frame.rgba[i + 1], frame.rgba[i + 2], frame.rgba[i + 3]]
    }

    #[test]
    fn pixman_rounded_csd_keeps_root_pixels_outside_window_geometry() {
        rounded_csd_extents(false);
    }

    #[test]
    #[ignore = "requires surfaceless EGL; run with LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless"]
    fn gles_rounded_csd_keeps_root_pixels_outside_window_geometry() {
        rounded_csd_extents(true);
    }

    fn rounded_csd_extents(gles: bool) {
        let mut server = crate::test_support::TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 120, 100);
        let region = client.data.compositor.as_ref().unwrap().create_region(&client.queue.handle(), ());
        region.add(0, 0, 120, 100);
        window.xdg.set_window_geometry(10, 10, 100, 80);
        let (mut backend, _) = crate::backend::headless::init_with_renderer((800, 600), 60_000, gles, None).unwrap();
        // An opaque root exposes erroneous zero writes; a premultiplied
        // translucent one exercises client-drawn shadows on the next commit.
        for (argb, opaque) in [(0xff_ff_00_00, Some(&region)), (0x80_80_00_00, None)] {
            window.surface.set_opaque_region(opaque);
            let buffer = server.buffer_color(&client, 120, 100, argb);
            window.surface.attach(Some(&buffer), 0, 0);
            window.surface.damage_buffer(0, 0, 120, 100);
            window.surface.commit();
            server.roundtrip(&mut client);
            server.state.space.map_element(window.window.clone(), (100, 100), false);
            let frame = capture_windows(&server, &mut backend, &rounded_appearance(12), &[&window.window], vec![], false, None);
            let background = pixel_at(&frame, 40, 40);
            let inside = pixel_at(&frame, 150, 140);
            if opaque.is_some() {
                assert_eq!(inside, [255, 0, 0, 255]);
            } else {
                assert!(inside[0] > background[0] && inside[0] < 255 && inside[3] == 255);
            }
            for (x, y) in [(100, 100), (199, 100), (100, 179), (199, 179), (89, 140), (210, 140)] {
                assert_eq!(pixel_at(&frame, x, y), background, "rounded corner or outside the root at ({x},{y})");
            }
            for (x, y) in [(95, 140), (205, 140), (150, 95), (150, 185)] {
                assert_eq!(pixel_at(&frame, x, y), inside, "CSD root at ({x},{y})");
            }
        }
        region.destroy();
    }

    #[test]
    fn ringless_window_content_is_clipped_to_the_corner_radius() { ringless_clip(false); }

    #[test]
    #[ignore = "requires surfaceless EGL; run with LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless"]
    fn gles_ringless_window_content_is_clipped_by_the_shader() {
        ringless_clip(true);
    }

    fn ringless_clip(gles: bool) {
        let mut server = crate::test_support::TestServer::new();
        let mut client = server.connect();
        let window = solid_window(&mut server, &mut client, false, (100, 80), 0xff_ff_00_00, (100, 100));
        let (mut backend, _) = crate::backend::headless::init_with_renderer((800, 600), 60_000, gles, None).unwrap();
        let appearance = rounded_appearance(16);
        let frame = capture_windows(&server, &mut backend, &appearance, &[&window.window], vec![], false, None);
        let background = pixel_at(&frame, 20, 20);
        assert_ne!(background, [255, 0, 0, 255]);
        for (x, y) in [(100, 100), (199, 100), (100, 179), (199, 179)] {
            assert_eq!(pixel_at(&frame, x, y), background, "extreme corner ({x},{y}) shows the background");
        }
        for (x, y) in [(150, 140), (116, 116), (100, 140), (150, 100), (183, 163)] {
            assert_eq!(pixel_at(&frame, x, y), [255, 0, 0, 255], "interior ({x},{y}) keeps the window colour");
        }
        // 0.26px outside the arc: the shader anti-aliases the rim, pixman cuts it.
        let rim = pixel_at(&frame, 104, 104);
        if gles {
            assert!(rim[0] > background[0] + 20 && rim[0] < 235, "GLES rim is anti-aliased, got {rim:?}");
        } else {
            assert_eq!(rim, background, "pixman clips the rim to the background");
        }
        // Unclipped fast paths: square corners, fullscreen and maximized-like policy.
        let square = rounded_appearance(0);
        let frame = capture_windows(&server, &mut backend, &square, &[&window.window], vec![], false, None);
        assert_eq!(pixel_at(&frame, 100, 100), [255, 0, 0, 255], "corner_radius = 0 never clips");
        let frame = capture_windows(&server, &mut backend, &appearance, &[&window.window], vec![&window.window], false, None);
        assert_eq!(pixel_at(&frame, 100, 100), [255, 0, 0, 255], "fullscreen windows stay square");
    }

    #[test]
    fn ssd_window_rounds_all_four_outer_corners_without_a_ring() { ssd_corners(false); }

    #[test]
    #[ignore = "requires surfaceless EGL; run with LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless"]
    fn gles_ssd_window_rounds_all_four_outer_corners_without_a_ring() { ssd_corners(true); }

    fn ssd_corners(gles: bool) {
        let mut server = crate::test_support::TestServer::new();
        let mut client = server.connect();
        let window = solid_window(&mut server, &mut client, true, (100, 80), 0xff_ff_00_00, (100, 100));
        let (mut backend, _) = crate::backend::headless::init_with_renderer((800, 600), 60_000, gles, None).unwrap();
        let appearance = rounded_appearance(16);
        let frame = capture_windows(&server, &mut backend, &appearance, &[&window.window], vec![], true, None);
        let background = pixel_at(&frame, 20, 20);
        // Top corners belong to the 32px titlebar, bottom corners to the client.
        for (x, y) in [(100, 68), (199, 68), (100, 179), (199, 179)] {
            assert_eq!(pixel_at(&frame, x, y), background, "outer corner ({x},{y}) is rounded");
        }
        assert_eq!(pixel_at(&frame, 150, 140), [255, 0, 0, 255]);
        assert_eq!(pixel_at(&frame, 100, 140), [255, 0, 0, 255], "straight client edge stays square");
    }

    #[test]
    fn drag_snap_drop_preview_blurs_the_desktop_beneath_it() { drop_preview_blur(false); }

    #[test]
    #[ignore = "requires surfaceless EGL; run with LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless"]
    fn gles_drag_snap_drop_preview_blurs_the_desktop_beneath_it() { drop_preview_blur(true); }

    fn drop_preview_blur(gles: bool) {
        let mut server = crate::test_support::TestServer::new();
        let mut client = server.connect();
        let red = solid_window(&mut server, &mut client, false, (100, 100), 0xff_ff_00_00, (100, 100));
        let blue = solid_window(&mut server, &mut client, false, (100, 100), 0xff_00_00_ff, (200, 100));
        let dragged = solid_window(&mut server, &mut client, false, (60, 40), 0xff_ff_ff_ff, (600, 400));
        let (mut backend, _) = crate::backend::headless::init_with_renderer((800, 600), 60_000, gles, None).unwrap();
        let target = Rectangle::new((150, 110).into(), (100, 80).into());
        let windows = [&red.window, &blue.window, &dragged.window];
        let mut appearance = rounded_appearance(0);
        appearance.blur_enabled = false;
        let sharp = capture_windows(&server, &mut backend, &appearance, &windows, vec![], false,
            Some((dragged.window.clone(), target)));
        appearance.blur_enabled = true;
        appearance.blur_radius = 12;
        appearance.blur_passes = 3;
        appearance.blur_noise = 0.0;
        let frosted = capture_windows(&server, &mut backend, &appearance, &windows, vec![], false,
            Some((dragged.window.clone(), target)));
        // Two pixels left of the red/blue seam, inside the inset drop zone.
        let (sharp, frosted) = (pixel_at(&sharp, 198, 150), pixel_at(&frosted, 198, 150));
        assert!(frosted[2] > sharp[2] + 40, "blue must bleed across the seam: sharp {sharp:?}, frosted {frosted:?}");
        assert!(frosted[0] < sharp[0], "red recedes near the seam: sharp {sharp:?}, frosted {frosted:?}");
        #[cfg(test)]
        if gles {
            assert!(super::gles_blur::BLUR_RUNS.with(std::cell::Cell::get) > 0,
                "the GLES drop zone must be frosted by the GPU shader chain, not the CPU fallback");
        }
        // Far from the seam the glass is still flat red-tinted lavender.
        assert_eq!(pixel_at(&capture_windows(&server, &mut backend, &appearance, &windows, vec![], false, None), 198, 150),
            [255, 0, 0, 255], "no preview, no blur");
    }

    #[test]
    #[ignore = "requires surfaceless EGL; run with LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless"]
    fn gles_static_frames_reuse_the_blurred_texture_without_gpu_passes() {
        let mut server = crate::test_support::TestServer::new();
        let mut client = server.connect();
        let red = solid_window(&mut server, &mut client, false, (100, 100), 0xff_ff_00_00, (100, 100));
        let blue = solid_window(&mut server, &mut client, false, (100, 100), 0xff_00_00_ff, (200, 100));
        let dragged = solid_window(&mut server, &mut client, false, (60, 40), 0xff_ff_ff_ff, (600, 400));
        let (mut backend, _) = crate::backend::headless::init_with_renderer((800, 600), 60_000, true, None).unwrap();
        let target = Rectangle::new((150, 110).into(), (100, 80).into());
        let windows = [&red.window, &blue.window, &dragged.window];
        let appearance = rounded_appearance(0);
        let paint = crate::focus_ring::FocusRingPaint::default();
        let runs = || super::gles_blur::BLUR_RUNS.with(std::cell::Cell::get);
        let first = capture_windows_with(&server, &mut backend, &paint, &appearance, &windows, vec![], false,
            Some((dragged.window.clone(), target)));
        assert_eq!(runs(), 1, "the first frame runs one blur chain");
        let second = capture_windows_with(&server, &mut backend, &paint, &appearance, &windows, vec![], false,
            Some((dragged.window.clone(), target)));
        assert_eq!(runs(), 1, "an unchanged backdrop executes zero GPU blur passes");
        assert_eq!(first.rgba, second.rgba);
    }

    #[test]
    fn secondary_output_composites_global_window_and_cursor_in_local_pixels() {
        let mut server = crate::test_support::TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 30, 30);
        server.state.space.map_element(window.window.clone(), (820, -90), false);
        let (mut backend, output) = crate::backend::headless::init((100, 100), 60_000).unwrap();
        output.change_current_state(None, None, None, Some((800, -120).into()));
        server.state.space.map_output(&output, (800, -120));
        let qh = client.queue.handle();
        let cursor = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
        let buffer = server.buffer_color(&client, 8, 8, 0xff_00_ff_00);
        cursor.attach(Some(&buffer), 0, 0);
        cursor.damage_buffer(0, 0, 8, 8);
        cursor.commit();
        server.roundtrip(&mut client);
        let cursor = server.surface(&client, &cursor);
        let cursor_paint = CursorPaint::default();
        let thumbnails = ThumbnailPaint::default();
        let scene = Scene {
            usable: Rectangle::from_size((800, 600).into()), viewport_offset: 0, secondary_strips: Vec::new(),
            strip_settle_offsets: vec![], strip_preview: None, window_fades: Default::default(), close_frames: vec![],
            output: &output, space: &server.state.space, windows: vec![&window.window], fullscreen: vec![],
            lock: None, cursor: Some((&cursor, (870, -80).into())), named_cursor: None,
            cursor_paint: &cursor_paint, cursor_size: 32, cursor_theme: None, dnd_icon: None, previews: [None, None], assist_cards: vec![],
            thumbnail_paint: &thumbnails, overview: None, overview_exit: None,
            focus_ring: None, wallpaper: None,
            ssd_titlebars: None, ssd_hover: None, switcher: None, osd: None, drop_preview: None, zoom: None,
        };
        let frame = capture_rgba::<_, smithay::reexports::pixman::Image<'static, 'static>>(backend.renderer(), &scene).unwrap();
        let pixel = |x: usize, y: usize| &frame.rgba[(y * 100 + x) * 4..][..4];
        assert_eq!(pixel(25, 35), &[255, 255, 255, 255]);
        assert_eq!(pixel(72, 42), &[0, 255, 0, 255]);
        assert_ne!(pixel(5, 5), &[255, 255, 255, 255]);
    }

    #[test]
    fn named_cursor_is_drawn_above_a_live_lock_surface() {
        let mut server = crate::test_support::TestServer::new();
        let mut client = server.connect();
        let qh = client.queue.handle();
        let lock = client.data.lock_manager.as_ref().unwrap().lock(&qh, ());
        server.roundtrip(&mut client);
        let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
        let role = lock.get_lock_surface(&surface, client.data.output.as_ref().unwrap(), &qh, ());
        server.roundtrip(&mut client);
        let (_, serial, width, height) = client.data.lock_configures.last().unwrap();
        role.ack_configure(*serial);
        let buffer = server.buffer(&client, *width as i32, *height as i32);
        surface.attach(Some(&buffer), 0, 0);
        surface.commit();
        server.roundtrip(&mut client);
        let lock_surface = server.state.lock_surface.as_ref().unwrap();
        let (mut backend, _) = crate::backend::headless::init((800, 600), 60_000).unwrap();
        let cursor_paint = CursorPaint::default();
        let thumbnails = ThumbnailPaint::default();
        let mut scene = Scene {
            usable: Rectangle::from_size((800, 600).into()), viewport_offset: 0, secondary_strips: Vec::new(),
            strip_settle_offsets: vec![], strip_preview: None, window_fades: Default::default(), close_frames: vec![],
            output: &server.state.output, space: &server.state.space, windows: vec![], fullscreen: vec![],
            lock: Some(Some(lock_surface)), cursor: None, named_cursor: Some((CursorIcon::Default, (50.0, 50.0).into())),
            cursor_paint: &cursor_paint, cursor_size: 32, cursor_theme: None, dnd_icon: None, previews: [None, None], assist_cards: vec![],
            thumbnail_paint: &thumbnails, overview: None, overview_exit: None,
            focus_ring: None, wallpaper: None,
            ssd_titlebars: None, ssd_hover: None, switcher: None, osd: None, drop_preview: None, zoom: None,
        };
        let with_cursor = scene_elements(backend.renderer(), &scene);
        assert!(with_cursor.iter().any(|element| element.geometry(Scale::from(1.0)).size == (32, 32).into()));
        scene.named_cursor = None;
        let without_cursor = scene_elements(backend.renderer(), &scene);
        assert!(!without_cursor.iter().any(|element| element.geometry(Scale::from(1.0)).size == (32, 32).into()));
    }

    #[test]
    fn captured_png_does_not_replace_an_existing_file() {
        let dir = std::env::temp_dir().join(format!("mm-png-{}", capture_id()));
        std::fs::create_dir(&dir).unwrap();
        let path = dir.join("shot.png");
        std::fs::write(&path, b"existing").unwrap();
        let frame = CapturedFrame { size: (2, 1).into(), rgba: vec![255; 8] };
        assert!(frame.save_png(&path).is_err());
        assert_eq!(std::fs::read(&path).unwrap(), b"existing");
        assert_eq!(std::fs::read_dir(&dir).unwrap().count(), 1);
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn recording_capture_reuses_unchanged_pixels_and_discards_on_lock() {
        let (mut backend, output) = crate::backend::headless::init((64, 64), 60_000).unwrap();
        let space = Space::<Window>::default();
        let paint = PreviewPaint::default();
        let cursor_paint = CursorPaint::default();
        let thumbnail_paint = ThumbnailPaint::default();
        let mut scene = Scene {
            usable: Rectangle::from_size((64, 64).into()), viewport_offset: 0, secondary_strips: Vec::new(),
            strip_settle_offsets: vec![], strip_preview: None, window_fades: Default::default(), close_frames: vec![],
            output: &output, space: &space, windows: vec![], fullscreen: vec![],
            lock: None, cursor: None, named_cursor: None, cursor_paint: &cursor_paint, cursor_size: 32, cursor_theme: None,
            dnd_icon: None, previews: [None, None], assist_cards: vec![],
            thumbnail_paint: &thumbnail_paint, overview: None, overview_exit: None,
            focus_ring: None, wallpaper: None,
            ssd_titlebars: None, ssd_hover: None, switcher: None, osd: None, drop_preview: None, zoom: None,
        };
        let mut cache = None;
        let first = capture_rgba_cached::<_, smithay::reexports::pixman::Image<'static, 'static>>(
            backend.renderer(), &scene, &mut cache).unwrap().unwrap();
        assert_eq!(first.rgba.len(), 64 * 64 * 4);
        assert!(capture_rgba_cached(backend.renderer(), &scene, &mut cache).unwrap().is_none());
        scene.previews[1] = Some((Rectangle::new((8, 8).into(), (24, 24).into()), &paint));
        let changed = capture_rgba_cached(backend.renderer(), &scene, &mut cache).unwrap().unwrap();
        assert_ne!(first.rgba, changed.rgba);
        let full = capture_rgba::<_, smithay::reexports::pixman::Image<'static, 'static>>(
            backend.renderer(), &scene).unwrap();
        assert_eq!(changed.rgba, full.rgba);
        scene.previews[1] = None;
        assert_eq!(capture_rgba_cached(backend.renderer(), &scene, &mut cache).unwrap().unwrap().rgba, first.rgba);
        scene.lock = Some(None);
        assert!(capture_rgba_cached(backend.renderer(), &scene, &mut cache).is_err());
        assert!(cache.is_none());
    }

    #[test]
    fn minimap_preserves_aspect_and_clips_offscreen_windows() {
        let area = Rectangle::new((-100, 30).into(), (1600, 900).into());
        let tile = Rectangle::new((20, 40).into(), (140, 90).into());
        let frame = minimap_frame(area, tile).unwrap();
        assert_eq!(frame.size, (106, 60).into());
        assert_eq!(project_minimap(area, frame, area), Some(frame));
        let left = Rectangle::new((-200, 30).into(), (900, 900).into());
        let right = Rectangle::new((700, 30).into(), (1000, 900).into());
        let a = project_minimap(area, frame, left).unwrap();
        let b = project_minimap(area, frame, right).unwrap();
        assert_eq!(a.loc, frame.loc);
        assert_eq!(a.size.w, 53);
        assert_eq!(b.loc.x, frame.loc.x + 53);
        assert_eq!(b.size.w, 53);
        assert_eq!(project_minimap(area, frame, Rectangle::new((1500, 30).into(), (10, 10).into())), None);
        let tiny = project_minimap(area, frame, Rectangle::new((1499, 929).into(), (1, 1).into())).unwrap();
        assert_eq!(tiny.size, (1, 1).into());
    }

    #[test]
    fn minimap_extreme_coordinates_are_bounded() {
        let area = Rectangle::new((i32::MIN, i32::MIN).into(), (i32::MAX, i32::MAX).into());
        let frame = Rectangle::new((10, 10).into(), (100, 100).into());
        assert_eq!(project_minimap(area, frame, area), Some(frame));
        assert!(project_minimap(area, frame, Rectangle::new((i32::MAX, i32::MAX).into(), (10, 10).into())).is_none());
        assert!(project_minimap(area, frame, Rectangle::new((0, 0).into(), (0, 1).into())).is_none());
        assert!(minimap_frame(area, Rectangle::new((0, 0).into(), (12, 24).into())).is_none());
    }

    #[test]
    fn pixman_renders_cached_title_pixels_and_damages_changed_text() {
        use smithay::{backend::renderer::{element::Element as _, pixman::PixmanRenderer, Bind},
            reexports::pixman::Image};
        let mut renderer = PixmanRenderer::new().unwrap();
        let paint = OverviewPaint::default();
        let size: Size<i32, Physical> = (320, 100).into();
        let rect = Rectangle::new((20, 12).into(), (180, 22).into());
        let scale = Scale::from(1.25);
        let mut target: Image<'static, 'static> = renderer.create_buffer(Fourcc::Abgr8888,
            size.to_logical(1).to_buffer(1, Transform::Normal)).unwrap();
        let mut tracker = OutputDamageTracker::new(size, 1.25, Transform::Normal);
        let mut first = Vec::new();
        append_label(&mut renderer, &mut first, &paint, 0, "Blender 캐릭터", rect, scale, 1.0);
        assert_eq!(first.len(), 1);
        let mut cached = Vec::new();
        append_label(&mut renderer, &mut cached, &paint, 0, "Blender 캐릭터", rect, scale, 1.0);
        assert_eq!(first[0].id(), cached[0].id());
        let geo = first[0].geometry(scale);
        {
            let mut fb = renderer.bind(&mut target).unwrap();
            let clear = Color32F::new(0.0, 0.0, 0.0, 1.0);
            let initial = tracker.render_output(&mut renderer, &mut fb, 0, &first, clear).unwrap();
            assert!(initial.damage.is_some());
            let region = Rectangle::from_size(size.to_logical(1).to_buffer(1, Transform::Normal));
            let mapping = renderer.copy_framebuffer(&fb, region, Fourcc::Abgr8888).unwrap();
            let pixels = renderer.map_texture(&mapping).unwrap();
            let mut visible = 0;
            for y in 0..size.h {
                for x in 0..size.w {
                    let p = ((y * size.w + x) * 4) as usize;
                    if pixels[p..p+3].iter().any(|&c| c != 0) {
                        assert!(x >= geo.loc.x && x < geo.loc.x + geo.size.w);
                        assert!(y >= geo.loc.y && y < geo.loc.y + geo.size.h);
                        visible += 1;
                    }
                }
            }
            assert!(visible > 0);
        }
        let mut changed = Vec::new();
        append_label(&mut renderer, &mut changed, &paint, 0, "Krita", rect, scale, 1.0);
        assert_eq!(changed.len(), 1);
        assert_ne!(first[0].id(), changed[0].id());
        let mut fb = renderer.bind(&mut target).unwrap();
        let result = tracker.render_output(&mut renderer, &mut fb, 1, &changed,
            Color32F::new(0.0, 0.0, 0.0, 1.0)).unwrap();
        assert!(result.damage.is_some());
    }

    /// Composite the switcher HUD at the top-left of a `size` Pixman frame.
    fn draw_switcher_hud(renderer: &mut smithay::backend::renderer::pixman::PixmanRenderer,
        switcher: &crate::switcher::WindowSwitcher<u32>, paint: &crate::switcher::SwitcherPaint,
        size: Size<i32, Physical>) -> (usize, Vec<u8>) {
        use smithay::{backend::renderer::Bind, reexports::pixman::Image};
        let mut elements = Vec::new();
        append_switcher_hud(renderer, &mut elements, switcher, paint, Rectangle::from_size(size.to_logical(1)),
            Scale::from(1.0), 1);
        let mut target: Image<'static, 'static> = renderer.create_buffer(Fourcc::Abgr8888,
            size.to_logical(1).to_buffer(1, Transform::Normal)).unwrap();
        let mut tracker = OutputDamageTracker::new(size, 1.0, Transform::Normal);
        let mut fb = renderer.bind(&mut target).unwrap();
        let clear = Color32F::new(0.0, 0.0, 0.0, 1.0);
        assert!(tracker.render_output(renderer, &mut fb, 0, &elements, clear).unwrap().damage.is_some());
        let region = Rectangle::from_size(size.to_logical(1).to_buffer(1, Transform::Normal));
        let mapping = renderer.copy_framebuffer(&fb, region, Fourcc::Abgr8888).unwrap();
        let pixels = renderer.map_texture(&mapping).unwrap().to_vec();
        (elements.len(), pixels)
    }

    fn switcher_entry(window: u32, app_id: &str, minimized: bool) -> crate::switcher::SwitcherEntry<u32> {
        crate::switcher::SwitcherEntry { window, title: format!("Window {window}"), app_id: app_id.to_owned(),
            minimized, workspace: 1 }
    }

    #[test]
    fn pixman_switcher_draws_app_icon_in_place_of_the_letter_badge() {
        use smithay::backend::renderer::pixman::PixmanRenderer;
        use crate::app_icons::tests::{png, DataDir};
        use crate::switcher::{badge_rect, hud_size, SwitcherPaint, WindowSwitcher, BADGE};
        let data = DataDir::new();
        data.desktop("org.example.Editor", "example-editor");
        data.write("icons/hicolor/48x48/apps/example-editor.png", &png(48, [255, 0, 0, 255]));
        let switcher = WindowSwitcher {
            entries: vec![switcher_entry(0, "org.example.Editor", false), switcher_entry(1, "org.example.Missing", false),
                switcher_entry(2, "org.example.Editor", true)],
            selected: 1, active_modifier_held: true,
        };
        let (w, h) = hud_size(3);
        let size: Size<i32, Physical> = (w, h).into();
        let mut renderer = PixmanRenderer::new().unwrap();
        let empty = DataDir::new();
        let plain = SwitcherPaint::with_icons(std::rc::Rc::new(crate::app_icons::AppIcons::with_roots(vec![empty.0.clone()])));
        let iconned = SwitcherPaint::with_icons(std::rc::Rc::new(crate::app_icons::AppIcons::with_roots(vec![data.0.clone()])));
        let (plain_count, before) = draw_switcher_hud(&mut renderer, &switcher, &plain, size);
        let (icon_count, after) = draw_switcher_hud(&mut renderer, &switcher, &iconned, size);
        assert_eq!(plain_count, 1, "no icon: only the HUD with its letter badges");
        assert_eq!(icon_count, 3, "two icons in front of the HUD");
        assert!(plain.panel.borrow().is_some() && iconned.panel.borrow().is_some(), "the backdrop still finds the panel");

        let (before, after) = (before.as_slice(), after.as_slice());
        let at = |pixels: &[u8], x: i32, y: i32| -> [u8; 4] {
            let i = ((y * w + x) * 4) as usize;
            [pixels[i], pixels[i + 1], pixels[i + 2], pixels[i + 3]]
        };
        let slot = |index: usize| {
            let (x, y, _, _) = badge_rect(index);
            Rectangle::<i32, Logical>::new((x as i32, y as i32).into(), (BADGE, BADGE).into())
        };
        let (opaque, dimmed, missing) = (slot(0), slot(2), slot(1));
        for y in 0..h {
            for x in 0..w {
                let inside = |rect: Rectangle<i32, Logical>| rect.contains((x, y));
                if inside(opaque) {
                    assert_eq!(at(after, x, y), [255, 0, 0, 255], "the icon fills the badge slot at {x},{y}");
                    assert_ne!(at(before, x, y), [255, 0, 0, 255]);
                } else if inside(dimmed) {
                    let p = at(after, x, y);
                    assert!(p[0] > 200 && p[1] < 120 && p[2] < 120 && p[3] == 255, "minimized icon is dimmed: {p:?}");
                } else {
                    // Every other pixel, including the letter badge of the
                    // card without an icon, is exactly today's HUD.
                    assert_eq!(at(after, x, y), at(before, x, y), "pixel {x},{y}");
                }
            }
        }
        // The card without an icon keeps a visible letter badge.
        let (mx, my) = (missing.loc.x + BADGE / 2, missing.loc.y + 4);
        assert_ne!(at(before, mx, my), at(before, mx, missing.loc.y - 6));
    }

    #[test]
    fn overview_and_switcher_resolve_an_app_id_once_through_the_shared_cache() {
        use smithay::backend::renderer::pixman::PixmanRenderer;
        use crate::app_icons::{tests::{png, DataDir}, AppIcons};
        use crate::switcher::{SwitcherPaint, WindowSwitcher};
        let data = DataDir::new();
        data.desktop("org.example.Editor", "example-editor");
        data.write("icons/hicolor/48x48/apps/example-editor.png", &png(48, [255, 0, 0, 255]));
        let icons = std::rc::Rc::new(AppIcons::with_roots(vec![data.0.clone()]));
        let overview = OverviewPaint::with_icons(icons.clone());
        let hud = SwitcherPaint::with_icons(icons.clone());
        let mut renderer = PixmanRenderer::new().unwrap();
        let scale = Scale::from(1.0);
        let title = Rectangle::new((20, 12).into(), (180, 22).into());
        let switcher = WindowSwitcher {
            entries: vec![switcher_entry(0, "org.example.Editor", false), switcher_entry(1, "org.example.Editor", true)],
            selected: 0, active_modifier_held: true,
        };
        for _ in 0..2 {
            let mut row = Vec::new();
            append_card_title(&mut renderer, &mut row, &overview, 0, Some("org.example.Editor"), None, "Editor", title, scale, 1.0);
            assert_eq!(row.len(), 2, "overview title icon");
            let mut elements = Vec::new();
            append_switcher_hud(&mut renderer, &mut elements, &switcher, &hud, Rectangle::from_size((800, 600).into()),
                scale, 1);
            assert_eq!(elements.len(), 3, "two switcher icons and the panel");
        }
        assert_eq!(icons.lookups(), 1, "one resolution and decode serve both paints and both sizes");
    }

    #[test]
    fn pixman_card_title_draws_app_icon_beside_a_readable_title() {
        use smithay::{backend::renderer::{element::Element as _, pixman::PixmanRenderer, Bind},
            reexports::pixman::Image};
        use crate::app_icons::tests::{png, DataDir};
        let data = DataDir::new();
        data.desktop("org.example.Editor", "example-editor");
        data.write("icons/hicolor/48x48/apps/example-editor.png", &png(48, [255, 0, 0, 255]));
        let paint = OverviewPaint::with_icon_roots(vec![data.0.clone()]);
        let mut renderer = PixmanRenderer::new().unwrap();
        let scale = Scale::from(1.0);
        let rect = Rectangle::new((20, 12).into(), (180, 22).into());

        // No icon, no app ID or a narrow card: exactly today's title row.
        let mut plain = Vec::new();
        append_label(&mut renderer, &mut plain, &paint, 1, "Editor", rect, scale, 1.0);
        assert_eq!(plain.len(), 1);
        for app_id in [Some("org.example.Missing"), None] {
            let mut row = Vec::new();
            append_card_title(&mut renderer, &mut row, &paint, 1, app_id, None, "Editor", rect, scale, 1.0);
            assert_eq!(row.len(), 1, "{app_id:?}");
            assert_eq!(row[0].id(), plain[0].id());
            assert_eq!(row[0].geometry(scale), plain[0].geometry(scale));
        }
        let narrow = Rectangle::new(rect.loc, (80, 22).into());
        assert!(card_title_layout(narrow).is_none());
        let mut row = Vec::new();
        append_card_title(&mut renderer, &mut row, &paint, 2, Some("org.example.Editor"), None, "Editor", narrow, scale, 1.0);
        assert_eq!(row.len(), 1);
        assert_eq!(row[0].geometry(scale).size.w, 80);

        let mut row = Vec::new();
        append_card_title(&mut renderer, &mut row, &paint, 0, Some("org.example.Editor"), None, "Editor", rect, scale, 1.0);
        assert_eq!(row.len(), 2);
        let icon = row[0].geometry(scale);
        let text = row[1].geometry(scale);
        assert_eq!(icon, Rectangle::new((23, 14).into(), (18, 18).into()));
        assert!(icon.loc.x + icon.size.w <= text.loc.x, "icon must not cover the title");
        assert_eq!((text.loc.y, text.size.h), (12, 22));
        assert_eq!(text.loc.x + text.size.w, 200, "title keeps the row's right edge");
        assert!(text.size.w >= 64);
        // Cached: the same texture identity on the next frame.
        let mut again = Vec::new();
        append_card_title(&mut renderer, &mut again, &paint, 0, Some("org.example.Editor"), None, "Editor", rect, scale, 1.0);
        assert_eq!(again[0].id(), row[0].id());
        assert_eq!(again[1].id(), row[1].id());

        let size: Size<i32, Physical> = (220, 50).into();
        let mut target: Image<'static, 'static> = renderer.create_buffer(Fourcc::Abgr8888,
            size.to_logical(1).to_buffer(1, Transform::Normal)).unwrap();
        let mut tracker = OutputDamageTracker::new(size, 1.0, Transform::Normal);
        let mut fb = renderer.bind(&mut target).unwrap();
        let clear = Color32F::new(0.0, 0.0, 0.0, 1.0);
        assert!(tracker.render_output(&mut renderer, &mut fb, 0, &row, clear).unwrap().damage.is_some());
        let region = Rectangle::from_size(size.to_logical(1).to_buffer(1, Transform::Normal));
        let mapping = renderer.copy_framebuffer(&fb, region, Fourcc::Abgr8888).unwrap();
        let pixels = renderer.map_texture(&mapping).unwrap();
        let at = |x: i32, y: i32| &pixels[((y * size.w + x) * 4) as usize..((y * size.w + x) * 4 + 4) as usize];
        assert_eq!(at(icon.loc.x + 9, icon.loc.y + 9), &[255, 0, 0, 255]);
        let mut glyph_pixels = 0;
        for y in 0..size.h {
            for x in 0..size.w {
                let p = at(x, y);
                if p[0] > 0 && p[0] == p[1] && p[1] == p[2] {
                    assert!(x >= text.loc.x && x < text.loc.x + text.size.w, "title pixel at {x},{y}");
                    glyph_pixels += 1;
                }
            }
        }
        assert!(glyph_pixels > 20, "title remains visible beside the icon");
    }

    #[test]
    fn pixman_card_title_prefers_the_client_icon_over_the_desktop_entry() {
        use smithay::{backend::renderer::{element::Element as _, pixman::PixmanRenderer, Bind},
            reexports::pixman::Image};
        use crate::app_icons::{tests::{png, solid, DataDir, FakeWindow}, ClientIconSource};
        let data = DataDir::new();
        data.desktop("org.example.Editor", "example-editor");
        data.write("icons/hicolor/48x48/apps/example-editor.png", &png(48, [255, 0, 0, 255]));
        let paint = OverviewPaint::with_icon_roots(vec![data.0.clone()]);
        let window = FakeWindow::default();
        window.set(1, None, vec![(32, solid(32, [0, 0, 255, 255]))]);
        let client: &dyn ClientIconSource = &window;
        let mut renderer = PixmanRenderer::new().unwrap();
        let scale = Scale::from(1.0);
        let rect = Rectangle::new((20, 12).into(), (180, 22).into());
        let mut row = Vec::new();
        append_card_title(&mut renderer, &mut row, &paint, 0, Some("org.example.Editor"), Some(client), "Editor", rect,
            scale, 1.0);
        assert_eq!(row.len(), 2, "client icon beside the title");
        let icon = row[0].geometry(scale);
        assert_eq!(icon, Rectangle::new((23, 14).into(), (18, 18).into()));

        let size: Size<i32, Physical> = (220, 50).into();
        let mut target: Image<'static, 'static> = renderer.create_buffer(Fourcc::Abgr8888,
            size.to_logical(1).to_buffer(1, Transform::Normal)).unwrap();
        let mut tracker = OutputDamageTracker::new(size, 1.0, Transform::Normal);
        let mut fb = renderer.bind(&mut target).unwrap();
        let clear = Color32F::new(0.0, 0.0, 0.0, 1.0);
        assert!(tracker.render_output(&mut renderer, &mut fb, 0, &row, clear).unwrap().damage.is_some());
        let region = Rectangle::from_size(size.to_logical(1).to_buffer(1, Transform::Normal));
        let mapping = renderer.copy_framebuffer(&fb, region, Fourcc::Abgr8888).unwrap();
        let pixels = renderer.map_texture(&mapping).unwrap();
        let i = (((icon.loc.y + 9) * size.w + icon.loc.x + 9) * 4) as usize;
        assert_eq!(&pixels[i..i + 4], &[0, 0, 255, 255], "the client's buffer, not the red desktop icon");
    }

    #[test]
    fn fractional_native_origin_matches_the_native_root_position() {
        for factor in [1.0, 1.25, 1.5, 1.75, 2.0, 2.5] {
            let scale = Scale::from(factor);
            for x in -20..=20 {
                for offset in -12..=12 {
                    let location: Point<i32, Logical> = (x, -x).into();
                    let geometry: Point<i32, Logical> = (offset, -offset).into();
                    let origin = native_origin(location, geometry, scale).unwrap();
                    let local = local_window_origin(geometry, scale).unwrap();
                    let expected: Point<i32, Physical> = (location - geometry).to_physical_precise_round(scale);
                    assert_eq!(origin + local, expected);
                }
            }
        }
        assert!(native_origin((i32::MAX, 0).into(), (-1, 0).into(), Scale::from(1.0)).is_none());
        assert!(local_window_origin((i32::MIN, 0).into(), Scale::from(1.0)).is_none());
    }

    #[test]
    fn window_pose_clip_follows_geometry_and_reverses_at_an_interrupted_entry() {
        let native = WindowPose {
            transform: WindowTransform { factor: 1.0, origin: (-100, 50).into() },
            clip: Rectangle::new((0, 0).into(), (1280, 800).into()),
        };
        let card = WindowPose {
            transform: WindowTransform { factor: 0.4, origin: (800, 300).into() },
            clip: Rectangle::new((780, 280).into(), (400, 220).into()),
        };
        assert_eq!(native.mix(card, 0.0), native);
        assert_eq!(native.mix(card, 1.0), card);
        let halfway = native.mix(card, 0.5);
        assert_eq!(halfway.clip, Rectangle::new((390, 140).into(), (840, 510).into()));
        assert_eq!(halfway.mix(native, 0.0), halfway);
        assert_eq!(halfway.mix(native, 1.0), native);
        assert_eq!(card.mix(native, f64::NAN), native);
        let mut last = native.clip;
        for step in 1..=100 {
            let clip = native.mix(card, f64::from(step) / 100.0).clip;
            assert!(clip.loc.x >= last.loc.x && clip.loc.y >= last.loc.y);
            assert!(clip.size.w > 0 && clip.size.h > 0);
            assert!(clip.loc.x + clip.size.w <= last.loc.x + last.size.w);
            assert!(clip.loc.y + clip.size.h <= last.loc.y + last.size.h);
            last = clip;
        }
        assert_eq!(last, card.clip);
    }

    #[test]
    fn native_window_transform_interpolates_and_reverses_without_overshoot() {
        let native = WindowTransform { factor: 1.0, origin: (-200, 100).into() };
        let card = WindowTransform { factor: 0.25, origin: (800, 400).into() };
        assert_eq!(native.mix(card, 0.0), native);
        assert_eq!(native.mix(card, 1.0), card);
        assert_eq!(native.mix(card, 0.5), WindowTransform { factor: 0.625, origin: (300, 250).into() });
        assert_eq!(card.mix(native, 0.5), native.mix(card, 0.5));
        assert_eq!(card.mix(native, -1.0), card);
        assert_eq!(card.mix(native, f64::NAN), native);
        for step in 0..=100 {
            let transform = native.mix(card, f64::from(step) / 100.0);
            assert!((0.25..=1.0).contains(&transform.factor));
            assert!((-200..=800).contains(&transform.origin.x));
            assert!((100..=400).contains(&transform.origin.y));
        }
    }

    #[test]
    fn pixman_rounded_skin_keeps_center_opaque_and_reuses_selection_variants() {
        use smithay::{backend::renderer::{element::Element as _, pixman::PixmanRenderer, Bind},
            reexports::pixman::Image};
        let mut renderer = PixmanRenderer::new().unwrap();
        let paint = OverviewPaint::default();
        let size: Size<i32, Physical> = (160, 100).into();
        let rect = Rectangle::new((20, 20).into(), (100, 60).into());
        let scale = Scale::from(1.0);
        let normal = crate::overview_skin::Style::flat(Color32F::BLACK, 12);
        let selected = crate::overview_skin::Style::new(Color32F::BLACK,
            Color32F::new(1.0, 0.5, 0.2, 1.0), 12, 2, false);
        let mut first = Vec::new();
        assert!(append_skin(&mut renderer, &mut first, &paint, 0, rect, normal, scale, 1.0));
        let mut second = Vec::new();
        assert!(append_skin(&mut renderer, &mut second, &paint, 0, rect, selected, scale, 1.0));
        assert_ne!(first[0].id(), second[0].id());
        let moved = Rectangle::new((25, 20).into(), rect.size);
        let mut third = Vec::new();
        assert!(append_skin(&mut renderer, &mut third, &paint, 0, moved, normal, scale, 0.5));
        assert_eq!(first[0].id(), third[0].id());
        assert_eq!(third[0].alpha(), 0.5);
        assert_eq!(Some(third[0].geometry(scale)), preview_physical_rect(moved, scale));

        let mut target: Image<'static, 'static> = renderer.create_buffer(Fourcc::Abgr8888,
            size.to_logical(1).to_buffer(1, Transform::Normal)).unwrap();
        let mut tracker = OutputDamageTracker::new(size, 1.0, Transform::Normal);
        let mut fb = renderer.bind(&mut target).unwrap();
        let white = Color32F::new(1.0, 1.0, 1.0, 1.0);
        assert!(tracker.render_output(&mut renderer, &mut fb, 0, &first, white).unwrap().damage.is_some());
        let region = Rectangle::from_size(size.to_logical(1).to_buffer(1, Transform::Normal));
        let mapping = renderer.copy_framebuffer(&fb, region, Fourcc::Abgr8888).unwrap();
        let pixels = renderer.map_texture(&mapping).unwrap();
        let at = |x: i32, y: i32| &pixels[((y * size.w + x) * 4) as usize..((y * size.w + x) * 4 + 4) as usize];
        assert_eq!(at(20, 20), &[255, 255, 255, 255]);
        assert_eq!(at(70, 50), &[0, 0, 0, 255]);
        assert!(pixels.chunks_exact(4).any(|p| p[0] > 0 && p[0] < 255));
        assert!(tracker.render_output(&mut renderer, &mut fb, 1, &second, white).unwrap().damage.is_some());
        assert!(tracker.render_output(&mut renderer, &mut fb, 1, &third, white).unwrap().damage.is_some());
    }

    #[test]
    fn pixman_dim_alpha_changes_damage_without_changing_identity() {
        use smithay::{backend::renderer::{element::Element as _, pixman::PixmanRenderer, Bind},
            reexports::pixman::Image};
        let mut renderer = PixmanRenderer::new().unwrap();
        let paint = OverviewPaint::default();
        let size: Size<i32, Physical> = (64, 32).into();
        let area = Rectangle::new((0, 0).into(), (64, 32).into());
        let scale = Scale::from(1.0);
        let mut target: Image<'static, 'static> = renderer.create_buffer(Fourcc::Abgr8888,
            size.to_logical(1).to_buffer(1, Transform::Normal)).unwrap();
        let mut tracker = OutputDamageTracker::new(size, 1.0, Transform::Normal);
        let white = Color32F::new(1.0, 1.0, 1.0, 1.0);
        let black = Color32F::BLACK;
        let mut first: Vec<SceneElement<PixmanRenderer>> = Vec::new();
        gallery_solid(&mut first, &paint.ids[42], area, scale, 0.25, black);
        let mut second: Vec<SceneElement<PixmanRenderer>> = Vec::new();
        gallery_solid(&mut second, &paint.ids[42], area, scale, 0.75, black);
        let mut absent: Vec<SceneElement<PixmanRenderer>> = Vec::new();
        gallery_solid(&mut absent, &paint.ids[42], area, scale, 0.0, black);
        assert!(absent.is_empty());
        assert_eq!(first.len(), 1);
        assert_eq!(second.len(), 1);
        assert_eq!(first[0].id(), second[0].id());
        assert_eq!(first[0].geometry(scale), second[0].geometry(scale));
        assert_eq!(first[0].alpha(), 0.25);
        assert_eq!(second[0].alpha(), 0.75);
        for (age, elements, expected) in [(0, &first, 191i32), (1, &second, 64), (1, &absent, 255)] {
            let mut fb = renderer.bind(&mut target).unwrap();
            let result = tracker.render_output(&mut renderer, &mut fb, age, elements, white).unwrap();
            assert!(result.damage.is_some(), "alpha-only changes and removal must damage the output");
            let region = Rectangle::from_size(size.to_logical(1).to_buffer(1, Transform::Normal));
            let mapping = renderer.copy_framebuffer(&fb, region, Fourcc::Abgr8888).unwrap();
            let pixels = renderer.map_texture(&mapping).unwrap();
            assert!(pixels.chunks_exact(4).all(|p| {
                p[3] == 255 && p[..3].iter().all(|&component| (i32::from(component) - expected).abs() <= 2)
            }), "dim opacity must be applied once, not squared or omitted");
        }
    }

    #[test]
    fn viewport_clip_shares_physical_edges_at_fractional_scales() {
        use crate::wm::geometry::{viewport_plan, SizeLimits, ViewportClip};
        let usable = Rectangle::new((-41, 19).into(), (1001, 703).into());
        for density in 1..=3 {
            let limits = vec![SizeLimits::default(); usize::from(density)];
            let plan = viewport_plan(usable, &limits, 0, density).unwrap();
            for factor in [1.0, 1.25, 1.5, 1.75, 2.0] {
                let scale = Scale::from(factor);
                let target = preview_physical_rect(usable, scale).unwrap();
                let mut cursor = target.loc.x;
                for side in &plan {
                    let ViewportClip::Cell(rect) = ViewportClip::for_side(usable, Some(*side)) else {
                        panic!("expected visible tile");
                    };
                    let cell = preview_physical_rect(rect, scale).unwrap();
                    assert_eq!(cell.loc.x, cursor);
                    assert_eq!(cell.loc.y, target.loc.y);
                    assert_eq!(cell.size.h, target.size.h);
                    cursor += cell.size.w;
                }
                assert_eq!(cursor, target.loc.x + target.size.w);
            }
        }
    }

    #[test]
    fn strip_settle_clip_and_hit_coordinates_match_at_transient_positions() {
        use crate::wm::geometry::{strip_settle_offsets, viewport_strip_plan, snap_rect, SizeLimits, ViewportClip, DEFAULT_VIEWPORT_WEIGHT};
        use crate::wm::animation::ViewportSlide;
        let area = Rectangle::new((-40, 20).into(), (1000, 600).into());
        let limits = [SizeLimits::default(); 3];
        let sides = viewport_strip_plan(area, &limits, &[DEFAULT_VIEWPORT_WEIGHT; 3], 1, 2, 0).unwrap();
        let origins = [-200, 600, 810];
        let offsets = strip_settle_offsets(area, &sides, &origins).unwrap();
        for (index, &side) in sides.iter().enumerate() {
            let base = snap_rect(area, side, limits[index]).unwrap();
            let mut slide = ViewportSlide::new(offsets[index], 180);
            assert_eq!(base.loc.x + slide.as_ref().map_or(0, ViewportSlide::offset), origins[index]);
            for _ in 0..=12 {
                let offset = slide.as_ref().map_or(0, ViewportSlide::offset);
                let visual_x = base.loc.x + offset;
                let clip = ViewportClip::for_side_at_offset(area, Some(side), offset);
                for x in [-41, -40, 0, 200, 500, 959, 960] {
                    let expected = x >= area.loc.x && x < area.loc.x + area.size.w
                        && x >= visual_x && x < visual_x + base.size.w;
                    assert_eq!(clip.allows_point((f64::from(x), 100.0).into()), expected);
                }
                if let ViewportClip::Cell(rect) = clip {
                    for factor in [1.0, 1.25, 1.5, 2.0] {
                        let scale = Scale::from(factor);
                        let crop = preview_physical_rect(rect, scale).unwrap();
                        let physical_area = preview_physical_rect(area, scale).unwrap();
                        assert!(crop.loc.x >= physical_area.loc.x);
                        assert!(crop.loc.x + crop.size.w <= physical_area.loc.x + physical_area.size.w);
                    }
                }
                if let Some(active) = &mut slide { active.advance(Duration::from_millis(15)); }
            }
            assert_eq!(slide.as_ref().map_or(0, ViewportSlide::offset), 0);
        }
    }

    #[test]
    fn scene_opacity_has_exact_endpoints_and_premultiplied_dim() {
        assert_eq!(entry_opacity(true, 0.0), 0.0);
        assert_eq!(entry_opacity(true, 1.0), 1.0);
        assert_eq!(entry_opacity(false, 0.0), 1.0);
        assert_eq!(entry_opacity(true, f64::NAN), 1.0);
        assert_eq!(exit_opacity(0.4, 0.0), 0.4);
        assert_eq!(exit_opacity(0.4, 0.5), 0.2);
        assert_eq!(exit_opacity(0.4, 1.0), 0.0);
        assert_eq!(exit_opacity(0.4, f64::NAN), 0.0);
        for n in 0..=100 {
            let opacity = entry_opacity(true, f64::from(n) / 100.0);
            let dim = BACKDROP * (opacity * DIM_STRENGTH);
            assert!(dim.a() <= DIM_STRENGTH && dim.a() >= 0.0);
            assert!(dim.r() <= dim.a() && dim.g() <= dim.a() && dim.b() <= dim.a());
            assert!(((1.0 - opacity) + opacity - 1.0).abs() <= f32::EPSILON);
        }
    }

    #[test]
    fn strip_live_ghost_keeps_unclipped_origin_across_fractional_scales() {
        use crate::wm::geometry::{strip_drag_preview, viewport_strip_plan, SizeLimits, DEFAULT_VIEWPORT_WEIGHT};
        let area = Rectangle::new((-40, 20).into(), (1001, 601).into());
        let limits = [SizeLimits::default(); 3];
        let sides = viewport_strip_plan(area, &limits, &[DEFAULT_VIEWPORT_WEIGHT; 3], 0, 2, 0).unwrap();
        let preview = strip_drag_preview(area, &sides, 0, 0, 0, 100.0).unwrap();
        assert_eq!(preview.ghost_origin.x, -190);
        assert_eq!(preview.ghost.loc.x, -40);
        assert_eq!(preview.ghost.size.w, 350);
        for factor in [1.0, 1.25, 1.5, 1.75, 2.0] {
            let scale = Scale::from(factor);
            let unclipped = Rectangle::new(preview.ghost_origin, (500, 601).into());
            let surface = preview_physical_rect(unclipped, scale).unwrap();
            let crop = preview_physical_rect(preview.ghost, scale).unwrap();
            assert!(surface.loc.x < crop.loc.x);
            assert_eq!(surface.loc.x + surface.size.w, crop.loc.x + crop.size.w);
            assert_eq!(surface.size.h, crop.size.h);
        }
    }

    #[test]
    fn exit_progress_is_time_based_and_saturates() {
        assert_eq!(exit_progress(Duration::ZERO), 0.0);
        assert_eq!(exit_progress(Duration::from_millis(90)), 0.875);
        assert_eq!(exit_progress(EXIT_DURATION), 1.0);
        assert_eq!(exit_progress(Duration::from_secs(10)), 1.0);
    }

    #[test]
    fn thumbnail_reveal_scales_large_and_small_windows_without_moving_center() {
        let target = Rectangle::new((-17, 31).into(), (301, 177).into());
        for (w, h) in [(100, 60), (1200, 800)] {
            let source = Rectangle::new((0, 0).into(), (w, h).into());
            let (first, first_offset) = fit_thumbnail(source, target, 0.0).unwrap();
            let (middle, _) = fit_thumbnail(source, target, 0.5).unwrap();
            let (last, last_offset) = fit_thumbnail(source, target, 1.0).unwrap();
            assert!(first < middle && middle < last && last <= 1.0);
            for (factor, offset) in [(first, first_offset), (last, last_offset)] {
                let width = (f64::from(w) * factor).round() as i32;
                let height = (f64::from(h) * factor).round() as i32;
                assert!(offset.x >= target.loc.x && offset.y >= target.loc.y);
                assert!(offset.x + width <= target.loc.x + target.size.w);
                assert!(offset.y + height <= target.loc.y + target.size.h);
                assert!((2 * offset.x + width - (2 * target.loc.x + target.size.w)).abs() <= 1);
                assert!((2 * offset.y + height - (2 * target.loc.y + target.size.h)).abs() <= 1);
            }
            assert_eq!(fit_thumbnail(source, target, f64::NAN), fit_thumbnail(source, target, 1.0));
        }
    }

    #[test]
    fn drag_preview_follows_contact_and_remains_in_output() {
        let area = Rectangle::new((-50, 20).into(), (800, 600).into());
        let card = Rectangle::new((0, 0).into(), (360, 240).into());
        let a = drag_rect(area, card, (200, 150)).unwrap();
        let b = drag_rect(area, card, (220, 160)).unwrap();
        assert_eq!(b.loc - a.loc, (20, 10).into());
        for position in [(i32::MIN, i32::MIN), (i32::MAX, i32::MAX), (-50, 20), (749, 619)] {
            let rect = drag_rect(area, card, position).unwrap();
            assert!(rect.loc.x >= area.loc.x && rect.loc.y >= area.loc.y);
            assert!(rect.loc.x + rect.size.w <= area.loc.x + area.size.w);
            assert!(rect.loc.y + rect.size.h <= area.loc.y + area.size.h);
            assert!(rect.size.w <= 220 && rect.size.h <= 148);
        }
        let small = Rectangle::new((0, 0).into(), (24, 24).into());
        assert_eq!(drag_rect(small, card, (0, 0)).unwrap().size.w, 8);
        let invalid = Rectangle::new((i32::MAX - 5, 0).into(), (30, 30).into());
        assert!(drag_rect(invalid, card, (0, 0)).is_none());
    }

    #[test]
    fn overview_thumbnail_fits_and_centers_without_upscaling() {
        let source = Rectangle::new((-100, 75).into(), (1200, 600).into());
        let target = Rectangle::new((50, 80).into(), (300, 200).into());
        let (factor, offset) = fit_thumbnail(source, target, 1.0).unwrap();
        assert_eq!(factor, 0.25);
        assert_eq!(source.loc + offset, (50, 105).into());
        let small = Rectangle::new((0, 0).into(), (40, 50).into());
        let (factor, offset) = fit_thumbnail(small, target, 1.0).unwrap();
        assert_eq!(factor, 1.0);
        assert_eq!(offset, (180, 155).into());
    }

    #[test]
    fn overview_rejects_degenerate_and_unrepresentable_thumbnail_geometry() {
        let target = Rectangle::new((0, 0).into(), (100, 100).into());
        for size in [(0, 100), (100, 0), (1, i32::MAX)] {
            assert!(fit_thumbnail(Rectangle::new((0, 0).into(), size.into()), target, 1.0).is_none());
        }
        // Smithay Size::new asserts nonnegative dimensions in debug builds.
        // Exercise our defensive check via its public field, not a constructor
        // that would panic before fit_thumbnail is even called.
        let mut malformed = Rectangle::new((0, 0).into(), (1, 100).into());
        malformed.size.w = -1;
        assert!(fit_thumbnail(malformed, target, 1.0).is_none());
        assert!(fit_thumbnail(target, malformed, 1.0).is_none());
        let source = Rectangle::new((i32::MIN, 0).into(), (100, 100).into());
        assert!(fit_thumbnail(source, target, 1.0).is_none());
    }

    #[test]
    fn strip_drag_marker_and_ghost_use_separate_damage_ids_at_fractional_scales() {
        use crate::wm::geometry::{strip_drag_preview, strip_drop_target, viewport_strip_plan, SizeLimits, DEFAULT_VIEWPORT_WEIGHT};
        let area = Rectangle::new((-40, 20).into(), (1001, 601).into());
        let limits = [SizeLimits::default(); 4];
        let sides = viewport_strip_plan(area, &limits, &[DEFAULT_VIEWPORT_WEIGHT; 4], 0, 2, 0).unwrap();
        let target = strip_drop_target(&sides, area.size.w, 0, 1200.0).unwrap();
        let preview = strip_drag_preview(area, &sides, 0, target, -300, 900.0).unwrap();
        let marker = preview.marker.unwrap();
        let ghost_paint = PreviewPaint::default();
        let marker_paint = PreviewPaint::default();
        assert!(ghost_paint.ids.iter().all(|id| !marker_paint.ids.contains(id)));
        for factor in [1.0, 1.25, 1.5, 1.75, 2.0] {
            let scale = Scale::from(factor);
            let physical_area = preview_physical_rect(area, scale).unwrap();
            for rect in [marker, preview.ghost] {
                let physical = preview_physical_rect(rect, scale).unwrap();
                assert!(physical.loc.x >= physical_area.loc.x && physical.loc.y >= physical_area.loc.y);
                assert!(physical.loc.x + physical.size.w <= physical_area.loc.x + physical_area.size.w);
                assert!(physical.loc.y + physical.size.h <= physical_area.loc.y + physical_area.size.h);
                let pieces = preview_pieces(rect);
                let sum: i32 = pieces.iter().map(|(r, _)| {
                    let p = preview_physical_rect(*r, scale).unwrap();
                    p.size.w * p.size.h
                }).sum();
                assert_eq!(sum, physical.size.w * physical.size.h);
            }
        }
    }

    #[test]
    fn preview_pieces_partition_target_without_overlap() {
        let rect = Rectangle::new((19, 41).into(), (501, 351).into());
        let pieces = preview_pieces(rect);
        assert_eq!(pieces.len(), 9);
        assert_eq!(pieces.iter().map(|(r, _)| r.size.w * r.size.h).sum::<i32>(), 501 * 351);
        assert_eq!(pieces.last().unwrap().1, PreviewTone::Fill);
        for (i, (a, _)) in pieces.iter().enumerate() {
            assert!(a.loc.x >= rect.loc.x && a.loc.y >= rect.loc.y);
            assert!(a.loc.x + a.size.w <= rect.loc.x + rect.size.w);
            assert!(a.loc.y + a.size.h <= rect.loc.y + rect.size.h);
            for (b, _) in &pieces[i + 1..] {
                assert!(a.loc.x + a.size.w <= b.loc.x || b.loc.x + b.size.w <= a.loc.x
                    || a.loc.y + a.size.h <= b.loc.y || b.loc.y + b.size.h <= a.loc.y);
            }
        }
    }

    #[test]
    fn preview_at_fractional_scale_partitions_physical_target() {
        let paint = PreviewPaint::default();
        let rect = Rectangle::new((19, 41).into(), (501, 351).into());
        let scale = Scale::from(1.25);
        let target = preview_physical_rect(rect, scale).unwrap();
        // Round each rectangle's two edges consistently; adjacent parts share
        // an edge at any fractional scale.
        let pieces: Vec<_> = preview_pieces(rect).into_iter()
            .map(|(piece, _)| preview_physical_rect(piece, scale).unwrap()).collect();
        assert_eq!(pieces.iter().map(|r| r.size.w * r.size.h).sum::<i32>(), target.size.w * target.size.h);
        for (i, a) in pieces.iter().enumerate() {
            assert!(a.loc.x >= target.loc.x && a.loc.y >= target.loc.y);
            assert!(a.loc.x + a.size.w <= target.loc.x + target.size.w);
            assert!(a.loc.y + a.size.h <= target.loc.y + target.size.h);
            for b in &pieces[i + 1..] {
                assert!(a.loc.x + a.size.w <= b.loc.x || b.loc.x + b.size.w <= a.loc.x
                    || a.loc.y + a.size.h <= b.loc.y || b.loc.y + b.size.h <= a.loc.y);
            }
        }
        assert_eq!(paint.ids.len(), 9);
    }

    #[test]
    fn physical_preview_rejects_overflow_invalid_scales_and_collapsed_edges() {
        let rect = Rectangle::new((10, -20).into(), (100, 80).into());
        for factor in [f64::NAN, f64::INFINITY, 0.0, -1.0, f64::MAX] {
            assert!(preview_physical_rect(rect, Scale::from(factor)).is_none());
            assert!(checked_physical_point(rect.loc, Scale::from(factor)).is_none());
        }
        let overflow = Rectangle::new((i32::MAX - 5, 0).into(), (10, 10).into());
        assert!(preview_physical_rect(overflow, Scale::from(1.0)).is_none());
        assert!(preview_pieces(overflow).is_empty());
        let too_wide = Rectangle::new((-1_000_000_000, 0).into(), (2_000_000_000, 10).into());
        assert!(preview_physical_rect(too_wide, Scale::from(2.0)).is_none());
        assert!(native_root((i32::MIN, 0).into(), (1, 0).into(), Scale::from(1.0)).is_none());
        assert!(local_window_origin((i32::MAX, 0).into(), Scale::from(2.0)).is_none());
        let tiny = Rectangle::new((0, 0).into(), (1, 1).into());
        assert!(preview_physical_rect(tiny, Scale::from(0.1)).is_none());
        let edge = Rectangle::new((i32::MAX - 1, i32::MIN).into(), (1, 1).into());
        assert_eq!(preview_physical_rect(edge, Scale::from(1.0)),
            Some(Rectangle::new((i32::MAX - 1, i32::MIN).into(), (1, 1).into())));
    }

    #[test]
    fn preview_small_targets_have_no_empty_or_negative_rectangles() {
        for w in 1..12 {
            for h in 1..12 {
                let pieces = preview_pieces(Rectangle::new((0, 0).into(), (w, h).into()));
                assert!(pieces.len() <= 9);
                assert!(pieces.iter().all(|(r, _)| r.size.w > 0 && r.size.h > 0));
                assert_eq!(pieces.iter().map(|(r, _)| r.size.w * r.size.h).sum::<i32>(), w * h);
            }
        }
    }

    /// One 800x600 pixman capture with the given zoom, lock and open state.
    fn capture_with_zoom(server: &crate::test_support::TestServer, backend: &mut crate::backend::headless::HeadlessBackend,
        window: &Window, zoom: Option<(f64, Point<f64, Logical>)>, lock: bool, radius: i32) -> CapturedFrame {
        let cursor = CursorPaint::default();
        let thumbnails = ThumbnailPaint::default();
        let paint = crate::focus_ring::FocusRingPaint::default();
        let appearance = rounded_appearance(radius);
        let scene = Scene {
            usable: Rectangle::from_size((800, 600).into()), viewport_offset: 0, secondary_strips: Vec::new(),
            strip_settle_offsets: vec![], strip_preview: None, window_fades: Default::default(), close_frames: vec![],
            output: &server.state.output, space: &server.state.space, windows: vec![window], fullscreen: vec![],
            lock: lock.then_some(None), cursor: None, named_cursor: None, cursor_paint: &cursor, cursor_size: 24,
            cursor_theme: None, dnd_icon: None, previews: [None, None], assist_cards: vec![],
            thumbnail_paint: &thumbnails, overview: None, overview_exit: None, wallpaper: None,
            focus_ring: Some((&paint, &appearance, Some(window.clone()))),
            ssd_titlebars: None, ssd_hover: None, switcher: None, osd: None, drop_preview: None, zoom,
        };
        backend.capture_rgba(&scene).unwrap()
    }

    #[test]
    fn zoomed_frame_magnifies_around_the_pointer_and_stays_inside_the_output() {
        let mut server = crate::test_support::TestServer::new();
        let mut client = server.connect();
        let window = solid_window(&mut server, &mut client, false, (100, 80), 0xff_ff_00_00, (100, 100));
        let (mut backend, _) = crate::backend::headless::init((800, 600), 60_000).unwrap();
        let red = [255, 0, 0, 255];
        let plain = capture_with_zoom(&server, &mut backend, &window.window, None, false, 0);
        let background = pixel_at(&plain, 20, 20);
        assert_eq!(pixel_at(&plain, 150, 140), red);
        assert_eq!(pixel_at(&plain, 60, 70), background);

        // Pointer inside the window: the hotspot stays put and the window doubles around it.
        let zoomed = capture_with_zoom(&server, &mut backend, &window.window, Some((2.0, (150.0, 140.0).into())), false, 0);
        assert_eq!(pixel_at(&zoomed, 150, 140), red, "pivot keeps its content");
        for (x, y) in [(60, 70), (240, 210), (52, 62), (248, 218)] {
            assert_eq!(pixel_at(&zoomed, x, y), red, "magnified interior ({x},{y})");
        }
        for (x, y) in [(40, 70), (60, 50), (256, 150), (150, 225)] {
            assert_eq!(pixel_at(&zoomed, x, y), background, "outside the magnified window ({x},{y})");
        }

        // Pointer in the top-left corner: the viewport clamps to the origin, no bars.
        let corner = capture_with_zoom(&server, &mut backend, &window.window, Some((2.0, (0.0, 0.0).into())), false, 0);
        assert_eq!(pixel_at(&corner, 300, 250), red);
        assert_eq!(pixel_at(&corner, 150, 150), background, "unzoomed position no longer shows the window");
        assert!(corner.rgba.chunks_exact(4).all(|px| px[3] == 255), "every pixel stays opaque");

        // Far outside the output still clamps to an edge pivot.
        let clamped = capture_with_zoom(&server, &mut backend, &window.window, Some((4.0, (9000.0, -40.0).into())), false, 0);
        assert!(clamped.rgba.chunks_exact(4).all(|px| px[3] == 255));
    }

    #[test]
    fn lock_bypasses_zoom_and_unit_factor_is_not_zoomed() {
        let server = crate::test_support::TestServer::new();
        let cursor = CursorPaint::default();
        let thumbnails = ThumbnailPaint::default();
        let mut scene = Scene {
            usable: Rectangle::from_size((800, 600).into()), viewport_offset: 0, secondary_strips: Vec::new(),
            strip_settle_offsets: vec![], strip_preview: None, window_fades: Default::default(), close_frames: vec![],
            output: &server.state.output, space: &server.state.space, windows: vec![], fullscreen: vec![],
            lock: None, cursor: None, named_cursor: None, cursor_paint: &cursor, cursor_size: 24,
            cursor_theme: None, dnd_icon: None, previews: [None, None], assist_cards: vec![],
            thumbnail_paint: &thumbnails, overview: None, overview_exit: None, wallpaper: None,
            focus_ring: None, ssd_titlebars: None, ssd_hover: None, switcher: None, osd: None,
            drop_preview: None, zoom: Some((2.0, (400.0, 300.0).into())),
        };
        let origin: Point<i32, Logical> = (0, 0).into();
        let (factor, pivot) = zoom_pivot(&scene, origin, Scale::from(1.0)).expect("zoomed");
        assert_eq!((factor, pivot), (2.0, (400, 300).into()));
        scene.lock = Some(None);
        assert!(zoom_pivot(&scene, origin, Scale::from(1.0)).is_none(), "lock screen is never magnified");
        scene.lock = None;
        scene.zoom = Some((1.0, (400.0, 300.0).into()));
        assert!(zoom_pivot(&scene, origin, Scale::from(1.0)).is_none());
        scene.zoom = Some((f64::NAN, (400.0, 300.0).into()));
        assert!(zoom_pivot(&scene, origin, Scale::from(1.0)).is_none());
        // Fractional output scale keeps the pivot in output-local physical pixels.
        scene.zoom = Some((2.0, (100.0, 50.0).into()));
        let (_, pivot) = zoom_pivot(&scene, (20, 10).into(), Scale::from(1.5)).unwrap();
        assert_eq!(pivot, (120, 60).into());
    }

    #[test]
    fn opening_ring_shadow_titlebar_and_client_share_one_scaled_pose() {
        let mut server = crate::test_support::TestServer::new();
        let mut client = server.connect();
        let ssd = server.ssd_window(&mut client, 200, 140);
        server.state.space.map_element(ssd.window.clone(), (300, 200), false);
        let (mut backend, _) = crate::backend::headless::init((800, 600), 60_000).unwrap();
        let cursor = CursorPaint::default();
        let thumbnails = ThumbnailPaint::default();
        let titlebars = crate::ssd::Titlebars::default();
        let paint = crate::focus_ring::FocusRingPaint::default();
        let appearance = crate::focus_ring::AppearanceConfig::default();
        let mut scene = Scene {
            usable: Rectangle::from_size((800, 600).into()), viewport_offset: 0, secondary_strips: Vec::new(),
            strip_settle_offsets: vec![], strip_preview: None, window_fades: Default::default(), close_frames: vec![],
            output: &server.state.output, space: &server.state.space, windows: vec![&ssd.window], fullscreen: vec![],
            lock: None, cursor: None, named_cursor: None, cursor_paint: &cursor, cursor_size: 24, cursor_theme: None,
            dnd_icon: None, previews: [None, None], assist_cards: vec![], thumbnail_paint: &thumbnails,
            overview: None, overview_exit: None, wallpaper: None,
            focus_ring: Some((&paint, &appearance, Some(ssd.window.clone()))),
            ssd_titlebars: Some(&titlebars), ssd_hover: None, switcher: None, osd: None, drop_preview: None, zoom: None,
        };
        let scale = Scale::from(1.0);
        let center = |r: Rectangle<i32, Physical>| (r.loc.x * 2 + r.size.w, r.loc.y * 2 + r.size.h);
        let mut previous_width = 0;
        for alpha in [0.3, 0.6, 0.9, 1.0] {
            scene.window_fades.entering = if alpha < 1.0 { vec![(ssd.window.clone(), alpha)] } else { vec![] };
            let elements = global_scene_elements(backend.renderer(), &scene, (0, 0).into());
            let bar = elements.iter().find(|e| matches!(e, SceneElement::Titlebar(_))).unwrap().geometry(scale);
            let client = elements.iter().find(|e| matches!(e, SceneElement::SsdClient(_) | SceneElement::Rounded(_)))
                .unwrap().geometry(scale);
            let frame = bar.merge(client);
            let labels: Vec<_> = elements.iter().filter(|e| matches!(e, SceneElement::Label(_))).collect();
            assert!(labels.len() >= 2, "ring and shadow are present at alpha {alpha}");
            for label in labels {
                let (cx, cy) = center(label.geometry(scale));
                let (fx, fy) = center(frame);
                assert!((cx - fx).abs() <= 3 && (cy - fy).abs() <= 3,
                    "decoration centre {cx},{cy} vs frame {fx},{fy} at alpha {alpha}");
                assert!(label.geometry(scale).size.w > frame.size.w, "effect buffers wrap the scaled frame");
                assert!(label.geometry(scale).size.w - frame.size.w < 160, "no full-size decoration around a shrunk window");
            }
            assert!(frame.size.w >= previous_width, "the pose only grows while opening");
            previous_width = frame.size.w;
        }
        assert_eq!(previous_width, 200, "settled window is exactly full size");
    }

    #[test]
    fn zoomed_hud_placement_inverts_the_magnification() {
        let area: Rectangle<i32, Logical> = Rectangle::new((0, 0).into(), (800, 600).into());
        assert_eq!(unzoomed_rect(area, 2.0, (0.0, 0.0).into()), Rectangle::new((0, 0).into(), (400, 300).into()));
        assert_eq!(unzoomed_rect(area, 2.0, (800.0, 600.0).into()), Rectangle::new((400, 300).into(), (400, 300).into()));
        for pivot in [(0.0, 0.0), (123.0, 456.0), (800.0, 600.0)] {
            for factor in [1.25, 2.0, 4.0] {
                let q = unzoomed_rect(area, factor, pivot.into());
                // Forward map of the preimage returns the screen rectangle (within rounding).
                let forward = |v: i32, p: f64| p + (f64::from(v) - p) * factor;
                assert!((forward(q.loc.x, pivot.0)).abs() <= factor + 1.0);
                assert!((forward(q.loc.x + q.size.w, pivot.0) - 800.0).abs() <= factor + 1.0);
                assert!((forward(q.loc.y + q.size.h, pivot.1) - 600.0).abs() <= factor + 1.0);
            }
        }
    }

    #[test]
    fn zoomed_rounded_corners_scale_with_the_window() { zoomed_rounded(false); }

    #[test]
    #[ignore = "requires surfaceless EGL; run with LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless"]
    fn gles_zoomed_rounded_corners_scale_with_the_window() { zoomed_rounded(true); }

    fn zoomed_rounded(gles: bool) {
        let mut server = crate::test_support::TestServer::new();
        let mut client = server.connect();
        let window = solid_window(&mut server, &mut client, false, (100, 80), 0xff_ff_00_00, (100, 100));
        let (mut backend, _) = crate::backend::headless::init_with_renderer((800, 600), 60_000, gles, None).unwrap();
        let red = [255, 0, 0, 255];
        // Zoomed 2x about (150,140) the window covers x 50..250, y 60..220.
        let frame = capture_with_zoom(&server, &mut backend, &window.window,
            Some((2.0, (150.0, 140.0).into())), false, 16);
        let background = pixel_at(&frame, 20, 20);
        for (x, y) in [(50, 60), (249, 60), (50, 219), (249, 219)] {
            assert_eq!(pixel_at(&frame, x, y), background, "zoomed corner ({x},{y}) is rounded away");
        }
        // The unscaled window's corner pixel now lies well inside the magnified window.
        for (x, y) in [(150, 140), (149, 139), (66, 76), (234, 204), (150, 62), (52, 140)] {
            assert_eq!(pixel_at(&frame, x, y), red, "interior ({x},{y}) keeps its colour");
        }
        // The arc radius doubled: 20px along the edge is still cut at 2x radius 16 -> 32.
        assert_eq!(pixel_at(&frame, 52, 62), background);
    }
}
