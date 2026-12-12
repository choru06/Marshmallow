// SPDX-License-Identifier: GPL-3.0-or-later
//! Nested backend: the compositor runs as a window of the current session.
//
// Adapted from Smithay's anvil `winit.rs` and smallvil `winit.rs` (MIT); see
// PROVENANCE.md.

use std::time::Instant;

use smithay::{
    backend::{
        allocator::dmabuf::Dmabuf,
        egl::EGLDevice,
        input::{AbsolutePositionEvent, ButtonState, InputEvent, KeyState, KeyboardKeyEvent, PointerButtonEvent},
        renderer::{
            damage::OutputDamageTracker, element::RenderElementStates, gles::GlesRenderer, ImportDma,
            Frame, ImportMemWl, Renderer,
        },
        winit::{self, WinitEvent, WinitEventLoop, WinitGraphicsBackend},
    },
    delegate_dmabuf,
    input::{keyboard::Keycode, pointer::CursorImageStatus},
    output::{Mode, Output, PhysicalProperties, Scale, Subpixel},
    reexports::{
        calloop::{timer::{TimeoutAction, Timer}, LoopHandle, RegistrationToken},
        winit::{dpi::LogicalSize, window::Window as WinitWindow},
    },
    utils::{Logical, Physical, Point, Rectangle, Size, Transform},
    wayland::dmabuf::{DmabufFeedbackBuilder, DmabufGlobal, DmabufHandler, DmabufState, ImportNotifier},
};
use tracing::{info, trace, warn};

use super::{frame_clock::FrameScheduler, Backend};
use crate::{render, state::State};

/// Demand rate reported for the nested output; the host may deliver it slower.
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
    Some(Point::from((x, y)) + output.loc.to_f64())
}

fn frame_buffer_age(pending_lock: bool, observed: Option<usize>) -> usize {
    if pending_lock { 0 } else { observed.unwrap_or(0) }
}

pub struct WinitBackend {
    graphics: WinitGraphicsBackend<GlesRenderer>,
    damage_tracker: OutputDamageTracker,
    drawable: bool,
    frame_clock: FrameScheduler,
    frame_timer: Option<RegistrationToken>,
}

impl WinitBackend {
    pub fn renderer(&mut self) -> &mut GlesRenderer {
        self.graphics.renderer()
    }

    pub fn schedule_redraw(&mut self, handle: &LoopHandle<'static, State>) {
        if !self.drawable {
            return;
        }
        let Some(delay) = self.frame_clock.request_at(Instant::now()) else {
            return;
        };
        if delay.is_zero() {
            self.graphics.window().request_redraw();
            return;
        }
        // Winit's default EGL context has vsync disabled. A host redraw is a
        // wakeup, not a frame clock: callback-only clients otherwise spin.
        match handle.insert_source(Timer::from_duration(delay), |_, _, state| {
            if let Backend::Winit(backend) = &mut state.backend {
                backend.frame_timer = None;
                if backend.drawable && state.needs_redraw {
                    backend.graphics.window().request_redraw();
                } else {
                    backend.frame_clock.cancel();
                }
            }
            TimeoutAction::Drop
        }) {
            Ok(token) => self.frame_timer = Some(token),
            Err(err) => {
                self.frame_clock.cancel();
                warn!(%err, "cannot schedule nested frame");
            }
        }
    }

