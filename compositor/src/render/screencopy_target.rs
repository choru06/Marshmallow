// SPDX-License-Identifier: GPL-3.0-or-later
//! Retained, damage-tracked readback targets for wlr-screencopy.
//!
//! A screencopy client (xdg-desktop-portal-wlr, OBS, grim) usually asks for
//! one frame per display refresh. Rendering the whole scene into a fresh
//! offscreen buffer for every request made each request a full repaint and a
//! full GPU read-back on the main loop, even on a static desktop. A target
//! here keeps its framebuffer, its damage tracker and its last read-back
//! pixels, so an unchanged scene costs no rendering at all and a changed one
//! repaints only its damaged elements.
//!
//! The target is rendered with the output's own transform into a buffer of
//! the output's mode size, the same orientation the output is scanned out in.
//! wlr-screencopy clients expect exactly that and apply the advertised
//! `wl_output` transform themselves.

use std::{
    collections::VecDeque,
    sync::atomic::{AtomicU64, Ordering},
};

use smithay::{
    backend::{
        allocator::{dmabuf::Dmabuf, Buffer as DmabufBuffer, Fourcc},
        egl::EGLDevice,
        renderer::{
            damage::OutputDamageTracker,
            gles::{GlesRenderbuffer, GlesRenderer},
            Bind, BlitFrame, ExportMem, Frame, ImportAll, ImportMem, Offscreen, Renderer, Texture, TextureFilter,
        },
    },
    backend::renderer::element::{surface::WaylandSurfaceRenderElement, AsRenderElements},
    desktop::Window,
    utils::{Buffer, Logical, Physical, Point, Rectangle, Scale, Size, Transform},
};

use super::{rgba_byte_len, scene_elements, CapturedFrame, Scene, ScreenshotError};

/// Damage sets kept for clients that skip a few frames. Older readers get
/// full damage, which the protocol allows.
const DAMAGE_HISTORY: usize = 8;

/// Generations are unique across every target, so a reader's last generation
/// from a discarded target can never look current for its replacement.
static NEXT_GENERATION: AtomicU64 = AtomicU64::new(1);

fn next_generation() -> u64 {
    NEXT_GENERATION.fetch_add(1, Ordering::Relaxed)
}

/// Damage history of a retained target and, once someone asked for it, the
/// CPU read-back of its current contents. Independent of the renderer.
///
/// Rendering and reading back are separate steps: a dmabuf client is served
/// by a GPU blit from the retained framebuffer, so its frames never cost a
/// GPU-to-CPU copy. Only SHM clients read back, at most once per generation.
pub struct ScreencopyPixels {
    size: Size<i32, Physical>,
    /// The read-back of `generation`, if one was made.
    frame: Option<CapturedFrame>,
    generation: u64,
    /// `None` marks a full repaint (a new or resized target).
    history: VecDeque<(u64, Option<Vec<Rectangle<i32, Buffer>>>)>,
}

impl ScreencopyPixels {
    fn new(size: Size<i32, Physical>) -> Self {
        let generation = next_generation();
        let mut history = VecDeque::with_capacity(DAMAGE_HISTORY);
        history.push_back((generation, None));
        Self { size, frame: None, generation, history }
    }

    fn advance(&mut self, damage: Vec<Rectangle<i32, Buffer>>) {
        self.frame = None;
        self.generation = next_generation();
        if self.history.len() == DAMAGE_HISTORY {
            self.history.pop_front();
        }
        self.history.push_back((self.generation, Some(damage)));
    }

    /// Buffer size: the mode size for outputs, in buffer orientation.
    pub fn size(&self) -> Size<i32, Physical> {
        self.size
    }

    /// Top-down RGBA of the current generation, once [`read_back`] made it.
    pub fn frame(&self) -> Option<&CapturedFrame> {
        self.frame.as_ref()
    }

    pub fn generation(&self) -> u64 {
        self.generation
    }

