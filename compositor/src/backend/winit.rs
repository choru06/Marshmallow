// SPDX-License-Identifier: GPL-3.0-or-later
//! Nested backend: the compositor runs as a window of the current session.
//
// Adapted from Smithay's anvil `winit.rs` and smallvil `winit.rs` (MIT); see
// PROVENANCE.md.

use smithay::{
    backend::{
        allocator::dmabuf::Dmabuf,
        egl::EGLDevice,
        renderer::{
            damage::OutputDamageTracker, element::RenderElementStates, gles::GlesRenderer, ImportDma,
            ImportMemWl,
        },
        winit::{self, WinitEvent, WinitEventLoop, WinitGraphicsBackend},
    },
    delegate_dmabuf,
    input::pointer::CursorImageStatus,
    output::{Mode, Output, PhysicalProperties, Scale, Subpixel},
    reexports::{
        calloop::LoopHandle,
        winit::{dpi::LogicalSize, window::Window as WinitWindow},
    },
    utils::Transform,
    wayland::dmabuf::{DmabufFeedbackBuilder, DmabufGlobal, DmabufHandler, DmabufState, ImportNotifier},
};
use tracing::{info, warn};

use super::Backend;
use crate::{render, state::State};

/// Refresh rate reported for the nested output (the host paces real frames).
const REFRESH_MILLIHERTZ: i32 = 60_000;

pub struct WinitBackend {
    graphics: WinitGraphicsBackend<GlesRenderer>,
    damage_tracker: OutputDamageTracker,
}

impl WinitBackend {
    pub fn renderer(&mut self) -> &mut GlesRenderer {
        self.graphics.renderer()
    }

    pub fn schedule_redraw(&mut self) {
        self.graphics.window().request_redraw();
    }

    pub fn update_cursor(&mut self, status: &CursorImageStatus) {
        let window = self.graphics.window();
        match status {
            CursorImageStatus::Hidden => window.set_cursor_visible(false),
            CursorImageStatus::Named(icon) => {
                window.set_cursor_visible(true);
                window.set_cursor(*icon);
            }
            // The client's cursor surface is composited by us; hide the host's.
            CursorImageStatus::Surface(_) => window.set_cursor_visible(false),
        }
    }

    pub fn reset_damage(&mut self, output: &Output) {
        self.damage_tracker = OutputDamageTracker::from_output(output);
    }

    pub fn render(&mut self, scene: &render::Scene<'_>) -> Result<Option<RenderElementStates>, String> {
        // Buffer age 0 = redraw everything that is damaged-or-not each frame.
        // Smithay 0.7 binds GL targets lazily, so querying EGL_BUFFER_AGE before
        // rendering fails with EGL_BAD_SURFACE on Mesa; a nested output is
        // cheap enough to repaint fully. Stage 1's DRM backend tracks ages.
        let age = 0;
        let (damage, states) = {
            let (renderer, mut framebuffer) = self.graphics.bind().map_err(|err| err.to_string())?;
            let elements = render::scene_elements(renderer, scene);
            let result = self
                .damage_tracker
                .render_output(renderer, &mut framebuffer, age, &elements, scene.clear_color())
                .map_err(|err| format!("{err:?}"))?;
            (result.damage.cloned(), result.states)
        };
        let Some(damage) = damage else {
            return Ok(None);
        };
        self.graphics
            .submit(Some(&damage))
            .map_err(|err| err.to_string())?;
        Ok(Some(states))
    }
}

