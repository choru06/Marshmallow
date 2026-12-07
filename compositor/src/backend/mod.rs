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
    backend::renderer::gles::GlesRenderbuffer,
    desktop::utils::OutputPresentationFeedback,
    input::pointer::{CursorImageStatus, CursorImageSurfaceData},
    reexports::{
        wayland_protocols::wp::presentation_time::server::wp_presentation_feedback,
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

/// A submission owns its feedback until its matching kernel completion.
/// Drop (including shutdown/failure) explicitly discards unpresented feedback.
pub(super) struct PendingPresentation {
    feedback: OutputPresentationFeedback,
    lock_epoch: Option<u64>,
}

impl Drop for PendingPresentation {
    fn drop(&mut self) {
        self.feedback.discarded();
    }
}

fn confirms_lock(submitted: Option<u64>, current: u64) -> bool {
    submitted == Some(current)
}

pub enum Backend {
    Winit(winit::WinitBackend),
    Headless(headless::HeadlessBackend),
}

impl Backend {
    pub fn is_native_output(&self) -> bool {
        matches!(self, Self::Headless(backend) if backend.is_native())
    }

    pub fn seat_name(&self) -> &'static str {
        match self {
            Self::Winit(_) => "winit",
            Self::Headless(backend) if backend.is_native() => "native-kms",
            Self::Headless(backend) if backend.is_leased() => "drm-lease",
            Self::Headless(backend) if backend.is_kms() => "vkms",
            Self::Headless(backend) if backend.is_gles() => "headless-gles",
            Self::Headless(_) => "headless",
        }
    }

    /// Asks the backend to call [`State::render_frame`] soon.
    pub fn schedule_redraw(&mut self) {
        match self {
            Self::Winit(backend) => backend.schedule_redraw(),
            // Headless timers are scheduled from the main dispatch callback.
            Self::Headless(_) => {}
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
            native_cursor: if $state.backend.is_native_output() && matches!($state.cursor_status, CursorImageStatus::Named(_)) {
                $state.seat.get_pointer().map(|pointer| (pointer.current_location().to_i32_round(), &$state.native_cursor_paint))
            } else { None },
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
        if matches!(&self.backend, Backend::Headless(backend) if backend.busy() || backend.failed() || backend.is_suspended()) {
            // Keep dirty state while the kernel owns both scanout buffers.
            return;
        }
        self.fanout_redraw();
        self.primary_dirty = false;
        let cursor = self.cursor_surface();
        let fullscreen = self.top_fullscreen_window();
        let pointer_location = self
            .seat
            .get_pointer()
            .map(|pointer| pointer.current_location().to_i32_round())
            .unwrap_or_default();

        let pending_lock = matches!(self.lock, LockState::Pending(_)) && self.primary_lock_epoch != Some(self.lock_epoch);
        let lock_epoch = pending_lock.then_some(self.lock_epoch);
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
                let mut scene = scene!(
                    self,
                    fullscreen.as_ref(),
                    cursor.as_ref().map(|(surface, pos)| (surface, *pos))
                );
                scene.dnd_icon = self.dnd_icon.as_ref().map(|icon| (icon, pointer_location));
                render::update_primary_outputs(&scene, &states);
                let feedback = render::take_presentation_feedback(&scene, &states);
                let refresh = self.presentation_refresh();
                if let Backend::Headless(backend) = &mut self.backend {
                    if backend.is_kms() {
                        // Snapshot the feedback for this buffer now, not from
                        // whatever commits arrive before the page flip.
                        backend.pending_presentation = Some(PendingPresentation { feedback, lock_epoch });
                        false
                    } else {
                        let mut feedback = feedback;
                        feedback.presented::<_, Monotonic>(time, refresh, 0, wp_presentation_feedback::Kind::empty());
                        true
                    }
                } else {
                    let mut feedback = feedback;
                    feedback.presented::<_, Monotonic>(time, refresh, 0, wp_presentation_feedback::Kind::empty());
                    true
                }
            }
            Ok(None) => false,
            Err(err) => {
                warn!(%err, "rendering failed");
                if matches!(&self.backend, Backend::Headless(backend) if backend.is_kms()) {
                    self.fail_kms(&err);
                    return;
                }
                match &mut self.backend {
                    Backend::Winit(backend) => backend.reset_damage(&self.output),
                    Backend::Headless(backend) => backend.reset_damage(&self.output),
                }
                self.primary_dirty = true;
                false
            }
        };

        // Frame callbacks are pacing hints, not proof of presentation. Send
        // them for this submission (or undamaged commit), not later commits.
        let mut callback_scene = scene!(
            self,
            fullscreen.as_ref(),
            cursor.as_ref().map(|(surface, pos)| (surface, *pos))
        );
        callback_scene.dnd_icon = self.dnd_icon.as_ref().map(|icon| (icon, pointer_location));
        render::send_frames(&callback_scene, time);

        let queued = matches!(&self.backend, Backend::Headless(backend) if backend.busy());
        if pending_lock && !presented && !queued {
            self.primary_dirty = true;
        }
        if presented {
            self.confirm_lock(lock_epoch);
        }
    }

    fn presentation_refresh(&self) -> Refresh {
        self.output.current_mode()
            .and_then(|mode| u64::try_from(mode.refresh).ok())
            .filter(|millihertz| *millihertz > 0)
            .map(|millihertz| Refresh::fixed(Duration::from_nanos(1_000_000_000_000 / millihertz)))
            .unwrap_or(Refresh::Unknown)
    }

    fn confirm_lock(&mut self, epoch: Option<u64>) {
        if confirms_lock(epoch, self.lock_epoch) {
            self.primary_lock_epoch = epoch;
        }
        self.finish_multi_lock();
    }

    fn finish_multi_lock(&mut self) {
        if self.primary_lock_epoch == Some(self.lock_epoch)
            && self.extra_outputs.iter().all(|extra| extra.lock_epoch == Some(self.lock_epoch))
            && matches!(self.lock, LockState::Pending(_)) {
            if let LockState::Pending(locker) = std::mem::replace(&mut self.lock, LockState::Locked) {
                locker.lock();
                info!("session locked");
            }
        }
    }

    pub(super) fn fail_kms(&mut self, error: &str) {
        warn!(%error, "KMS scanout failed");
        if let Backend::Headless(backend) = &mut self.backend {
            backend.mark_failed();
        }
        for extra in &mut self.extra_outputs { extra.backend.mark_failed(); }
        self.loop_signal.stop();
    }

    pub(super) fn handle_kms_event(&mut self) {
        if self.extra_outputs.iter().any(|extra| extra.backend.is_kms()) {
            self.handle_multi_kms_events();
            return;
        }
        let result = match &mut self.backend {
            Backend::Headless(backend) if !backend.failed() && !backend.is_suspended() => backend.receive_completion()
                .map(|completion| completion.map(|completion| (completion, backend.pending_presentation.take()))),
            _ => return,
        };
        match result {
            Ok(Some((completion, Some(mut pending)))) => {
                let time = completion.monotonic_time.unwrap_or_else(|| Duration::from(self.clock.now()));
                // Do not claim HW_CLOCK or HW_COMPLETION without explicit driver guarantees.
                pending.feedback.presented::<_, Monotonic>(
                    time, self.presentation_refresh(), completion.sequence, wp_presentation_feedback::Kind::Vsync,
                );
                self.confirm_lock(pending.lock_epoch);
                if self.primary_dirty || self.needs_redraw {
                    self.render_frame();
                }
            }
            Ok(Some((_, None))) => self.fail_kms("completion without submitted presentation"),
            Ok(None) => {}
            Err(err) => self.fail_kms(&err),
        }
    }

    /// Shared fd, one reader. A CRTC can only complete its own pending
    /// framebuffer and presentation snapshot. No other output's dirty bit,
    /// refresh metadata or lock epoch is changed by that completion.
    fn handle_multi_kms_events(&mut self) {
        let events = match &self.backend {
            Backend::Headless(backend) => backend.read_flip_events(),
            _ => return,
        };
        let events = match events {
            Ok(events) => events,
            Err(err) => { self.fail_kms(&err); return; }
        };
        for event in events {
            let primary = matches!(&self.backend, Backend::Headless(backend) if backend.matches_crtc(&event));
            let result = if primary {
                let Backend::Headless(backend) = &mut self.backend else { return };
                backend.complete_event(&event).map(|completion| completion.map(|completion| (completion, backend.pending_presentation.take())))
            } else {
                let Some(extra) = self.extra_outputs.iter_mut().find(|extra| extra.backend.matches_crtc(&event)) else { continue };
                extra.backend.complete_event(&event).map(|completion| completion.map(|completion| (completion, extra.backend.pending_presentation.take())))
            };
            match result {
                Ok(Some((completion, Some(mut pending)))) => {
                    let time = completion.monotonic_time.unwrap_or_else(|| Duration::from(self.clock.now()));
                    let refresh = if primary { self.presentation_refresh() } else {
                        let Some(extra) = self.extra_outputs.iter().find(|extra| extra.backend.matches_crtc(&event)) else { continue };
                        extra.output.current_mode().map(|mode| Refresh::fixed(Duration::from_nanos(1_000_000_000_000 / mode.refresh as u64))).unwrap_or(Refresh::Unknown)
                    };
                    pending.feedback.presented::<_, Monotonic>(time, refresh, completion.sequence, wp_presentation_feedback::Kind::Vsync);
                    if primary {
                        self.confirm_lock(pending.lock_epoch);
                    } else if confirms_lock(pending.lock_epoch, self.lock_epoch) {
                        if let Some(extra) = self.extra_outputs.iter_mut().find(|extra| extra.backend.matches_crtc(&event)) {
                            extra.lock_epoch = pending.lock_epoch;
                        }
                        self.finish_multi_lock();
                    }
                }
                Ok(Some((_, None))) => { self.fail_kms("completion without submitted presentation"); return; }
                Ok(None) => {}
                Err(err) => { self.fail_kms(&err); return; }
            }
        }
        // The main dispatch callback schedules only ready dirty outputs.
        // Do not immediately submit another flip from this event callback.
    }

    /// Drive a secondary output on its own refresh timer. Do not consume
    /// the primary's dirty bit or use another output's frame timestamps.
    pub fn render_virtual(&mut self, index: usize) {
        let cursor = self.cursor_surface();
        let pointer_location = self.seat.get_pointer().map(|p| p.current_location().to_i32_round()).unwrap_or_default();
        let locked = self.lock.is_locked();
        let pending = matches!(self.lock, LockState::Pending(_));
        let epoch = self.lock_epoch;
        let time = Duration::from(self.clock.now());
        let Some(extra) = self.extra_outputs.get_mut(index) else { return };
        if extra.backend.busy() || extra.backend.failed() || (!extra.dirty && !(pending && extra.lock_epoch != Some(epoch))) { return; }
        extra.dirty = false;
        let scene = Scene {
            output: &extra.output,
            space: &self.space,
            windows: self.stack.visible_bottom_to_top().collect(),
            fullscreen: None, // fullscreen policy remains primary-only
            lock: locked.then_some(extra.lock_surface.as_ref()),
            cursor: cursor.as_ref().map(|(surface, pos)| (surface, *pos)),
            native_cursor: if extra.backend.is_native() && matches!(self.cursor_status, CursorImageStatus::Named(_)) {
                Some((pointer_location, &self.native_cursor_paint))
            } else { None },
            dnd_icon: self.dnd_icon.as_ref().map(|icon| (icon, pointer_location)),
            snap_preview: None,
        };
        match extra.backend.render(&scene, pending && extra.lock_epoch != Some(epoch)) {
            Ok(Some(states)) => {
                render::update_primary_outputs(&scene, &states);
                let mut feedback = render::take_presentation_feedback(&scene, &states);
                if extra.backend.is_kms() {
                    extra.backend.pending_presentation = Some(PendingPresentation { feedback, lock_epoch: pending.then_some(epoch) });
                } else {
                    let refresh = extra.output.current_mode().map(|mode| Refresh::fixed(Duration::from_nanos(1_000_000_000_000 / mode.refresh as u64))).unwrap_or(Refresh::Unknown);
                    feedback.presented::<_, Monotonic>(time, refresh, 0, wp_presentation_feedback::Kind::empty());
                    if pending { extra.lock_epoch = Some(epoch); }
                }
            }
            Ok(None) => {
                // A pending lock requires an actually rendered protected
                // frame. Keep the retry local to this output.
                if pending && extra.lock_epoch != Some(epoch) { extra.dirty = true; }
            }
            Err(err) => {
                warn!(%err, "virtual output rendering failed");
                // Never confirm a lock while an output might retain old content.
                self.fail_kms(&err);
                return;
            }
        }
        render::send_frames(&scene, time);
        self.finish_multi_lock();
    }

    pub fn capture_virtual(&mut self, index: usize, path: &Path) {
        let cursor = self.cursor_surface();
        let Some(extra) = self.extra_outputs.get_mut(index) else { return };
        let scene = Scene {
            output: &extra.output,
            space: &self.space,
            windows: self.stack.visible_bottom_to_top().collect(),
            fullscreen: None,
            lock: self.lock.is_locked().then_some(extra.lock_surface.as_ref()),
            cursor: cursor.as_ref().map(|(surface, pos)| (surface, *pos)),
            native_cursor: if extra.backend.is_native() && matches!(self.cursor_status, CursorImageStatus::Named(_)) {
                self.seat.get_pointer().map(|pointer| (pointer.current_location().to_i32_round(), &self.native_cursor_paint))
            } else { None },
            dnd_icon: None,
            snap_preview: None,
        };
        match extra.backend.capture(&scene, path) {
            Ok(size) => info!(path = %path.display(), width = size.w, height = size.h, "virtual screenshot written"),
            Err(err) => warn!(%err, "virtual screenshot failed"),
        }
    }

    /// Writes the composited output to `path` as PNG.
    pub fn take_screenshot(&mut self, path: &Path) {
        if matches!(&self.backend, Backend::Headless(backend) if backend.is_suspended()) {
            warn!("screenshot skipped while native session is inactive");
            return;
        }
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
            Backend::Headless(backend) => backend.capture(&scene, path),
        };
        match result {
            Ok(size) => info!(path = %path.display(), width = size.w, height = size.h, "screenshot written"),
            Err(err) => warn!(%err, path = %path.display(), "screenshot failed"),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::confirms_lock;

    #[test]
    fn stale_or_unprotected_flip_cannot_confirm_a_new_lock() {
        assert!(confirms_lock(Some(8), 8));
        assert!(!confirms_lock(Some(7), 8));
        assert!(!confirms_lock(None, 8));
        assert!(!confirms_lock(Some(8), 9));
    }
}
