// SPDX-License-Identifier: GPL-3.0-or-later
//! Output/input backends.
//!
//! Stage 0 has two: `winit` (a nested window inside an existing Wayland or X11
//! session, GLES rendering) and `headless` (no window, pixman rendering, for
//! automated tests). Stage 1 adds a `Udev` variant (DRM/KMS outputs, libinput,
//! libseat session) next to these; the rest of the compositor only talks to
//! the methods on [`Backend`] and to [`State::render_frame`].

mod frame_clock;
pub mod headless;
pub mod winit;

use std::{path::Path, time::Duration};

use smithay::{
    backend::renderer::{element::RenderElementStates, gles::GlesRenderbuffer},
    input::pointer::{CursorImageStatus, CursorImageSurfaceData},
    reexports::{
        calloop::LoopHandle,
        pixman::Image, wayland_protocols::wp::presentation_time::server::wp_presentation_feedback,
        wayland_server::{protocol::wl_surface::WlSurface, Resource},
    },
    utils::{Logical, Monotonic, Point},
    wayland::{compositor::with_states, presentation::Refresh},
};
use tracing::{info, warn};

use crate::{
    render::{self, Scene},
    state::{LockState, State},
};

pub enum Backend {
    Winit(winit::WinitBackend),
    Headless(headless::HeadlessBackend),
}

impl Backend {
    pub fn seat_name(&self) -> &'static str {
        match self {
            Self::Winit(_) => "winit",
            Self::Headless(_) => "headless",
        }
    }

    /// Asks the backend to call [`State::render_frame`] soon.
    pub fn schedule_redraw(&mut self, handle: &LoopHandle<'static, State>) {
        match self {
            Self::Winit(backend) => backend.schedule_redraw(handle),
            Self::Headless(backend) => backend.schedule_redraw(handle),
        }
    }

    pub fn update_cursor(&mut self, status: &CursorImageStatus) {
        if let Self::Winit(backend) = self {
            backend.update_cursor(status);
        }
    }
}

/// Builds a [`Scene`] from disjoint fields of the state so the backend can be
/// borrowed mutably at the same time.
macro_rules! scene {
    ($state:expr, $fullscreen:expr, $cursor:expr) => {{
        let assist = $state.snap_assist_scene();
        let target = assist.map(|(_, target, _)| target).or_else(|| $state.snap_preview_rect());
        Scene {
            output: &$state.output,
            space: &$state.space,
            windows: $state.stack.visible_bottom_to_top().collect(),
            fullscreen: $fullscreen.map_or_else(Vec::new, |root| $state.stack.visible_transient_tree(root)),
            lock: $state
                .lock
                .is_locked()
                .then_some($state.lock_surface.as_ref()),
            cursor: $cursor,
            named_cursor: if $state.pointer_constrained() && !$state.pointer_locked() {
                match &$state.cursor_status {
                    CursorImageStatus::Named(icon) => $state.seat.get_pointer()
                        .map(|pointer| (*icon, pointer.current_location())),
                    _ => None,
                }
            } else { None },
            cursor_paint: &$state.constraint_cursor_paint,
            dnd_icon: None,
            previews: [
                assist.map(|(source, _, _)| (source, &$state.assist_candidate_paint)),
                target.map(|rect| (rect, &$state.snap_preview_paint)),
            ],
            assist_cards: assist.map_or_else(Vec::new, |(_, _, cards)| cards.to_vec()),
            thumbnail_paint: &$state.assist_thumbnail_paint,
            overview: $state.overview.as_ref().map(|view| (view, &$state.overview_paint)),
            overview_exit: $state.overview_exit.as_ref().map(|exit| (exit, &$state.overview_paint)),
        }
    }};
}

impl State {
    fn cursor_surface(&self) -> Option<(WlSurface, Point<i32, Logical>)> {
        if self.pointer_locked() {
            return None;
        }
        let CursorImageStatus::Surface(surface) = &self.cursor_status else {
            return None;
        };
        if !surface.is_alive() {
            return None;
        }
        let hotspot = with_states(surface, |states| {
            states
                .data_map
                .get::<CursorImageSurfaceData>()
                .and_then(|data| data.lock().ok().map(|attrs| attrs.hotspot))
                .unwrap_or_default()
        });
        let pointer = self.seat.get_pointer()?;
        Some((surface.clone(), pointer.current_location().to_i32_round() - hotspot))
    }

