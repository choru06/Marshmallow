// SPDX-License-Identifier: GPL-3.0-or-later
//! Nested backend: the compositor runs as a window of the current session.
//
// Adapted from Smithay's anvil `winit.rs` and smallvil `winit.rs` (MIT); see
// PROVENANCE.md.

use smithay::{
    backend::{
        allocator::dmabuf::Dmabuf,
        egl::EGLDevice,
        input::{AbsolutePositionEvent, ButtonState, InputEvent, KeyState, KeyboardKeyEvent, PointerButtonEvent},
        renderer::{
            damage::OutputDamageTracker, element::RenderElementStates, gles::GlesRenderer, ImportDma,
            ImportMemWl,
        },
        winit::{self, WinitEvent, WinitEventLoop, WinitGraphicsBackend},
    },
    delegate_dmabuf,
    input::{keyboard::Keycode, pointer::CursorImageStatus},
    output::{Mode, Output, PhysicalProperties, Scale, Subpixel},
    reexports::{
        calloop::LoopHandle,
        winit::{dpi::LogicalSize, window::Window as WinitWindow},
    },
    utils::{Logical, Physical, Point, Rectangle, Size, Transform},
    wayland::dmabuf::{DmabufFeedbackBuilder, DmabufGlobal, DmabufHandler, DmabufState, ImportNotifier},
};
use tracing::{info, warn};

use super::Backend;
use crate::{render, state::State};

/// Refresh rate reported for the nested output (the host paces real frames).
const REFRESH_MILLIHERTZ: i32 = 60_000;

// Track only events actually forwarded to the nested seat. Duplicate downs
// and orphan ups must not create an additional press/release pair.
fn track_host_press<T: Copy + PartialEq>(pressed: &mut Vec<T>, value: T, down: bool) -> bool {
    let previous = pressed.iter().position(|&old| old == value);
    match (down, previous) {
        (true, None) => pressed.push(value),
        (false, Some(index)) => { pressed.remove(index); }
        _ => return false,
    }
    true
}

fn track_host_key(pressed: &mut Vec<Keycode>, key: Keycode, state: KeyState) -> bool {
    track_host_press(pressed, key, state == KeyState::Pressed)
}

fn track_host_button(pressed: &mut Vec<u32>, button: u32, state: ButtonState) -> bool {
    track_host_press(pressed, button, state == ButtonState::Pressed)
}

// Use the same release/cancellation boundary for both loss of host focus
// and loss of a drawable output. The guest must not retain stale presses.
fn recover_host_presses(state: &mut State, keys: &mut Vec<Keycode>, buttons: &mut Vec<u32>) {
    let time = std::time::Duration::from(state.clock.now()).as_millis() as u32;
    state.recover_host_input(keys, buttons, time);
    keys.clear();
    buttons.clear();
}

fn drawable_size(size: Size<i32, Physical>, scale: f64) -> bool {
    drawable_dimensions(size.w, size.h, scale)
}

fn drawable_dimensions(width: i32, height: i32, scale: f64) -> bool {
    width > 0 && height > 0 && scale.is_finite() && scale > 0.0
}

// Smithay 0.7 normalizes both Winit touch axes by the host width. Read the
// physical samples instead, mapping each axis independently to logical output.
fn touch_location(
    raw: Point<f64, Physical>, physical: (i32, i32), output: Rectangle<i32, Logical>,
) -> Option<Point<f64, Logical>> {
    if !raw.x.is_finite() || !raw.y.is_finite() || physical.0 <= 0 || physical.1 <= 0
        || output.size.w <= 0 || output.size.h <= 0
    {
        return None;
    }
    let x = raw.x / f64::from(physical.0) * f64::from(output.size.w);
    let y = raw.y / f64::from(physical.1) * f64::from(output.size.h);
    Some(Point::from((x.max(0.0), y.max(0.0))) + output.loc.to_f64())
}

pub struct WinitBackend {
    graphics: WinitGraphicsBackend<GlesRenderer>,
    damage_tracker: OutputDamageTracker,
    drawable: bool,
}

impl WinitBackend {
    pub fn renderer(&mut self) -> &mut GlesRenderer {
        self.graphics.renderer()
    }

