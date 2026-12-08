// SPDX-License-Identifier: GPL-3.0-or-later
//! Scene composition, frame callbacks and PNG screenshots, generic over the
//! renderer so the GLES (winit) and pixman (headless) backends share it.
//
// Frame-callback / presentation-feedback helpers adapted from Smithay's anvil
// `state.rs` (MIT); see PROVENANCE.md.

use std::{cell::RefCell, collections::HashMap, fs::File, io::BufWriter, path::Path, time::Duration};

use smithay::{
    backend::{
        allocator::Fourcc,
        renderer::{
            damage::OutputDamageTracker,
            element::{
                default_primary_scanout_output_compare, surface::render_elements_from_surface_tree,
                surface::WaylandSurfaceRenderElement, solid::SolidColorRenderElement,
                render_elements, AsRenderElements, Element as RenderElementInfo, RenderElement, Id, Kind, RenderElementStates,
                utils::{CropRenderElement, Relocate, RelocateRenderElement, RescaleRenderElement},
            },
            utils::CommitCounter, Color32F, ExportMem, ImportAll, Offscreen, Renderer, Texture,
        },
    },
    desktop::{
        layer_map_for_output,
        utils::{
            send_frames_surface_tree, surface_presentation_feedback_flags_from_states,
            surface_primary_scanout_output, update_surface_primary_scanout_output,
            with_surfaces_surface_tree, OutputPresentationFeedback,
        },
        Space, Window,
    },
    output::Output,
    reexports::wayland_server::protocol::wl_surface::WlSurface,
    utils::{Buffer, Logical, Physical, Point, Rectangle, Scale, Size, Transform},
    wayland::{
        fractional_scale::with_fractional_scale, session_lock::LockSurface,
        shell::wlr_layer::Layer,
    },
};

/// Clear colour behind everything (a dark "marshmallow night" plum).
pub const CLEAR_COLOR: Color32F = Color32F::new(0.12, 0.10, 0.14, 1.0);
/// What a locked session shows where no lock surface has been drawn yet.
pub const LOCKED_COLOR: Color32F = Color32F::new(0.0, 0.0, 0.0, 1.0);

