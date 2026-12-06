// SPDX-License-Identifier: GPL-3.0-or-later
//! Output/input backends.
//!
//! Stage 0 has two: `winit` (a nested window inside an existing Wayland or X11
//! session, GLES rendering) and `headless` (no window, pixman rendering, for
//! automated tests). Stage 1 adds a `Udev` variant (DRM/KMS outputs, libinput,
//! libseat session) next to these; the rest of the compositor only talks to
//! the methods on [`Backend`] and to [`State::render_frame`].

pub mod headless;
pub mod winit;

use std::{path::Path, time::Duration};

use smithay::{
    backend::renderer::{element::RenderElementStates, gles::GlesRenderbuffer},
    input::pointer::{CursorImageStatus, CursorImageSurfaceData},
    reexports::{
        calloop::LoopHandle,
        pixman::Image, wayland_protocols::wp::presentation_time::server::wp_presentation_feedback,
        wayland_server::protocol::wl_surface::WlSurface,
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
            Self::Winit(backend) => backend.schedule_redraw(),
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
    ($state:expr, $fullscreen:expr, $cursor:expr) => {
        Scene {
            output: &$state.output,
            space: &$state.space,
            windows: $state.stack.visible_bottom_to_top().collect(),
            fullscreen: $fullscreen,
            lock: $state
                .lock
                .is_locked()
                .then_some($state.lock_surface.as_ref()),
            cursor: $cursor,
            dnd_icon: None,
            snap_preview: $state.snap_preview_rect().map(|rect| (rect, &$state.snap_preview_paint)),
        }
    };
}

impl State {
    fn cursor_surface(&self) -> Option<(WlSurface, Point<i32, Logical>)> {
        let CursorImageStatus::Surface(surface) = &self.cursor_status else {
            return None;
        };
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
        self.needs_redraw = false;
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
                Backend::Winit(backend) => backend.render(&scene),
                Backend::Headless(backend) => backend.render(&scene, pending_lock),
            }
        };
        let time = Duration::from(self.clock.now());
        let presented = match result {
            Ok(Some(states)) => {
                self.after_render(&states, time);
                true
            }
            Ok(None) => false,
            Err(err) => {
                warn!(%err, "rendering failed");
                // Damage history may already have advanced before a failed
                // submission. Retry with a fresh tracker, not stale contents.
                match &mut self.backend {
                    Backend::Winit(backend) => backend.reset_damage(&self.output),
                    Backend::Headless(backend) => backend.reset_damage(&self.output),
                }
                self.needs_redraw = true;
                false
            }
        };

        // Frame callbacks are due even when nothing was damaged, otherwise
        // clients waiting for one would stall.
        let mut callback_scene = scene!(
            self,
            fullscreen.as_ref(),
            cursor.as_ref().map(|(surface, pos)| (surface, *pos))
        );
        callback_scene.dnd_icon = self.dnd_icon.as_ref().map(|icon| (icon, pointer_location));
        render::send_frames(&callback_scene, time);

        // ext-session-lock: `locked` may only be sent once nothing but the
        // lock screen is on screen, which is the case after this frame.
        if pending_lock && !presented {
            // Do not promise that private content is obscured until the
            // backend has actually rendered/submitted a protected frame.
            self.needs_redraw = true;
        }
        if pending_lock && presented {
            if let LockState::Pending(locker) = std::mem::replace(&mut self.lock, LockState::Locked) {
                locker.lock();
                info!("session locked");
            }
        }
    }

    fn after_render(&self, states: &RenderElementStates, time: Duration) {
        let cursor = self.cursor_surface();
        let fullscreen = self.top_fullscreen_window();
        let pointer_location = self
            .seat
            .get_pointer()
            .map(|pointer| pointer.current_location().to_i32_round())
            .unwrap_or_default();
        let mut scene = scene!(
            self,
            fullscreen.as_ref(),
            cursor.as_ref().map(|(surface, pos)| (surface, *pos))
        );
        scene.dnd_icon = self.dnd_icon.as_ref().map(|icon| (icon, pointer_location));
        render::update_primary_outputs(&scene, states);
        let mut feedback = render::take_presentation_feedback(&scene, states);
        let refresh = self
            .output
            .current_mode()
            .and_then(|mode| u64::try_from(mode.refresh).ok())
            .filter(|millihertz| *millihertz > 0)
            .map(|millihertz| Refresh::fixed(Duration::from_nanos(1_000_000_000_000 / millihertz)))
            .unwrap_or(Refresh::Unknown);
        feedback.presented::<_, Monotonic>(time, refresh, 0, wp_presentation_feedback::Kind::empty());
    }

    /// Writes the composited output to `path` as PNG.
    pub fn take_screenshot(&mut self, path: &Path) {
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