    pub fn schedule_redraw(&mut self) {
        if self.drawable {
            self.graphics.window().request_redraw();
        }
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
            // A frame with no submission cannot confirm a pending session lock.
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

    let size = graphics.window_size();
    let scale_factor = graphics.window().scale_factor();
    if !drawable_size(size, scale_factor) {
        return Err("nested host returned an invalid initial output size/scale".into());
    }
    let mode = Mode {
        size,
        refresh: REFRESH_MILLIHERTZ,
    };
    // Follow the host's scale so the nested desktop has the logical size asked for.
    let scale = Scale::Fractional(scale_factor);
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
            drawable: true,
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

    let mut host_pressed_keys = Vec::new();
    let mut host_pressed_buttons = Vec::new();
    handle
        .insert_source(event_loop, move |event, _, state| match event {
            WinitEvent::Resized { size, scale_factor } => {
                let Backend::Winit(backend) = &mut state.backend else {
                    return;
                };
                let was_drawable = backend.drawable;
                backend.drawable = drawable_size(size, scale_factor);
                if !backend.drawable {
                    // A non-drawable host cannot safely receive a guest
                    // interaction. Resize may precede or replace Focus(false).
                    if was_drawable {
                        recover_host_presses(state, &mut host_pressed_keys, &mut host_pressed_buttons);
                    }
                    // Host minimization/resize may transiently report 0x0.
                    // Keep the last valid logical layout; never advertise an
                    // invalid wl_output mode or spin on an unusable EGL target.
                    return;
                }
                if !was_drawable {
                    backend.damage_tracker = OutputDamageTracker::from_output(&state.output);
                }
                let mode = Mode {
                    size,
                    refresh: REFRESH_MILLIHERTZ,
                };
                let scale = Scale::Fractional(scale_factor);
                state.output.change_current_state(Some(mode), None, Some(scale), None);
                state.output.set_preferred(mode);
                state.output_layout_changed();
            }
            WinitEvent::Input(event) => {
                // Do not create new guest presses, gestures or activation
                // evidence against the retained (now invisible) layout.
                if !matches!(&state.backend, Backend::Winit(backend) if backend.drawable) {
                    return;
                }
                match &event {
                    InputEvent::Keyboard { event: key } => {
                        if !track_host_key(&mut host_pressed_keys, key.key_code(), key.state()) {
                            return;
                        }
                    }
                    InputEvent::PointerButton { event: button } => {
                        if !track_host_button(&mut host_pressed_buttons, button.button_code(), button.state()) {
                            return;
                        }
                    }
                    _ => {}
                }
                let raw_touch = match &event {
                    InputEvent::TouchDown { event } => Some((event.x(), event.y()).into()),
                    InputEvent::TouchMotion { event } => Some((event.x(), event.y()).into()),
                    _ => None,
                };
                if let Some(raw) = raw_touch {
                    let Backend::Winit(backend) = &state.backend else { return; };
                    let size = backend.graphics.window().inner_size();
                    let physical = (size.width as i32, size.height as i32);
                    let Some(location) = touch_location(raw, physical, state.output_geometry()) else { return; };
                    state.process_nested_input_event(event, Some(location));
                } else {
                    state.process_nested_input_event(event, None);
                }
            }
            WinitEvent::Redraw => {
                if matches!(&state.backend, Backend::Winit(backend) if backend.drawable) {
                    state.render_frame();
                }
            }
            WinitEvent::CloseRequested => {
                info!("nested window closed");
                state.loop_signal.stop();
            }
            WinitEvent::Focus(false) => {
                // Host focus can move while a pointer button, touch contact or
                // modifier is held. Never depend on the host delivering ups.
                recover_host_presses(state, &mut host_pressed_keys, &mut host_pressed_buttons);
            }
            WinitEvent::Focus(true) => {}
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
            Backend::Headless(_) => false,
        };
        if imported {
            let _ = notifier.successful::<State>();
        } else {
            notifier.failed();
        }
    }
}
delegate_dmabuf!(State);

#[cfg(test)]
mod tests {
    use super::{touch_location, Rectangle};
    use super::{drawable_dimensions, drawable_size, track_host_button, track_host_key, ButtonState, KeyState, Keycode};

    #[test]
    fn nested_keyboard_recovers_after_losing_focus_with_keys_held() {
        let shift = Keycode::new(50);
        let letter = Keycode::new(38);
        let mut pressed = Vec::new();

        assert!(track_host_key(&mut pressed, shift, KeyState::Pressed));
        assert!(track_host_key(&mut pressed, letter, KeyState::Pressed));
        assert!(!track_host_key(&mut pressed, letter, KeyState::Pressed));
        assert!(pressed.drain(..).eq([shift, letter]));

        assert!(!track_host_key(&mut pressed, shift, KeyState::Released));
        assert!(!track_host_key(&mut pressed, letter, KeyState::Released));
        assert!(track_host_key(&mut pressed, letter, KeyState::Pressed));
        assert!(track_host_key(&mut pressed, letter, KeyState::Released));
        assert!(pressed.is_empty());
    }