    /// Buffer-space damage since a reader last saw `seen`.
    /// `None` means everything; an empty list means nothing changed.
    pub fn damage_since(&self, seen: Option<u64>) -> Option<Vec<Rectangle<i32, Buffer>>> {
        let seen = seen?;
        if seen >= self.generation {
            return Some(Vec::new());
        }
        // Only a generation this target produced and still remembers can be
        // continued; anything else is an older target or expired history.
        let position = self.history.iter().position(|(generation, _)| *generation == seen)?;
        let mut damage = Vec::new();
        for (_, rects) in self.history.iter().skip(position + 1) {
            damage.extend(rects.as_ref()?.iter().copied());
        }
        Some(damage)
    }
}

/// One output's retained screencopy framebuffer for a given renderer.
pub struct ScreencopyTarget<T> {
    target: T,
    tracker: OutputDamageTracker,
    size: Size<i32, Physical>,
    scale: f64,
    transform: Transform,
    pixels: ScreencopyPixels,
}

impl<T> ScreencopyTarget<T> {
    pub fn pixels(&self) -> &ScreencopyPixels {
        &self.pixels
    }
}

/// Map tracker damage into buffer coordinates.
///
/// Smithay reports render damage in output space. For rotated outputs the
/// same rectangle is reported in both interpretations (output space mapped
/// through the transform, and taken as buffer space). Over-reporting damage
/// is allowed by the protocol; under-reporting would leave stale pixels in a
/// client's copy.
/// Map a rectangle of the upright (transformed) output into the mode-sized
/// buffer that a renderer with this output transform draws into.
///
/// Smithay's renderers draw an output with transform `T` the way
/// `Rectangle::to_buffer` maps a surface with buffer transform `T.invert()`,
/// so the inverse is used here. Capture regions and damage both go through
/// this one mapping, and the unit tests check it against what the pixman and
/// GLES renderers actually draw.
pub(crate) fn upright_to_buffer(
    rect: Rectangle<i32, Logical>,
    mode: Size<i32, Physical>,
    transform: Transform,
) -> Rectangle<i32, Buffer> {
    let upright = transform.transform_size(mode).to_logical(1);
    rect.to_buffer(1, transform.invert(), &upright)
}

pub(crate) fn buffer_damage(
    damage: &[Rectangle<i32, Physical>],
    mode: Size<i32, Physical>,
    transform: Transform,
) -> Vec<Rectangle<i32, Buffer>> {
    let buffer_bounds = Rectangle::<i32, Buffer>::from_size((mode.w, mode.h).into());
    let mut rects = Vec::with_capacity(damage.len() * 2);
    for rect in damage {
        let mapped = upright_to_buffer(rect.to_logical(1), mode, transform);
        if let Some(rect) = mapped.intersection(buffer_bounds) {
            rects.push(rect);
        }
        if transform != Transform::Normal {
            let raw = Rectangle::<i32, Buffer>::new((rect.loc.x, rect.loc.y).into(), (rect.size.w, rect.size.h).into());
            if let Some(rect) = raw.intersection(buffer_bounds) {
                rects.push(rect);
            }
        }
    }
    rects
}

/// Bring a retained target up to date with `scene`.
///
/// Renders only damaged elements and never reads back; see [`read_back`] and
/// [`blit_to_dmabuf`]. Any failure discards the target and its damage
/// history, so the next reader receives full damage from a fresh target.
pub fn refresh<R, T>(
    renderer: &mut R,
    scene: &Scene<'_>,
    cache: &mut Option<ScreencopyTarget<T>>,
) -> Result<(), ScreenshotError>
where
    R: Renderer + ImportAll + ImportMem + super::rounded_clip::ClipRenderer + crate::snapshot::SnapshotRenderer + Offscreen<T>,
    R::TextureId: Clone + Texture + Send + 'static,
{
    let previous = cache.take();
    if scene.lock.is_some() {
        return Err(ScreenshotError::Render("screencopy is disabled while locking or locked".into()));
    }
    let output = scene.output;
    let mode = output.current_mode()
        .ok_or_else(|| ScreenshotError::Render("output has no mode".into()))?;
    let size = mode.size;
    // Bounds the read-back a later SHM client may ask for.
    rgba_byte_len(size.w, size.h)?;
    let scale = output.current_scale().fractional_scale();
    let transform = output.current_transform();
    let elements = scene_elements(renderer, scene);
    render_retained(renderer, previous, size, scale, transform, &elements, scene.clear_color(), cache)
}

