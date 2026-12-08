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
    desktop::utils::send_frames_surface_tree,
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
    backend::frame_clock,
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
    ($state:expr, $fullscreen:expr, $cursor:expr) => {{
        let assist = $state.snap_assist_scene();
        let target = assist.map(|(_, target, _)| target).or_else(|| $state.snap_preview_rect());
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

        let result = {
            let mut scene = scene!(
                self,
                fullscreen.as_ref(),
                cursor.as_ref().map(|(surface, pos)| (surface, *pos))
            );
            scene.dnd_icon = self.dnd_icon.as_ref().map(|icon| (icon, pointer_location));
            match &mut self.backend {
                Backend::Winit(backend) => backend.render(&scene),
                Backend::Headless(backend) => backend.render(&scene),
            }
        };
        let time = Duration::from(self.clock.now());
        let frame_succeeded = result.is_ok();
        match result {
            Ok(Some(states)) => self.after_render(&states, time),
            Ok(None) => {}
            Err(err) => {
                warn!(%err, "rendering failed");
                // A transient EGL/pixman failure must not strand the desktop
                // until an unrelated input or client commit triggers a redraw.
                // Headless retries are frame-clock paced; nested retries are
                // driven by the host's redraw event. Keep lock acknowledgement
                // gated on a successful frame.
                self.needs_redraw = true;
            }
        }

        // Request another backend-paced frame only until the animation ends.
        self.needs_redraw |= animation_pending;

        // Frame callbacks are due even when nothing was damaged, otherwise
        // clients waiting for one would stall.
        render::send_frames(&scene!(self, None, None), time);
        if let Some((surface, _)) = &cursor {
            send_frames_surface_tree(surface, &self.output, time, None, |_, _| None);
        }

        // ext-session-lock: `locked` may only be sent once nothing but the
        // lock screen is on screen, which is the case after this frame.
        if frame_succeeded && matches!(self.lock, LockState::Pending(_)) {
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

    fn after_render(&self, states: &RenderElementStates, time: Duration) {
        let scene = scene!(self, None, None);
        render::update_primary_outputs(&scene, states);
        let mut feedback = render::take_presentation_feedback(&scene, states);
        let refresh = self
            .output
            .current_mode()
            .and_then(|mode| frame_clock::FrameClock::interval_for(mode.refresh))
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