    fn cancel_redraw(&mut self, handle: &LoopHandle<'static, State>) {
        if let Some(token) = self.frame_timer.take() {
            handle.remove(token);
        }
        self.frame_clock.cancel();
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

    pub fn render(&mut self, scene: &render::Scene<'_>, pending_lock: bool) -> Result<Option<RenderElementStates>, String> {
        let result = self.render_inner(scene, pending_lock);
        if result.is_err() {
            // The damage tracker has already advanced when a swap fails.
            // Its buffer history cannot describe the host's actual buffers.
            self.damage_tracker = OutputDamageTracker::from_output(scene.output);
        }
        result
    }

    fn render_inner(&mut self, scene: &render::Scene<'_>, pending_lock: bool) -> Result<Option<RenderElementStates>, String> {
        let size = scene.output.current_mode().ok_or("output has no mode")?.size;
        if !drawable_size(size, scene.output.current_scale().fractional_scale()) {
            return Ok(None);
        }
        // Smithay 0.7's Bind only constructs a target; Renderer::render makes
        // its EGL surface current. An empty frame establishes that binding
        // before the age query, including after a resize, screenshot or DMA
        // import changed the current context. It does not change any pixels
        // or swap buffers, and uses no raw EGL/unsafe context operations.
        {
            let (renderer, mut framebuffer) = self.graphics.bind().map_err(|err| err.to_string())?;
            let _binding_sync = renderer.render(&mut framebuffer, size, Transform::Normal)
                .and_then(Frame::finish).map_err(|err| err.to_string())?;
        }
        // A pending lock needs a new protected submission even if the
        // previous output was black. Unknown age safely repaints everything.
        let age = frame_buffer_age(pending_lock, self.graphics.buffer_age());
        trace!(buffer_age = age, pending_lock, "nested buffer age");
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
            frame_clock: FrameScheduler::new(REFRESH_MILLIHERTZ).ok_or("invalid nested refresh rate")?,
            frame_timer: None,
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
    state.advertise_drm_syncobj(render_node.ok().flatten());

    let mut host_pressed_keys = Vec::new();
    let mut host_pressed_buttons = Vec::new();
    handle
        .insert_source(event_loop, move |event, _, state| match event {
            WinitEvent::Resized { size, scale_factor } => {
                // Host absolute coordinates use the current output scale.
                // Do not turn a resize/scale change into a relative delta.
                state.pointer_constraint_state.last_host_position = None;
                let Backend::Winit(backend) = &mut state.backend else {
                    return;
                };
                let was_drawable = backend.drawable;
                backend.cancel_redraw(&state.loop_handle);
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
                // Size/scale and recovery may invalidate every host buffer,
                // even when EGL reports a nonzero age for the new surface.
                backend.damage_tracker = OutputDamageTracker::from_output(&state.output);
                let mode = Mode {
                    size,
                    refresh: REFRESH_MILLIHERTZ,
                };
                let scale = Scale::Fractional(scale_factor);
                if state.output.current_mode() != Some(mode)
                    || state.output.current_scale().fractional_scale() != scale_factor
                {
                    state.cancel_window_grabs_for_output(&state.output.clone());
                }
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
                if let Backend::Winit(backend) = &mut state.backend {
                    backend.cancel_redraw(&state.loop_handle);
                    if !backend.drawable {
                        return;
                    }
                    backend.frame_clock.started_at(Instant::now());
                    state.render_frame();
                }
            }
            WinitEvent::CloseRequested => {
                info!("nested window closed");
                state.handle_output_removed(&state.output.clone());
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
            Backend::Headless(backend) => backend.import_dmabuf(&dmabuf)
                && self.extra_outputs.iter_mut().filter(|extra| extra.backend.is_gles())
                    .all(|extra| extra.backend.import_dmabuf(&dmabuf)),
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

    #[test]
    fn touch_mapping_preserves_motion_outside_the_host_window() {
        let output = Rectangle::new((-800, -300).into(), (800, 600).into());
        assert_eq!(touch_location((-200.0, -100.0).into(), (1600, 1200), output), Some((-900.0, -350.0).into()));
        assert_eq!(touch_location((1800.0, 1300.0).into(), (1600, 1200), output), Some((100.0, 350.0).into()));
    }

    #[test]
    fn nested_buffer_age_reuses_pixels_and_repaints_unknown_or_locked_frames() {
        use smithay::{
            backend::{allocator::Fourcc, renderer::{
                damage::OutputDamageTracker,
                element::{solid::SolidColorRenderElement, Id, Kind},
                pixman::PixmanRenderer, utils::CommitCounter,
                Bind, Color32F, ExportMem, Offscreen,
            }},
            reexports::pixman::Image,
            utils::{Physical, Rectangle, Size, Transform},
        };
        let mut renderer = PixmanRenderer::new().unwrap();
        let size: Size<i32, Physical> = (64, 64).into();
        let mut a: Image<'static, 'static> = renderer.create_buffer(Fourcc::Abgr8888,
            size.to_logical(1).to_buffer(1, Transform::Normal)).unwrap();
        let mut b: Image<'static, 'static> = renderer.create_buffer(Fourcc::Abgr8888,
            size.to_logical(1).to_buffer(1, Transform::Normal)).unwrap();
        let mut tracker = OutputDamageTracker::new(size, 1.0, Transform::Normal);
        let id = Id::new();
        let tile = |x| vec![SolidColorRenderElement::new(id.clone(),
            Rectangle::new((x, 4).into(), (8, 8).into()), CommitCounter::default(),
            Color32F::new(0.0, 0.0, 0.0, 1.0), Kind::Unspecified)];
        let white = Color32F::new(1.0, 1.0, 1.0, 1.0);
        let first = tile(4);
        // Both swapchain buffers initially contain the same scene.
        for target in [&mut a, &mut b] {
            let mut fb = renderer.bind(target).unwrap();
            assert!(tracker.render_output(&mut renderer, &mut fb,
                super::frame_buffer_age(false, None), &first, white).unwrap().damage.is_some());
        }
        let moved = tile(20);
        {
            let mut fb = renderer.bind(&mut a).unwrap();
            let result = tracker.render_output(&mut renderer, &mut fb,
                super::frame_buffer_age(false, Some(2)), &moved, white).unwrap();
            let pixels: i32 = result.damage.unwrap().iter().map(|r| r.size.w * r.size.h).sum();
            assert!(pixels < 64 * 64, "known age must preserve unchanged pixels");
            let mapping = renderer.copy_framebuffer(&fb,
                Rectangle::from_size(size.to_logical(1).to_buffer(1, Transform::Normal)), Fourcc::Abgr8888).unwrap();
            let rgba = renderer.map_texture(&mapping).unwrap();
            assert_eq!(&rgba[(6 * 64 + 6) * 4..(6 * 64 + 6) * 4 + 4], &[255, 255, 255, 255]);
            assert_eq!(&rgba[(6 * 64 + 22) * 4..(6 * 64 + 22) * 4 + 4], &[0, 0, 0, 255]);
        }
        // The second old buffer must receive the previous frame's damage,
        // even though there is no new surface damage in this frame.
        {
            let mut fb = renderer.bind(&mut b).unwrap();
            assert!(tracker.render_output(&mut renderer, &mut fb,
                super::frame_buffer_age(false, Some(2)), &moved, white).unwrap().damage.is_some());
        }
        let mut fb = renderer.bind(&mut b).unwrap();
        assert!(tracker.render_output(&mut renderer, &mut fb,
            super::frame_buffer_age(false, Some(1)), &moved, white).unwrap().damage.is_none());
        assert!(tracker.render_output(&mut renderer, &mut fb,
            super::frame_buffer_age(true, Some(1)), &moved, white).unwrap().damage.is_some());
        assert!(tracker.render_output(&mut renderer, &mut fb,
            super::frame_buffer_age(false, None), &moved, white).unwrap().damage.is_some());
    }
}
