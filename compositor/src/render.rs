// SPDX-License-Identifier: GPL-3.0-or-later
//! Scene composition, frame callbacks and PNG screenshots, generic over the
//! renderer so the GLES (winit) and pixman (headless) backends share it.
//
// Frame-callback / presentation-feedback helpers adapted from Smithay's anvil
// `state.rs` (MIT); see PROVENANCE.md.

use std::{fs::File, io::BufWriter, path::Path, time::Duration};

use smithay::{
    backend::{
        allocator::Fourcc,
        renderer::{
            damage::OutputDamageTracker,
            element::{
                default_primary_scanout_output_compare, surface::render_elements_from_surface_tree,
                surface::WaylandSurfaceRenderElement, solid::SolidColorRenderElement, texture::TextureRenderElement,
                render_elements, utils::CropRenderElement, AsRenderElements, Id, Kind, RenderElementStates,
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
    utils::{Logical, Physical, Point, Rectangle, Scale, Size, Transform},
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
}

pub(crate) struct LeavingWindow {
    pub window: Window,
    pub rect: Rectangle<i32, Logical>,
    pub alpha: f32,
}

pub struct Scene<'a> {
    pub output: &'a Output,
    pub space: &'a Space<Window>,
    pub usable: Rectangle<i32, Logical>,
    pub viewport_offset: i32,
    pub(crate) strip_settle_offsets: Vec<(Window, i32)>,
    pub(crate) window_fades: WindowFadeScene,
    pub(crate) close_frames: Vec<crate::snapshot::CloseFrame>,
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
    pub(crate) strip_preview: Option<(StripRenderPreview, &'a PreviewPaint, &'a PreviewPaint)>,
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
    Clipped=CropRenderElement<WaylandSurfaceRenderElement<R>>,
    Preview=SolidColorRenderElement,
    Snapshot=TextureRenderElement<R::TextureId>,
}

type Element<R> = WaylandSurfaceRenderElement<R>;

// Stable identities let the damage tracker invalidate old and new bounds
// without allocating textures or invalidating the whole output every frame.
pub struct PreviewPaint {
    ids: [Id; 9],
}

impl Default for PreviewPaint {
    fn default() -> Self {
        Self { ids: std::array::from_fn(|_| Id::new()) }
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
    fn elements<R: Renderer + ImportAll>(&self, rect: Rectangle<i32, Logical>, scale: Scale<f64>) -> Vec<SceneElement<R>>
    where R::TextureId: 'static
    {
        preview_pieces(rect).into_iter().zip(&self.ids).filter_map(|((rect, tone), id)| {
            let geometry = preview_physical_rect(rect, scale);
            (geometry.size.w > 0 && geometry.size.h > 0).then(|| {
                SolidColorRenderElement::new(id.clone(), geometry, CommitCounter::default(), tone.color(), Kind::Unspecified).into()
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

fn window_elements<R>(renderer: &mut R, scene: &Scene<'_>, window: &Window, scale: Scale<f64>) -> Vec<SceneElement<R>>
where
    R: Renderer + ImportAll,
    R::TextureId: Clone + Texture + 'static,
{
    use crate::wm::geometry::ViewportClip;
    let extra = scene.strip_preview.as_ref().and_then(|(preview, _, _)| {
        preview.offsets.iter().find(|(candidate, _)| candidate == window).map(|(_, offset)| *offset)
    }).unwrap_or_else(|| scene.strip_settle_offsets.iter()
        .find(|(candidate, _)| candidate == window).map_or(0, |(_, offset)| *offset));
    let Some(offset) = scene.viewport_offset.checked_add(extra) else { return Vec::new(); };
    let clip = crate::shell::viewport_clip(window, scene.usable, offset);
    if clip == ViewportClip::Hidden { return Vec::new(); }
    let Some(mut location) = scene.space.element_location(window) else {
        return Vec::new();
    };
    let Some(x) = location.x.checked_add(crate::shell::viewport_render_offset(window, offset)) else { return Vec::new(); };
    location.x = x;
    let render_location = location - window.geometry().loc;
    let alpha = scene.window_fades.entering.iter()
        .find(|(candidate, _)| candidate == window).map_or(1.0, |(_, alpha)| *alpha);
    let elements = window.render_elements::<Element<R>>(
        renderer,
        render_location.to_physical_precise_round(scale),
        scale,
        alpha,
    );
    match clip {
        ViewportClip::Unrestricted => elements.into_iter().map(SceneElement::Surface).collect(),
        ViewportClip::Hidden => Vec::new(),
        ViewportClip::Cell(rect) => {
            // Round shared boundaries, not the size separately. Crop all
            // surface-tree elements (including subsurfaces and popups).
            let crop = preview_physical_rect(rect, scale);
            if crop.size.w <= 0 || crop.size.h <= 0 { return Vec::new(); }
            elements.into_iter().filter_map(|element| {
                CropRenderElement::from_element(element, scale, crop).map(SceneElement::Clipped)
            }).collect()
        }
    }
}

/// Move the live surface tree to the unclipped ghost origin, then crop
/// to its visible rectangle. The source is omitted from the normal pass.
fn strip_ghost_elements<R>(renderer: &mut R, preview: &StripRenderPreview, scale: Scale<f64>) -> Vec<SceneElement<R>>
where
    R: Renderer + ImportAll,
    R::TextureId: Clone + Texture + 'static,
{
    let loc = preview.geometry.ghost_origin;
    let surface_origin = preview.dragged.geometry().loc;
    let (Some(x), Some(y)) = (loc.x.checked_sub(surface_origin.x), loc.y.checked_sub(surface_origin.y)) else { return Vec::new(); };
    let location: Point<i32, Logical> = (x, y).into();
    let crop = preview_physical_rect(preview.geometry.ghost, scale);
    if crop.size.w <= 0 || crop.size.h <= 0 { return Vec::new(); }
    preview.dragged.render_elements::<Element<R>>(renderer,
        location.to_physical_precise_round(scale), scale, 0.82)
        .into_iter().filter_map(|element| {
            CropRenderElement::from_element(element, scale, crop).map(SceneElement::Clipped)
        }).collect()
}

/// A minimized window has already left Space and input routing. Render
/// its still-live surfaces only in the captured window bounds, underneath
/// the current interactive windows. Never emit duplicate surface IDs.
fn leaving_window_elements<R>(renderer: &mut R, leaving: &LeavingWindow, scale: Scale<f64>) -> Vec<SceneElement<R>>
where
    R: Renderer + ImportAll,
    R::TextureId: Clone + Texture + 'static,
{
    let origin = leaving.window.geometry().loc;
    let (Some(x), Some(y)) = (leaving.rect.loc.x.checked_sub(origin.x), leaving.rect.loc.y.checked_sub(origin.y)) else { return Vec::new(); };
    let loc: Point<i32, Logical> = (x, y).into();
    let crop = preview_physical_rect(leaving.rect, scale);
    if crop.size.w <= 0 || crop.size.h <= 0 || leaving.alpha <= 0.0 { return Vec::new(); }
    leaving.window.render_elements::<Element<R>>(renderer, loc.to_physical_precise_round(scale), scale, leaving.alpha)
        .into_iter().filter_map(|element| CropRenderElement::from_element(element, scale, crop).map(SceneElement::Clipped))
        .collect()
}

/// Render elements for the whole output, front (topmost) first.
pub fn scene_elements<R>(renderer: &mut R, scene: &Scene<'_>) -> Vec<SceneElement<R>>
where
    R: Renderer + ImportAll + crate::snapshot::SnapshotRenderer,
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
        elements.extend(window_elements(renderer, scene, window, scale));
    }
    elements.extend(layer_elements(renderer, output, Layer::Top, scale).into_iter().map(SceneElement::Surface));
    // Above normal windows, below shell overlays, top layers and fullscreen.
    if let Some((preview, ghost_paint, marker_paint)) = &scene.strip_preview {
        if let Some(marker) = preview.geometry.marker {
            elements.extend(marker_paint.elements::<R>(marker, scale));
        }
        elements.extend(ghost_paint.elements::<R>(preview.geometry.ghost, scale));
        elements.extend(strip_ghost_elements(renderer, preview, scale));
    }
    if let Some((rect, paint)) = scene.snap_preview {
        elements.extend(paint.elements::<R>(rect, scale));
    }
    for window in scene.windows.iter().rev() {
        if Some(*window) != scene.fullscreen
            && !scene.strip_preview.as_ref().is_some_and(|(preview, _, _)| &preview.dragged == *window) {
            elements.extend(window_elements(renderer, scene, window, scale));
        }
    }
    if scene.fullscreen.is_none() {
        for frame in scene.close_frames.iter().rev() {
            if let Some(element) = renderer.close_element(frame, scale) {
                elements.push(SceneElement::Snapshot(element));
            }
        }
        for leaving in scene.window_fades.leaving.iter().rev() {
            if !scene.windows.contains(&&leaving.window) {
                elements.extend(leaving_window_elements(renderer, leaving, scale));
            }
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
    R: Renderer + ImportAll + Offscreen<T> + ExportMem + crate::snapshot::SnapshotRenderer,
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
    fn viewport_clip_shares_physical_edges_at_fractional_scales() {
        use crate::wm::geometry::{viewport_plan, SizeLimits, ViewportClip};
        let usable = Rectangle::new((-41, 19).into(), (1001, 703).into());
        for density in 1..=3 {
            let limits = vec![SizeLimits::default(); usize::from(density)];
            let plan = viewport_plan(usable, &limits, 0, density).unwrap();
            for factor in [1.0, 1.25, 1.5, 1.75, 2.0] {
                let scale = Scale::from(factor);
                let target = preview_physical_rect(usable, scale);
                let mut cursor = target.loc.x;
                for side in &plan {
                    let ViewportClip::Cell(rect) = ViewportClip::for_side(usable, Some(*side)) else {
                        panic!("expected visible tile");
                    };
                    let cell = preview_physical_rect(rect, scale);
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
                        let crop = preview_physical_rect(rect, scale);
                        let physical_area = preview_physical_rect(area, scale);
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
            let surface = preview_physical_rect(unclipped, scale);
            let crop = preview_physical_rect(preview.ghost, scale);
            assert!(surface.loc.x < crop.loc.x);
            assert_eq!(surface.loc.x + surface.size.w, crop.loc.x + crop.size.w);
            assert_eq!(surface.size.h, crop.size.h);
        }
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
            let physical_area = preview_physical_rect(area, scale);
            for rect in [marker, preview.ghost] {
                let physical = preview_physical_rect(rect, scale);
                assert!(physical.loc.x >= physical_area.loc.x && physical.loc.y >= physical_area.loc.y);
                assert!(physical.loc.x + physical.size.w <= physical_area.loc.x + physical_area.size.w);
                assert!(physical.loc.y + physical.size.h <= physical_area.loc.y + physical_area.size.h);
                let pieces = preview_pieces(rect);
                let sum: i32 = pieces.iter().map(|(r, _)| {
                    let p = preview_physical_rect(*r, scale);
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