/// Bring a retained target up to date with a toplevel window alone, drawn
/// at `scale` with its geometry at the origin. Popups and subsurfaces
/// outside the geometry are cut off; decorations the compositor draws are
/// not included. Like [`refresh`], failures discard the target.
pub fn refresh_window<R, T>(
    renderer: &mut R,
    window: &Window,
    scale: f64,
    cache: &mut Option<ScreencopyTarget<T>>,
) -> Result<(), ScreenshotError>
where
    R: Renderer + ImportAll + Offscreen<T>,
    R::TextureId: Clone + Texture + Send + 'static,
{
    let previous = cache.take();
    let (size, location) = window_capture_layout(window.geometry(), scale)
        .ok_or_else(|| ScreenshotError::Render("window has no capturable size".into()))?;
    rgba_byte_len(size.w, size.h)?;
    let elements = window.render_elements::<WaylandSurfaceRenderElement<R>>(renderer, location, Scale::from(scale), 1.0);
    let clear = smithay::backend::renderer::Color32F::new(0.0, 0.0, 0.0, 0.0);
    render_retained(renderer, previous, size, scale, Transform::Normal, &elements, clear, cache)
}

/// Buffer size of a window capture and where the window's surface origin
/// lands in it: the geometry, scaled and rounded up, starts at (0, 0).
pub(crate) fn window_capture_layout(
    geometry: Rectangle<i32, Logical>,
    scale: f64,
) -> Option<(Size<i32, Physical>, Point<i32, Physical>)> {
    if !scale.is_finite() || scale <= 0.0 || geometry.size.w <= 0 || geometry.size.h <= 0 {
        return None;
    }
    let size: Size<i32, Physical> = geometry.size.to_f64().to_physical(scale).to_i32_ceil();
    let location: Point<i32, Physical> = Point::<f64, Logical>::from((-f64::from(geometry.loc.x), -f64::from(geometry.loc.y)))
        .to_physical(scale)
        .to_i32_round();
    (size.w > 0 && size.h > 0).then_some((size, location))
}

/// Render `elements` into the retained target `previous` if it still has
/// the same size, scale and transform, or into a fresh one, and record the
/// damage as a new generation.
#[allow(clippy::too_many_arguments)]
fn render_retained<R, T, E>(
    renderer: &mut R,
    previous: Option<ScreencopyTarget<T>>,
    size: Size<i32, Physical>,
    scale: f64,
    transform: Transform,
    elements: &[E],
    clear: smithay::backend::renderer::Color32F,
    cache: &mut Option<ScreencopyTarget<T>>,
) -> Result<(), ScreenshotError>
where
    R: Renderer + Offscreen<T>,
    E: smithay::backend::renderer::element::RenderElement<R>,
{
    let render_err = |err: &dyn std::fmt::Display| ScreenshotError::Render(err.to_string());
    let buffer_size = size.to_logical(1).to_buffer(1, Transform::Normal);
    let (mut target, mut tracker, retained) = match previous {
        Some(previous) if previous.size == size && previous.scale == scale && previous.transform == transform =>
            (previous.target, previous.tracker, Some(previous.pixels)),
        _ => (
            renderer.create_buffer(Fourcc::Abgr8888, buffer_size).map_err(|err| render_err(&err))?,
            OutputDamageTracker::new(size, scale, transform),
            None,
        ),
    };
    let age = if retained.is_some() { 1 } else { 0 };
    let damage = {
        let mut framebuffer = renderer.bind(&mut target).map_err(|err| render_err(&err))?;
        let damage: Option<Vec<Rectangle<i32, Physical>>> = tracker
            .render_output(renderer, &mut framebuffer, age, elements, clear)
            .map_err(|err| render_err(&format!("{err:?}")))?
            .damage
            .map(|damage| damage.to_vec());
        damage.filter(|damage| !damage.is_empty())
    };
    let pixels = match (retained, damage) {
        (Some(retained), None) => retained,
        (Some(mut retained), Some(damage)) => {
            retained.advance(buffer_damage(&damage, size, transform));
            retained
        }
        (None, _) => ScreencopyPixels::new(size),
    };
    *cache = Some(ScreencopyTarget { target, tracker, size, scale, transform, pixels });
    Ok(())
}