/// Everything visible on one output, borrowed from the compositor state.
pub struct Scene<'a> {
    pub output: &'a Output,
    pub space: &'a Space<Window>,
    /// Visible windows bottom to top.
    pub windows: Vec<&'a Window>,
    /// The topmost window when it is fullscreen; drawn above the top layer.
    pub fullscreen: Option<&'a Window>,
    /// `Some` while the session is locked (or being locked).
    pub lock: Option<Option<&'a LockSurface>>,
    /// Client cursor surface and the position of its top-left corner.
    pub cursor: Option<(&'a WlSurface, Point<i32, Logical>)>,
    pub dnd_icon: Option<(&'a WlSurface, Point<i32, Logical>)>,
    pub snap_preview: Option<(Rectangle<i32, Logical>, &'a PreviewPaint)>,
    pub assist_preview: Option<((Rectangle<i32, Logical>, &'a PreviewPaint), (Rectangle<i32, Logical>, &'a PreviewPaint))>,
    pub assist_cards: Vec<crate::wm::snap_assist::Card<Window>>,
    pub thumbnail_paint: &'a ThumbnailPaint,
}

impl Scene<'_> {
    pub fn clear_color(&self) -> Color32F {
        if self.lock.is_some() {
            LOCKED_COLOR
        } else {
            CLEAR_COLOR
        }
    }
}

render_elements! {
    pub SceneElement<R> where R: ImportAll, R::TextureId: 'static;
    Surface=WaylandSurfaceRenderElement<R>,
    Preview=SolidColorRenderElement,
    Thumbnail=ThumbnailElement<R>,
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
    fn elements<R: Renderer + ImportAll>(&self, renderer: &mut R, scene: &Scene<'_>, scale: Scale<f64>)
        -> Vec<SceneElement<R>>
    where R::TextureId: Clone + Texture + 'static {
        let mut previous = std::mem::take(&mut *self.ids.borrow_mut());
        let mut next = HashMap::new();
        let mut result = Vec::new();
        for (i, card) in scene.assist_cards.iter().take(self.backgrounds.len()).enumerate() {
            let outer = preview_physical_rect(card.rect, scale);
            if outer.size.w <= 12 || outer.size.h <= 12 { continue; }
            let inner = Rectangle::new((outer.loc.x+6,outer.loc.y+6).into(),
                (outer.size.w-12,outer.size.h-12).into());
            if card.selected {
                result.extend(self.selected.elements::<R>(card.rect, scale));
            }
            let source = preview_physical_rect(card.choice.source, scale);
            if source.size.w > 0 && source.size.h > 0 {
                let ratio = (f64::from(inner.size.w)/f64::from(source.size.w))
                    .min(f64::from(inner.size.h)/f64::from(source.size.h)).min(1.0);
                let dx = ((f64::from(inner.size.w)-f64::from(source.size.w)*ratio)/2.0).round() as i32;
                let dy = ((f64::from(inner.size.h)-f64::from(source.size.h)*ratio)/2.0).round() as i32;
                let offset = Point::from((inner.loc.x+dx-source.loc.x,inner.loc.y+dy-source.loc.y));
                // Crop before and after scaling: decorations, child surfaces
                // and fractional rounding cannot escape the card.
                for element in window_elements(renderer, scene.space, &card.choice.window, scale)
                    .into_iter().take(MAX_THUMBNAIL_ELEMENTS)
                {
                    let original = element.id().clone();
                    let Some(cropped) = CropRenderElement::from_element(element, scale, source) else { continue; };
                    let resized = RescaleRenderElement::from_element(cropped, source.loc, ratio);
                    let moved = RelocateRenderElement::from_element(resized, offset, Relocate::Relative);
                    let Some(fitted) = CropRenderElement::from_element(moved, scale, inner) else { continue; };
                    let id = previous.remove(&original).unwrap_or_else(Id::new);
                    next.insert(original, id.clone());
                    result.push(SceneElement::Thumbnail(ThumbnailCopy { id, element: fitted }));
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
    if w <= 0 || h <= 0 {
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

// Round absolute edges so neighbouring pieces meet at fractional scales.
fn preview_physical_rect(rect: Rectangle<i32, Logical>, scale: Scale<f64>) -> Rectangle<i32, Physical> {
    let start = rect.loc.to_physical_precise_round(scale);
    let end = (rect.loc + rect.size.to_point()).to_physical_precise_round(scale);
    Rectangle::new(start, (end - start).to_size())
}

impl PreviewPaint {
    pub fn candidate() -> Self {
        Self { candidate: true, ..Self::default() }
    }

    fn elements<R: Renderer + ImportAll>(&self, rect: Rectangle<i32, Logical>, scale: Scale<f64>) -> Vec<SceneElement<R>>
    where R::TextureId: 'static
    {
        preview_pieces(rect).into_iter().zip(&self.ids).filter_map(|((rect, tone), id)| {
            let geometry = preview_physical_rect(rect, scale);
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
    R: Renderer + ImportAll,
    R::TextureId: Clone + Texture + 'static,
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

fn layer_elements<R>(renderer: &mut R, output: &Output, layer: Layer, scale: Scale<f64>) -> Vec<Element<R>>
where
    R: Renderer + ImportAll,
    R::TextureId: Clone + Texture + 'static,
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
            geometry.loc.to_physical_precise_round(scale),
            scale,
            1.0,
        ));
    }
    elements
}

fn window_elements<R>(renderer: &mut R, space: &Space<Window>, window: &Window, scale: Scale<f64>) -> Vec<Element<R>>
where
    R: Renderer + ImportAll,
    R::TextureId: Clone + Texture + 'static,
{
    let Some(location) = space.element_location(window) else {
        return Vec::new();
    };
    let render_location = location - window.geometry().loc;
    window.render_elements::<Element<R>>(
        renderer,
        render_location.to_physical_precise_round(scale),
        scale,
        1.0,
    )
}

/// Render elements for the whole output, front (topmost) first.
pub fn scene_elements<R>(renderer: &mut R, scene: &Scene<'_>) -> Vec<SceneElement<R>>
where
    R: Renderer + ImportAll,
    R::TextureId: Clone + Texture + 'static,
{
    let scale = Scale::from(scene.output.current_scale().fractional_scale());
    let mut elements = Vec::new();

    if let Some((surface, location)) = scene.cursor {
        elements.extend(surface_tree(renderer, surface, location, scale).into_iter().map(SceneElement::Surface));
    }
    if let Some((surface, location)) = scene.dnd_icon {
        elements.extend(surface_tree(renderer, surface, location, scale).into_iter().map(SceneElement::Surface));
    }

    if let Some(lock_surface) = scene.lock {
        // Nothing but the lock surface may be visible while locked.
        if let Some(lock_surface) = lock_surface {
            elements.extend(surface_tree(
                renderer,
                lock_surface.wl_surface(),
                Point::default(),
                scale,
            ).into_iter().map(SceneElement::Surface));
        }
        return elements;
    }

    let output = scene.output;
    elements.extend(layer_elements(renderer, output, Layer::Overlay, scale).into_iter().map(SceneElement::Surface));
    if let Some(window) = scene.fullscreen {
        elements.extend(window_elements(renderer, scene.space, window, scale).into_iter().map(SceneElement::Surface));
    }
    elements.extend(layer_elements(renderer, output, Layer::Top, scale).into_iter().map(SceneElement::Surface));
    // Above normal windows, below shell overlays, top layers and fullscreen.
    if let Some((rect, paint)) = scene.snap_preview {
        elements.extend(paint.elements::<R>(rect, scale));
    }
    elements.extend(scene.thumbnail_paint.elements::<R>(renderer, scene, scale));
    if let Some(((source, source_paint), (target, target_paint))) = scene.assist_preview {
        elements.extend(source_paint.elements::<R>(source, scale));
        elements.extend(target_paint.elements::<R>(target, scale));
    }
    for window in scene.windows.iter().rev() {
        if Some(*window) != scene.fullscreen {
            elements.extend(window_elements(renderer, scene.space, window, scale).into_iter().map(SceneElement::Surface));
        }
    }
    elements.extend(layer_elements(renderer, output, Layer::Bottom, scale).into_iter().map(SceneElement::Surface));
    elements.extend(layer_elements(renderer, output, Layer::Background, scale).into_iter().map(SceneElement::Surface));
    elements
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
            default_primary_scanout_output_compare,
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
    if let Some((surface, _)) = scene.cursor {
        with_surfaces_surface_tree(surface, update);
    }
}

/// Sends `wl_surface.frame` callbacks to everything on the output.
pub fn send_frames(scene: &Scene<'_>, time: Duration) {
    let output = scene.output;
    // Surfaces that are not primarily on this output get at most one callback a second.
    let throttle = Some(Duration::from_secs(1));
    for window in &scene.windows {
        window.send_frame(output, time, throttle, surface_primary_scanout_output);
    }
    for layer in layer_map_for_output(output).layers() {
        layer.send_frame(output, time, throttle, surface_primary_scanout_output);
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
    for (surface, _) in scene.cursor.iter().chain(scene.dnd_icon.iter()) {
        send_frames_surface_tree(surface, output, time, throttle, surface_primary_scanout_output);
    }
}

/// Collects wp_presentation feedback for surfaces drawn in this frame.
pub fn take_presentation_feedback(
    scene: &Scene<'_>,
    states: &RenderElementStates,
) -> OutputPresentationFeedback {
    let output = scene.output;
    let mut feedback = OutputPresentationFeedback::new(output);
    for window in &scene.windows {
        window.take_presentation_feedback(&mut feedback, surface_primary_scanout_output, |surface, _| {
            surface_presentation_feedback_flags_from_states(surface, states)
        });
    }
    for layer in layer_map_for_output(output).layers() {
        layer.take_presentation_feedback(&mut feedback, surface_primary_scanout_output, |surface, _| {
            surface_presentation_feedback_flags_from_states(surface, states)
        });
    }
    feedback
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

/// Renders the scene into an offscreen buffer and writes it as an RGBA PNG.
pub fn capture_png<R, T>(renderer: &mut R, scene: &Scene<'_>, path: &Path) -> Result<Size<i32, Physical>, ScreenshotError>
where
    R: Renderer + ImportAll + Offscreen<T> + ExportMem,
    R::TextureId: Clone + Texture + 'static,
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
        let target = preview_physical_rect(rect, scale);
        // Round each rectangle's two edges consistently; adjacent parts share
        // an edge at any fractional scale.
        let pieces: Vec<_> = preview_pieces(rect).into_iter()
            .map(|(piece, _)| preview_physical_rect(piece, scale)).collect();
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
}