    /// Renders one frame (if anything is damaged) and delivers frame callbacks.
    pub fn render_frame(&mut self) {
        self.validate_overview();
        self.needs_redraw = false;
        let animation_pending = self.advance_overview_animation();
        self.refresh_overview_cursor();
        let cursor = self.cursor_surface();
        let fullscreen = self.top_fullscreen_window();
        let pointer_location = self
            .seat
            .get_pointer()
            .map(|pointer| pointer.current_location().to_i32_round())
            .unwrap_or_default();

        let pending_lock = matches!(self.lock, LockState::Pending(_));
        let result = {
            let mut scene = scene!(
                self,
                fullscreen.as_ref(),
                cursor.as_ref().map(|(surface, pos)| (surface, *pos))
            );
            scene.dnd_icon = self.dnd_icon.as_ref().map(|icon| (icon, pointer_location));
            match &mut self.backend {
                Backend::Winit(backend) => backend.render(&scene, pending_lock),
                Backend::Headless(backend) => backend.render(&scene, pending_lock),
            }
        };
        let time = Duration::from(self.clock.now());
        let frame_rendered = matches!(&result, Ok(Some(_)));
        if let Err(err) = &result {
            warn!(%err, "rendering failed");
            // A transient EGL/pixman failure must not strand the desktop.
            self.needs_redraw = true;
        }
        // A skipped frame also leaves a pending lock unconfirmed. Both
        // backends pace the redraw and use a full repaint for a pending lock.
        self.needs_redraw |= pending_lock && !frame_rendered;

        // Request another backend-paced frame only until the animation ends.
        self.needs_redraw |= animation_pending;

        // Frame callbacks are due even when nothing was damaged, otherwise
        // clients waiting for one would stall.
        {
            // Reconstruct the same scene for both output attribution and callbacks.
            // The mutable backend borrow has ended; no client event interleaves.
            let mut scene = scene!(self, fullscreen.as_ref(),
                cursor.as_ref().map(|(surface, pos)| (surface, *pos)));
            scene.dnd_icon = self.dnd_icon.as_ref().map(|icon| (icon, pointer_location));
            if let Ok(Some(states)) = &result {
                self.after_render(&scene, states, time);
            }
            render::send_frames(&scene, time);
        }

        // ext-session-lock: `locked` may only be sent once nothing but the
        // lock screen is on screen, which is the case after this frame.
        if pending_lock && frame_rendered {
            if let LockState::Pending(locker) = std::mem::replace(&mut self.lock, LockState::Locked) {
                locker.lock();
                info!("session locked");
            }
        }
    }

    /// The output may be completely idle while a hidden client has an
    /// outstanding frame request. Service only those clients without
    /// repainting or changing the active output's animation clock.
    pub fn service_occluded_frames(&self) {
        if self.overview.is_none() && self.overview_exit.is_none() && !self.lock.is_locked() {
            return;
        }
        render::send_occluded_frames(&scene!(self, None, None), Duration::from(self.clock.now()));
    }

    fn after_render(&self, scene: &Scene<'_>, states: &RenderElementStates, time: Duration) {
        // The same submitted scene supplies both attribution and presentation feedback.
        render::update_primary_outputs(scene, states);
        let mut feedback = render::take_presentation_feedback(scene, states);
        let refresh = self
            .output
            .current_mode()
            .and_then(|mode| self::frame_clock::FrameClock::interval_for(mode.refresh))
            .map(Refresh::fixed)
            .unwrap_or(Refresh::Unknown);
        feedback.presented::<_, Monotonic>(time, refresh, 0, wp_presentation_feedback::Kind::empty());
    }