    #[test]
    fn host_buttons_ignore_duplicate_and_orphan_events_after_recovery() {
        let mut pressed = Vec::new();
        assert!(track_host_button(&mut pressed, 0x110, ButtonState::Pressed));
        assert!(!track_host_button(&mut pressed, 0x110, ButtonState::Pressed));
        assert!(track_host_button(&mut pressed, 0x111, ButtonState::Pressed));
        assert!(pressed.drain(..).eq([0x110, 0x111]));
        assert!(!track_host_button(&mut pressed, 0x110, ButtonState::Released));
        assert!(!track_host_button(&mut pressed, 0x111, ButtonState::Released));
        assert!(track_host_button(&mut pressed, 0x110, ButtonState::Pressed));
        assert!(track_host_button(&mut pressed, 0x110, ButtonState::Released));
        assert!(pressed.is_empty());
    }

    #[test]
    fn drawable_loss_recovery_releases_real_guest_keys_and_buttons_once() {
        use crate::test_support::TestServer;
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let surface = server.surface(&client, &window.surface);
        let key = Keycode::new(38);
        let mut keys = Vec::new();
        let mut buttons = Vec::new();
        assert!(track_host_key(&mut keys, key, KeyState::Pressed));
        server.state.on_key(key, KeyState::Pressed, 1);
        assert!(track_host_button(&mut buttons, 0x110, ButtonState::Pressed));
        server.pointer_press(&surface, 0x110);
        server.roundtrip(&mut client);
        assert_eq!(client.data.keyboard_keys.len(), 1);
        assert_eq!(client.data.pointer_buttons.len(), 1);

        super::recover_host_presses(&mut server.state, &mut keys, &mut buttons);
        server.roundtrip(&mut client);
        assert!(keys.is_empty() && buttons.is_empty());
        assert!(server.state.seat.get_keyboard().unwrap().pressed_keys().is_empty());
        assert!(!server.state.seat.get_pointer().unwrap().is_grabbed());
        assert_eq!(client.data.keyboard_keys.len(), 2);
        assert_eq!(client.data.pointer_buttons.len(), 2);
        // The host may send Focus(false) after the non-drawable resize.
        super::recover_host_presses(&mut server.state, &mut keys, &mut buttons);
        server.roundtrip(&mut client);
        assert_eq!(client.data.keyboard_keys.len(), 2);
        assert_eq!(client.data.pointer_buttons.len(), 2);
        assert!(!track_host_key(&mut keys, key, KeyState::Released));
        assert!(!track_host_button(&mut buttons, 0x110, ButtonState::Released));
        // A fresh press after the surface returns is not suppressed.
        assert!(track_host_key(&mut keys, key, KeyState::Pressed));
        assert!(track_host_button(&mut buttons, 0x110, ButtonState::Pressed));
    }

    #[test]
    fn drawable_output_requires_positive_dimensions_and_finite_scale() {
        assert!(drawable_size((1920, 1080).into(), 1.25));
        assert!(!drawable_size((0, 1080).into(), 1.0));
        assert!(!drawable_size((1920, 0).into(), 1.0));
        // Smithay Size rejects negative dimensions at construction in debug builds.
        assert!(!drawable_dimensions(-1, 1080, 1.0));
        assert!(!drawable_dimensions(1920, -1, 1.0));
        assert!(!drawable_size((1920, 1080).into(), 0.0));
        assert!(!drawable_size((1920, 1080).into(), f64::NAN));
        assert!(!drawable_size((1920, 1080).into(), f64::INFINITY));
    }

    #[test]
    fn touch_mapping_preserves_each_axis_in_landscape_portrait_and_hidpi_outputs() {
        for (physical, logical, raw, expected) in [
            ((1280, 800), (1280, 800), (640.0, 600.0), (640.0, 600.0)),
            ((800, 1280), (800, 1280), (400.0, 960.0), (400.0, 960.0)),
            ((2560, 1600), (1280, 800), (1280.0, 1200.0), (640.0, 600.0)),
            ((2400, 1600), (1600, 1067), (600.0, 800.0), (400.0, 533.5)),
        ] {
            let output = Rectangle::new((0, 0).into(), logical.into());
            assert_eq!(touch_location(raw.into(), physical, output), Some(expected.into()));
        }
    }

    #[test]
    fn touch_mapping_keeps_signed_output_origins_and_rejects_invalid_dimensions() {
        let output = Rectangle::new((-800, -300).into(), (800, 600).into());
        assert_eq!(touch_location((800.0, 600.0).into(), (1600, 1200), output), Some((-400.0, 0.0).into()));
        for physical in [(0, 1200), (1600, 0), (-1, 1200), (1600, -1)] {
            assert_eq!(touch_location((10.0, 20.0).into(), physical, output), None);
        }
        for raw in [(f64::NAN, 20.0), (10.0, f64::INFINITY), (f64::NEG_INFINITY, 0.0)] {
            assert_eq!(touch_location(raw.into(), (1600, 1200), output), None);
        }
        let empty = Rectangle::new((0, 0).into(), (0, 600).into());
        assert_eq!(touch_location((10.0, 20.0).into(), (1600, 1200), empty), None);
    }
}
