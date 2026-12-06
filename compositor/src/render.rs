// SPDX-License-Identifier: GPL-3.0-or-later
//! Scene composition, frame callbacks and PNG screenshots, generic over the
//! renderer so the GLES (winit) and pixman (headless) backends share it.
//
// Frame-callback / presentation-feedback helpers adapted from Smithay's anvil
// `state.rs` (MIT); see PROVENANCE.md.

use std::{
    fs::{self, OpenOptions},
    io::{BufWriter, Write},
    os::unix::fs::OpenOptionsExt,
    path::Path,
    sync::atomic::{AtomicU64, Ordering},
    time::{Duration, SystemTime, UNIX_EPOCH},
};

use smithay::{
    backend::{
        allocator::Fourcc,
        renderer::{
            damage::OutputDamageTracker,
            element::{
                default_primary_scanout_output_compare, surface::render_elements_from_surface_tree,
                surface::WaylandSurfaceRenderElement, solid::SolidColorRenderElement,
                render_elements, AsRenderElements, Id, Kind, RenderElementStates,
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

// A single bounded, tightly packed top-down frame. Keep acquisition separate
// from compression and publication so recording can consume pixels directly.
pub struct CapturedFrame {
    pub size: Size<i32, Physical>,
    pub rgba: Vec<u8>,
}

const MAX_CAPTURE_PIXELS: usize = 16_000_000;
static CAPTURE_SEQUENCE: AtomicU64 = AtomicU64::new(0);

fn rgba_byte_len(width: i32, height: i32) -> Result<usize, ScreenshotError> {
    let pixels = usize::try_from(width).ok().zip(usize::try_from(height).ok())
        .and_then(|(w, h)| w.checked_mul(h))
        .filter(|pixels| (1..=MAX_CAPTURE_PIXELS).contains(pixels));
    pixels.and_then(|n| n.checked_mul(4))
        .ok_or_else(|| ScreenshotError::Render("capture size exceeds 16 million pixels".into()))
}

pub fn capture_id() -> String {
    let timestamp = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default();
    let sequence = CAPTURE_SEQUENCE.fetch_add(1, Ordering::Relaxed);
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
    R: Renderer + ImportAll + Offscreen<T> + ExportMem,
    R::TextureId: Clone + Texture + 'static,
{
    capture_rgba_cached::<R, T>(renderer, scene, &mut None)?
        .ok_or_else(|| ScreenshotError::Render("initial capture had no pixels".into()))
}

/// Return None only if the retained target has no new visible damage.
/// Any failure invalidates the target and its associated damage history.
pub fn capture_rgba_cached<R, T>(
    renderer: &mut R, scene: &Scene<'_>, cache: &mut Option<CaptureTarget<T>>,
) -> Result<Option<CapturedFrame>, ScreenshotError>
where
    R: Renderer + ImportAll + Offscreen<T> + ExportMem,
    R::TextureId: Clone + Texture + 'static,
{
    let previous = cache.take();
    let render_err = |err: &dyn std::fmt::Display| ScreenshotError::Render(err.to_string());
    if scene.lock.is_some() {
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
        let encode_err = |err: &dyn std::fmt::Display| ScreenshotError::Encode(err.to_string());
        if self.rgba.len() != rgba_byte_len(self.size.w, self.size.h)? {
            return Err(ScreenshotError::Encode("invalid frame length".into()));
        }
        let parent = path.parent().filter(|parent| !parent.as_os_str().is_empty())
            .unwrap_or_else(|| Path::new("."));
        let stage = parent.join(format!(".marshmallow-shot-{}.tmp", capture_id()));
        let file = OpenOptions::new().write(true).create_new(true).mode(0o600)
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
            fs::hard_link(&stage, path).map_err(|err| encode_err(&err))
        })();
        // Never remove the destination, even on failure. Only our exclusive stage.
        let cleanup = fs::remove_file(&stage).map_err(|err| encode_err(&err));
        result.and(cleanup)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cached_capture_skips_static_frames_and_refreshes_changed_pixels() {
        let (mut backend, output) = crate::backend::headless::init((64, 64)).unwrap();
        let space = Space::<Window>::default();
        let paint = PreviewPaint::default();
        let mut scene = Scene {
            output: &output, space: &space, windows: vec![], fullscreen: None,
            lock: None, cursor: None, dnd_icon: None, snap_preview: None,
        };
        let mut cache = None;
        let first = capture_rgba_cached::<_, smithay::reexports::pixman::Image<'static, 'static>>(
            backend.renderer(), &scene, &mut cache).unwrap().unwrap();
        assert_eq!(first.rgba.len(), 64 * 64 * 4);
        assert!(capture_rgba_cached(backend.renderer(), &scene, &mut cache).unwrap().is_none());
        scene.snap_preview = Some((Rectangle::new((8, 8).into(), (24, 24).into()), &paint));
        let changed = capture_rgba_cached(backend.renderer(), &scene, &mut cache).unwrap().unwrap();
        assert_ne!(first.rgba, changed.rgba);
        let full = capture_rgba::<_, smithay::reexports::pixman::Image<'static, 'static>>(
            backend.renderer(), &scene).unwrap();
        assert_eq!(changed.rgba, full.rgba, "incremental render must match fresh capture");
        assert!(capture_rgba_cached(backend.renderer(), &scene, &mut cache).unwrap().is_none());
        scene.snap_preview = None;
        assert_eq!(capture_rgba_cached(backend.renderer(), &scene, &mut cache).unwrap().unwrap().rgba, first.rgba);
        scene.lock = Some(None);
        assert!(capture_rgba_cached(backend.renderer(), &scene, &mut cache).is_err());
        assert!(cache.is_none(), "locked capture must discard previous pixels");
        scene.lock = None;
        assert_eq!(capture_rgba_cached(backend.renderer(), &scene, &mut cache).unwrap().unwrap().rgba, first.rgba);
    }

    #[test]
    fn capture_readback_size_is_bounded() {
        assert_eq!(rgba_byte_len(3840, 2160).unwrap(), 3840 * 2160 * 4);
        assert!(rgba_byte_len(0, 100).is_err());
        assert!(rgba_byte_len(-1, 100).is_err());
        assert!(rgba_byte_len(16384, 16384).is_err());
        assert!(rgba_byte_len(i32::MAX, i32::MAX).is_err());
    }

    #[test]
    fn capture_save_is_private_and_never_replaces_existing_files() {
        use std::os::unix::fs::PermissionsExt;
        let dir = std::env::temp_dir().join(format!("mm-capture-save-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir(&dir).unwrap();
        let path = dir.join("shot.png");
        let frame = CapturedFrame { size: (2, 1).into(), rgba: vec![255, 0, 0, 255, 0, 255, 0, 255] };
        frame.save_png(&path).unwrap();
        let original = std::fs::read(&path).unwrap();
        assert_eq!(&original[..8], b"\x89PNG\r\n\x1a\n");
        assert_eq!(std::fs::metadata(&path).unwrap().permissions().mode() & 0o777, 0o600);
        assert!(frame.save_png(&path).is_err());
        assert_eq!(std::fs::read(&path).unwrap(), original);
        let link = dir.join("link.png");
        std::os::unix::fs::symlink(&path, &link).unwrap();
        assert!(frame.save_png(&link).is_err());
        assert!(std::fs::symlink_metadata(&link).unwrap().is_symlink());
        assert_eq!(std::fs::read_dir(&dir).unwrap().count(), 2);
        std::fs::remove_dir_all(&dir).unwrap();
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
