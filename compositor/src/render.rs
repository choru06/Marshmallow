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
                surface::WaylandSurfaceRenderElement, AsRenderElements, Kind, RenderElementStates,
            },
            Color32F, ExportMem, ImportAll, Offscreen, Renderer, Texture,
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

type Element<R> = WaylandSurfaceRenderElement<R>;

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
pub fn scene_elements<R>(renderer: &mut R, scene: &Scene<'_>) -> Vec<Element<R>>
where
    R: Renderer + ImportAll,
    R::TextureId: Clone + Texture + 'static,
{
    let scale = Scale::from(scene.output.current_scale().fractional_scale());
    let mut elements = Vec::new();

    if let Some((surface, location)) = scene.cursor {
        elements.extend(surface_tree(renderer, surface, location, scale));
    }
    if let Some((surface, location)) = scene.dnd_icon {
        elements.extend(surface_tree(renderer, surface, location, scale));
    }

    if let Some(lock_surface) = scene.lock {
        // Nothing but the lock surface may be visible while locked.
        if let Some(lock_surface) = lock_surface {
            elements.extend(surface_tree(
                renderer,
                lock_surface.wl_surface(),
                Point::default(),
                scale,
            ));
        }
        return elements;
    }

    let output = scene.output;
    elements.extend(layer_elements(renderer, output, Layer::Overlay, scale));
    if let Some(window) = scene.fullscreen {
        elements.extend(window_elements(renderer, scene.space, window, scale));
    }
    elements.extend(layer_elements(renderer, output, Layer::Top, scale));
    for window in scene.windows.iter().rev() {
        if Some(*window) != scene.fullscreen {
            elements.extend(window_elements(renderer, scene.space, window, scale));
        }
    }
    elements.extend(layer_elements(renderer, output, Layer::Bottom, scale));
    elements.extend(layer_elements(renderer, output, Layer::Background, scale));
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