/// Read the current generation of a retained target back into memory, for
/// SHM clients. Does nothing if this generation was already read back.
pub fn read_back<R, T>(renderer: &mut R, cache: &mut Option<ScreencopyTarget<T>>) -> Result<(), ScreenshotError>
where
    R: Renderer + Offscreen<T> + ExportMem,
{
    let Some(retained) = cache.as_mut() else {
        return Err(ScreenshotError::Render("no retained screencopy target".into()));
    };
    if retained.pixels.frame.is_some() {
        return Ok(());
    }
    let result = read_target(renderer, &mut retained.target, retained.size);
    match result {
        Ok(frame) => {
            retained.pixels.frame = Some(frame);
            Ok(())
        }
        Err(err) => {
            *cache = None;
            Err(err)
        }
    }
}

fn read_target<R, T>(renderer: &mut R, target: &mut T, size: Size<i32, Physical>) -> Result<CapturedFrame, ScreenshotError>
where
    R: Renderer + Offscreen<T> + ExportMem,
{
    let render_err = |err: &dyn std::fmt::Display| ScreenshotError::Render(err.to_string());
    let byte_len = rgba_byte_len(size.w, size.h)?;
    let region = Rectangle::from_size(size.to_logical(1).to_buffer(1, Transform::Normal));
    let framebuffer = renderer.bind(target).map_err(|err| render_err(&err))?;
    let mapping = renderer.copy_framebuffer(&framebuffer, region, Fourcc::Abgr8888)
        .map_err(|err| render_err(&err))?;
    // Offscreen targets are top-down, matching `capture_rgba`.
    let pixels = renderer.map_texture(&mapping).map_err(|err| render_err(&err))?;
    let pixels = pixels.get(..byte_len)
        .ok_or_else(|| ScreenshotError::Render("short pixel read-back".into()))?;
    Ok(CapturedFrame { size, rgba: pixels.to_vec() })
}

/// Copy `region` of a retained GLES target into a client dmabuf on the GPU.
///
/// Both framebuffers are top-down in memory, so buffer coordinates are GL
/// coordinates and no flip is needed. The copy is complete when this returns:
/// the client may read the dmabuf as soon as it receives `ready`.
pub fn blit_to_dmabuf(
    renderer: &mut GlesRenderer,
    cache: &mut Option<ScreencopyTarget<GlesRenderbuffer>>,
    dmabuf: &mut Dmabuf,
    region: Rectangle<i32, Buffer>,
) -> Result<(), ScreenshotError> {
    let render_err = |err: &dyn std::fmt::Display| ScreenshotError::Render(err.to_string());
    let Some(retained) = cache.as_mut() else {
        return Err(ScreenshotError::Render("no retained screencopy target".into()));
    };
    let bounds = Rectangle::<i32, Buffer>::from_size((retained.size.w, retained.size.h).into());
    let dmabuf_size = DmabufBuffer::size(dmabuf);
    if region.intersection(bounds) != Some(region) || dmabuf_size != region.size {
        return Err(ScreenshotError::Render("dmabuf does not match the captured region".into()));
    }
    let source = Rectangle::<i32, Physical>::new((region.loc.x, region.loc.y).into(), (region.size.w, region.size.h).into());
    let destination = Rectangle::<i32, Physical>::from_size((region.size.w, region.size.h).into());
    let from = renderer.bind(&mut retained.target).map_err(|err| render_err(&err))?;
    let mut to = renderer.bind(dmabuf).map_err(|err| render_err(&err))?;
    let mut frame = renderer.render(&mut to, destination.size, Transform::Normal)
        .map_err(|err| render_err(&err))?;
    frame.blit_from(&from, source, destination, TextureFilter::Nearest)
        .map_err(|err| render_err(&err))?;
    let sync = frame.finish().map_err(|err| render_err(&err))?;
    sync.wait().map_err(|err| render_err(&format!("{err:?}")))?;
    Ok(())
}