    /// Writes the composited output to `path` as PNG.
    pub fn take_screenshot(&mut self, path: &Path) {
        self.validate_overview();
        let cursor = self.cursor_surface();
        let fullscreen = self.top_fullscreen_window();
        let scene = scene!(
            self,
            fullscreen.as_ref(),
            cursor.as_ref().map(|(surface, pos)| (surface, *pos))
        );
        let result = match &mut self.backend {
            Backend::Winit(backend) => {
                render::capture_png::<_, GlesRenderbuffer>(backend.renderer(), &scene, path)
            }
            Backend::Headless(backend) => {
                render::capture_png::<_, Image<'static, 'static>>(backend.renderer(), &scene, path)
            }
        };
        match result {
            Ok(size) => info!(path = %path.display(), width = size.w, height = size.h, "screenshot written"),
            Err(err) => warn!(%err, path = %path.display(), "screenshot failed"),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_support::TestServer;

    #[test]
    fn session_lock_waits_for_a_rendered_frame() {
        let mut server = TestServer::new();
        let mut locker = server.connect();
        let _lock = locker.data.lock_manager.as_ref().unwrap().lock(&locker.queue.handle(), ());
        server.roundtrip(&mut locker);
        assert!(!locker.data.locked);

        let output = server.state.output.clone();
        let mode = output.current_mode().unwrap();
        output.delete_mode(mode);
        server.state.render_frame();
        server.roundtrip(&mut locker);
        assert!(!locker.data.locked, "a render error leaves the lock pending");
        assert!(server.state.needs_redraw);

        let empty = smithay::output::Mode { size: (0, 0).into(), ..mode };
        output.change_current_state(Some(empty), None, None, None);
        server.state.render_frame();
        server.roundtrip(&mut locker);
        assert!(!locker.data.locked, "a skipped frame leaves the lock pending");
        assert!(server.state.needs_redraw);

        output.change_current_state(Some(mode), None, None, None);
        server.state.render_frame();
        server.roundtrip(&mut locker);
        assert!(locker.data.locked, "a protected frame confirms the lock");
    }

    #[test]
    fn visible_cursor_and_drag_icon_get_frame_callbacks_even_without_new_damage() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let qh = client.queue.handle();
        let compositor = client.data.compositor.as_ref().unwrap();
        let cursor = compositor.create_surface(&qh, ());
        let icon = compositor.create_surface(&qh, ());
        let buffer = server.buffer(&client, 24, 24);
        for (surface, tag) in [(&cursor, 1u32), (&icon, 2u32)] {
            surface.attach(Some(&buffer), 0, 0);
            surface.damage_buffer(0, 0, 24, 24);
            surface.frame(&qh, tag);
            surface.commit();
        }
        server.roundtrip(&mut client);
        let cursor_server = server.surface(&client, &cursor);
        let icon_server = server.surface(&client, &icon);
        // Separate the overlays so neither completely occludes the other.
        with_states(&cursor_server, |states| {
            states.data_map.insert_if_missing_threadsafe(CursorImageSurfaceData::default);
            states.data_map.get::<CursorImageSurfaceData>().unwrap().lock().unwrap().hotspot = (32, 0).into();
        });
        server.pointer_motion((100.0, 100.0).into());
        server.state.cursor_status = CursorImageStatus::Surface(cursor_server);
        server.state.dnd_icon = Some(icon_server);
        server.state.render_frame();
        server.roundtrip(&mut client);
        client.data.overlay_frames.sort_unstable();
        assert_eq!(client.data.overlay_frames, vec![1, 2]);

        client.data.overlay_frames.clear();
        for (surface, tag) in [(&cursor, 3u32), (&icon, 4u32)] {
            surface.frame(&qh, tag);
            surface.commit();
        }
        server.roundtrip(&mut client);
        server.state.render_frame();
        server.roundtrip(&mut client);
        client.data.overlay_frames.sort_unstable();
        assert_eq!(client.data.overlay_frames, vec![3, 4]);

        server.state.lock = LockState::Locked;
        client.data.overlay_frames.clear();
        for (surface, tag) in [(&cursor, 5u32), (&icon, 6u32)] {
            surface.frame(&qh, tag);
            surface.commit();
        }
        server.roundtrip(&mut client);
        server.state.render_frame();
        server.roundtrip(&mut client);
        assert!(client.data.overlay_frames.is_empty());

        // A disappearing pointer surface must not leave a stale render
        // reference or old pixels until an unrelated input arrives.
        server.state.needs_redraw = false;
        cursor.destroy();
        icon.destroy();
        server.roundtrip(&mut client);
        assert!(server.state.dnd_icon.is_none());
        assert!(matches!(server.state.cursor_status, CursorImageStatus::Named(_)));
        assert!(server.state.needs_redraw);
    }
}