/// Creates the nested window, its output and the winit event source.
pub fn init(size: (i32, i32)) -> Result<(WinitBackend, WinitEventLoop, Output), String> {
    let attributes = WinitWindow::default_attributes()
        .with_inner_size(LogicalSize::new(f64::from(size.0), f64::from(size.1)))
        .with_title("Marshmallow compositor (nested)")
        .with_visible(true);
    let (graphics, event_loop) =
        winit::init_from_attributes::<GlesRenderer>(attributes).map_err(|err| err.to_string())?;

    let mode = Mode {
        size: graphics.window_size(),
        refresh: REFRESH_MILLIHERTZ,
    };
    // Follow the host's scale so the nested desktop has the logical size asked for.
    let scale = Scale::Fractional(graphics.window().scale_factor());
    let output = Output::new(
        "winit".to_owned(),
        PhysicalProperties {
            size: (0, 0).into(),
            subpixel: Subpixel::Unknown,
            make: "Marshmallow".into(),
            model: "Nested".into(),
        },
    );
    // The GL surface of a winit window is y-flipped relative to Wayland's origin.
    output.change_current_state(Some(mode), Some(Transform::Flipped180), Some(scale), Some((0, 0).into()));
    output.set_preferred(mode);
    let damage_tracker = OutputDamageTracker::from_output(&output);

    Ok((
        WinitBackend {
            graphics,
            damage_tracker,
        },
        event_loop,
        output,
    ))
}

/// Registers the winit event source and the renderer-dependent globals.
pub fn register(state: &mut State, event_loop: WinitEventLoop, handle: &LoopHandle<'static, State>) -> Result<(), String> {
    let Backend::Winit(backend) = &mut state.backend else {
        return Err("not a winit backend".into());
    };
    let renderer = backend.graphics.renderer();
    let shm_formats = renderer.shm_formats();
    let dmabuf_formats = renderer.dmabuf_formats();
    let render_node = EGLDevice::device_for_display(renderer.egl_context().display())
        .and_then(|device| device.try_get_render_node());
    state.shm_state.update_formats(shm_formats);

    let dmabuf_state = &mut state.dmabuf_state;
    let global = match render_node {
        Ok(Some(node)) => match DmabufFeedbackBuilder::new(node.dev_id(), dmabuf_formats.clone()).build() {
            Ok(feedback) => dmabuf_state
                .create_global_with_default_feedback::<State>(&state.display_handle, &feedback),
            Err(err) => {
                warn!(%err, "no dmabuf feedback, falling back to linux-dmabuf v3");
                dmabuf_state.create_global::<State>(&state.display_handle, dmabuf_formats)
            }
        },
        _ => {
            warn!("no render node, falling back to linux-dmabuf v3");
            dmabuf_state.create_global::<State>(&state.display_handle, dmabuf_formats)
        }
    };
    state.dmabuf_global = Some(global);

    handle
        .insert_source(event_loop, |event, _, state| match event {
            WinitEvent::Resized { size, scale_factor } => {
                let mode = Mode {
                    size,
                    refresh: REFRESH_MILLIHERTZ,
                };
                let scale = Scale::Fractional(scale_factor);
                state.output.change_current_state(Some(mode), None, Some(scale), None);
                state.output.set_preferred(mode);
                state.output_layout_changed();
            }
            WinitEvent::Input(event) => state.process_input_event(event),
            WinitEvent::Redraw => state.render_frame(),
            WinitEvent::CloseRequested => {
                info!("nested window closed");
                state.loop_signal.stop();
            }
            WinitEvent::Focus(_) => {}
        })
        .map_err(|err| err.to_string())?;
    Ok(())
}

impl DmabufHandler for State {
    fn dmabuf_state(&mut self) -> &mut DmabufState {
        &mut self.dmabuf_state
    }

    fn dmabuf_imported(&mut self, _global: &DmabufGlobal, dmabuf: Dmabuf, notifier: ImportNotifier) {
        let imported = match &mut self.backend {
            Backend::Winit(backend) => backend.renderer().import_dmabuf(&dmabuf, None).is_ok(),
            Backend::Headless(backend) => backend.import_dmabuf(&dmabuf),
        };
        let imported = imported && self.extra_outputs.iter_mut().filter(|extra| extra.backend.is_gles()).all(|extra| extra.backend.import_dmabuf(&dmabuf));
        if imported {
            let _ = notifier.successful::<State>();
        } else {
            notifier.failed();
        }
    }
}
delegate_dmabuf!(State);