/// Dmabuf formats a GLES renderer can blit captures into, with the
/// modifiers it can render to.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct DmabufCaptureInfo {
    /// `dev_t` of the render node the blits run on, when EGL names one.
    /// ext-image-copy-capture offers dmabufs only with it.
    pub device: Option<u64>,
    pub formats: Vec<(Fourcc, Vec<u64>)>,
}

/// Formats offered to capture clients, in order of preference.
pub(crate) const CAPTURE_DMABUF_FORMATS: [Fourcc; 2] = [Fourcc::Argb8888, Fourcc::Xrgb8888];

pub fn dmabuf_capture_info(renderer: &GlesRenderer) -> DmabufCaptureInfo {
    let formats = <GlesRenderer as Bind<Dmabuf>>::supported_formats(renderer).unwrap_or_default();
    let device = EGLDevice::device_for_display(renderer.egl_context().display())
        .and_then(|device| device.try_get_render_node())
        .ok()
        .flatten()
        .map(|node| u64::from(node.dev_id()));
    DmabufCaptureInfo {
        device,
        formats: capture_formats(formats.iter().map(|format| (format.code, u64::from(format.modifier)))),
    }
}

/// Keep the capture formats the renderer can render to, each with its
/// modifiers in the renderer's order and without duplicates.
pub(crate) fn capture_formats(renderable: impl Iterator<Item = (Fourcc, u64)>) -> Vec<(Fourcc, Vec<u64>)> {
    let mut formats: Vec<(Fourcc, Vec<u64>)> = CAPTURE_DMABUF_FORMATS.iter().map(|code| (*code, Vec::new())).collect();
    for (code, modifier) in renderable {
        if let Some((_, modifiers)) = formats.iter_mut().find(|(entry, _)| *entry == code) {
            if !modifiers.contains(&modifier) {
                modifiers.push(modifier);
            }
        }
    }
    formats.retain(|(_, modifiers)| !modifiers.is_empty());
    formats
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::render::{CursorPaint, PreviewPaint, ThumbnailPaint};
    use smithay::{
        desktop::{Space, Window},
        reexports::pixman::Image,
    };

    fn rect(x: i32, y: i32, w: i32, h: i32) -> Rectangle<i32, Buffer> {
        Rectangle::new((x, y).into(), (w, h).into())
    }

    fn pixels_with_history() -> ScreencopyPixels {
        let mut pixels = ScreencopyPixels::new((2, 2).into());
        pixels.advance(vec![rect(0, 0, 1, 1)]);
        pixels.advance(vec![rect(1, 1, 1, 1)]);
        pixels
    }

    #[test]
    fn damage_history_reports_changes_since_each_reader() {
        let pixels = pixels_with_history();
        let generations: Vec<_> = pixels.history.iter().map(|(generation, _)| *generation).collect();
        assert_eq!(pixels.damage_since(None), None, "a new reader needs the whole frame");
        assert_eq!(pixels.damage_since(Some(pixels.generation())), Some(Vec::new()));
        assert_eq!(pixels.damage_since(Some(generations[1])), Some(vec![rect(1, 1, 1, 1)]));
        assert_eq!(pixels.damage_since(Some(generations[0])),
            Some(vec![rect(0, 0, 1, 1), rect(1, 1, 1, 1)]));
        // A reader from before the target existed sees the full repaint.
        assert_eq!(pixels.damage_since(Some(generations[0] - 1)), None);
        assert_eq!(pixels.damage_since(Some(0)), None);
    }

    #[test]
    fn damage_history_expires_to_full_damage() {
        let mut pixels = ScreencopyPixels::new((2, 2).into());
        let first = pixels.generation();
        for _ in 0..DAMAGE_HISTORY + 2 {
            pixels.advance(vec![rect(0, 0, 1, 1)]);
        }
        assert_eq!(pixels.history.len(), DAMAGE_HISTORY);
        assert_eq!(pixels.damage_since(Some(first)), None);
        let recent = pixels.history[DAMAGE_HISTORY - 2].0;
        assert_eq!(pixels.damage_since(Some(recent)), Some(vec![rect(0, 0, 1, 1)]));
    }

    #[test]
    fn generations_never_repeat_across_targets() {
        let old = ScreencopyPixels::new((1, 1).into());
        let replacement = ScreencopyPixels::new((1, 1).into());
        assert!(replacement.generation() > old.generation());
        assert_eq!(replacement.damage_since(Some(old.generation())), None);
    }

    #[test]
    fn rotated_damage_covers_both_coordinate_interpretations() {
        let mode: Size<i32, Physical> = (64, 32).into();
        let damage = [Rectangle::<i32, Physical>::new((2, 4).into(), (6, 10).into())];
        assert_eq!(buffer_damage(&damage, mode, Transform::Normal), vec![rect(2, 4, 6, 10)]);
        for transform in [Transform::_90, Transform::_180, Transform::_270, Transform::Flipped90] {
            let mapped = upright_to_buffer(damage[0].to_logical(1), mode, transform);
            let rects = buffer_damage(&damage, mode, transform);
            assert!(rects.contains(&mapped), "{transform:?}: {rects:?}");
            assert!(rects.contains(&rect(2, 4, 6, 10)), "{transform:?}: {rects:?}");
            for rect in rects {
                assert!(rect.loc.x >= 0 && rect.loc.y >= 0
                    && rect.loc.x + rect.size.w <= mode.w && rect.loc.y + rect.size.h <= mode.h);
            }
        }
    }

    fn scene<'a>(
        output: &'a smithay::output::Output, space: &'a Space<Window>, cursor: &'a CursorPaint,
        thumbnails: &'a ThumbnailPaint,
    ) -> Scene<'a> {
        let size = output.current_mode().unwrap().size;
        let upright = output.current_transform().transform_size(size);
        Scene {
            usable: Rectangle::from_size((upright.w, upright.h).into()), viewport_offset: 0, secondary_strips: Vec::new(),
            strip_settle_offsets: vec![], strip_preview: None, window_fades: Default::default(), close_frames: vec![],
            output, space, windows: vec![], fullscreen: vec![],
            lock: None, cursor: None, named_cursor: None, cursor_paint: cursor, cursor_size: 32, cursor_theme: None,
            dnd_icon: None, previews: [None, None], assist_cards: vec![],
            thumbnail_paint: thumbnails, overview: None, overview_exit: None,
            focus_ring: None, wallpaper: None,
            ssd_titlebars: None, ssd_hover: None, switcher: None, osd: None, drop_preview: None, zoom: None,
        }
    }

    fn pixel(frame: &CapturedFrame, x: i32, y: i32) -> [u8; 4] {
        let i = ((y * frame.size.w + x) * 4) as usize;
        [frame.rgba[i], frame.rgba[i + 1], frame.rgba[i + 2], frame.rgba[i + 3]]
    }

    #[test]
    fn retained_target_skips_unchanged_frames_and_tracks_damage() {
        let (mut backend, output) = crate::backend::headless::init((64, 64), 60_000).unwrap();
        let space = Space::<Window>::default();
        let (cursor, thumbnails, paint) = (CursorPaint::default(), ThumbnailPaint::default(), PreviewPaint::default());
        let mut scene = scene(&output, &space, &cursor, &thumbnails);
        let mut cache: Option<ScreencopyTarget<Image<'static, 'static>>> = None;
        refresh(backend.renderer(), &scene, &mut cache).unwrap();
        let first = cache.as_ref().unwrap().pixels().generation();
        assert!(cache.as_ref().unwrap().pixels().frame().is_none(), "rendering alone reads nothing back");
        read_back(backend.renderer(), &mut cache).unwrap();
        let reference = crate::render::capture_rgba::<_, Image<'static, 'static>>(backend.renderer(), &scene).unwrap();
        assert_eq!(cache.as_ref().unwrap().pixels().frame().unwrap().rgba, reference.rgba);
        let before = CapturedFrame { size: reference.size, rgba: reference.rgba.clone() };

        refresh(backend.renderer(), &scene, &mut cache).unwrap();
        assert_eq!(cache.as_ref().unwrap().pixels().generation(), first, "an unchanged scene is not read back");
        assert!(cache.as_ref().unwrap().pixels().frame().is_some(), "the earlier read-back stays current");
        assert_eq!(cache.as_ref().unwrap().pixels().damage_since(Some(first)), Some(Vec::new()));

        scene.previews[1] = Some((Rectangle::new((8, 8).into(), (24, 24).into()), &paint));
        refresh(backend.renderer(), &scene, &mut cache).unwrap();
        assert!(cache.as_ref().unwrap().pixels().frame().is_none(), "a repaint invalidates the read-back");
        read_back(backend.renderer(), &mut cache).unwrap();
        let pixels = cache.as_ref().unwrap().pixels();
        assert!(pixels.generation() > first);
        let damage = pixels.damage_since(Some(first)).unwrap();
        assert!(!damage.is_empty());
        let reference = crate::render::capture_rgba::<_, Image<'static, 'static>>(backend.renderer(), &scene).unwrap();
        let frame = pixels.frame().unwrap();
        assert_eq!(frame.rgba, reference.rgba);
        // Every changed pixel lies inside the reported damage.
        for y in 0..64 {
            for x in 0..64 {
                if pixel(&before, x, y) != pixel(frame, x, y) {
                    assert!(damage.iter().any(|rect| rect.contains((x, y))), "({x}, {y}) changed outside {damage:?}");
                }
            }
        }

        scene.lock = Some(None);
        assert!(refresh(backend.renderer(), &scene, &mut cache).is_err());
        assert!(cache.is_none(), "a locked scene discards the retained pixels");
    }

    /// Bounding box of every pixel that differs from `background`.
    fn changed_bounds(frame: &CapturedFrame, background: [u8; 4]) -> Option<Rectangle<i32, Buffer>> {
        let (mut min, mut max) = ((i32::MAX, i32::MAX), (i32::MIN, i32::MIN));
        for y in 0..frame.size.h {
            for x in 0..frame.size.w {
                if pixel(frame, x, y) != background {
                    min = (min.0.min(x), min.1.min(y));
                    max = (max.0.max(x), max.1.max(y));
                }
            }
        }
        (min.0 <= max.0).then(|| Rectangle::new(min.into(), (max.0 - min.0 + 1, max.1 - min.1 + 1).into()))
    }

    /// Render a preview on an output and return the buffer size and the
    /// bounds of every pixel that the preview changed.
    fn preview_bounds(gles: bool, mode: (i32, i32), transform: Transform, preview: Rectangle<i32, Logical>)
        -> Option<(Size<i32, Physical>, Option<Rectangle<i32, Buffer>>)> {
        let (mut backend, output) = match crate::backend::headless::init_with_renderer(mode, 60_000, gles, None) {
            Ok(backend) => backend,
            Err(err) if gles => {
                eprintln!("skipping GLES orientation check: {err}");
                return None;
            }
            Err(err) => panic!("pixman backend: {err}"),
        };
        output.change_current_state(None, Some(transform), None, None);
        let space = Space::<Window>::default();
        let (cursor, thumbnails, paint) = (CursorPaint::default(), ThumbnailPaint::default(), PreviewPaint::default());
        let mut scene = scene(&output, &space, &cursor, &thumbnails);
        let mut capture = |scene: &Scene<'_>| {
            let (mut pixman, mut gles_cache) = (None, None);
            backend.capture_screencopy(scene, &mut pixman, &mut gles_cache).unwrap();
            backend.screencopy_read_back(&mut pixman, &mut gles_cache).unwrap();
            pixman.and_then(|target| target.pixels.frame).or_else(|| gles_cache.and_then(|target| target.pixels.frame)).unwrap()
        };
        let background = capture(&scene);
        let background = pixel(&background, 0, 0);
        scene.previews[1] = Some((preview, &paint));
        let frame = capture(&scene);
        Some((frame.size, changed_bounds(&frame, background)))
    }

    #[test]
    fn rotated_outputs_are_read_back_in_buffer_orientation() {
        let mode: Size<i32, Physical> = (64, 32).into();
        let preview = Rectangle::<i32, Logical>::new((4, 6).into(), (10, 20).into());
        for gles in [false, true] {
            for transform in [Transform::_90, Transform::_180, Transform::_270, Transform::Flipped90] {
                let upright = transform.transform_size(mode);
                // The same scene on an unrotated output of the upright size.
                let Some((_, reference)) = preview_bounds(gles, (upright.w, upright.h), Transform::Normal, preview) else {
                    return;
                };
                let reference = reference.expect("the preview draws visible pixels");
                let (size, rotated) = preview_bounds(gles, (mode.w, mode.h), transform, preview).unwrap();
                assert_eq!(size, mode, "{transform:?}: the buffer keeps the mode size");
                let reference = Rectangle::<i32, Logical>::new(
                    (reference.loc.x, reference.loc.y).into(), (reference.size.w, reference.size.h).into());
                let expected = upright_to_buffer(reference, mode, transform);
                let other = reference.to_buffer(1, transform, &upright.to_logical(1));
                assert_eq!(rotated, Some(expected),
                    "gles={gles} {transform:?}: upright {reference:?}, the other mapping would give {other:?}");
            }
        }
    }

    #[test]
    fn capture_formats_keep_renderable_formats_and_their_modifiers() {
        let linear = 0u64;
        let tiled = 0x0100_0000_0000_0001u64;
        let formats = capture_formats([
            (Fourcc::Xrgb8888, tiled),
            (Fourcc::Nv12, linear),
            (Fourcc::Xrgb8888, linear),
            (Fourcc::Xrgb8888, tiled),
            (Fourcc::Abgr8888, linear),
        ].into_iter());
        assert_eq!(formats, vec![(Fourcc::Xrgb8888, vec![tiled, linear])],
            "formats the renderer cannot target are not offered");
        assert!(capture_formats(std::iter::empty()).is_empty());
        let both = capture_formats([(Fourcc::Xrgb8888, linear), (Fourcc::Argb8888, linear)].into_iter());
        assert_eq!(both.iter().map(|(code, _)| *code).collect::<Vec<_>>(), CAPTURE_DMABUF_FORMATS.to_vec(),
            "the preferred order does not depend on the renderer's order");
    }

    #[test]
    fn window_capture_layout_puts_the_geometry_at_the_origin() {
        let geometry = Rectangle::new((12, 8).into(), (160, 120).into());
        let (size, location) = window_capture_layout(geometry, 1.0).unwrap();
        assert_eq!((size.w, size.h), (160, 120));
        assert_eq!((location.x, location.y), (-12, -8));

        // Fractional scales round the size up so no window pixel is lost.
        let (size, location) = window_capture_layout(Rectangle::new((3, 0).into(), (101, 51).into()), 1.5).unwrap();
        assert_eq!((size.w, size.h), (152, 77));
        assert_eq!((location.x, location.y), (-5, 0));

        assert!(window_capture_layout(Rectangle::new((0, 0).into(), (0, 10).into()), 1.0).is_none());
        assert!(window_capture_layout(geometry, 0.0).is_none());
        assert!(window_capture_layout(geometry, f64::NAN).is_none());
    }
}
