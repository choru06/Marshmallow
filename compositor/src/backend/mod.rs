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

use std::{fs, path::{Path, PathBuf}, thread, time::Duration};

use smithay::{
    backend::renderer::{element::RenderElementStates, gles::GlesRenderbuffer},
    desktop::utils::send_frames_surface_tree,
    input::pointer::{CursorImageStatus, CursorImageSurfaceData},
    reexports::{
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

/// Session-local recording buffers; only the active backend populates one.
#[derive(Default)]
pub struct RecordingCapture {
    winit: Option<render::CaptureTarget<GlesRenderbuffer>>,
    headless: Option<render::CaptureTarget<Image<'static, 'static>>>,
}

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
    pub fn schedule_redraw(&mut self) {
        match self {
            Self::Winit(backend) => backend.schedule_redraw(),
            // The headless frame timer polls `State::needs_redraw`.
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
        match result {
            Ok(Some(states)) => self.after_render(&states, time),
            Ok(None) => {}
            Err(err) => warn!(%err, "rendering failed"),
        }

        // Frame callbacks are due even when nothing was damaged, otherwise
        // clients waiting for one would stall.
        render::send_frames(&scene!(self, None, None), time);
        if let Some((surface, _)) = &cursor {
            send_frames_surface_tree(surface, &self.output, time, None, |_, _| None);
        }

        // ext-session-lock: `locked` may only be sent once nothing but the
        // lock screen is on screen, which is the case after this frame.
        if matches!(self.lock, LockState::Pending(_)) {
            if let LockState::Pending(locker) = std::mem::replace(&mut self.lock, LockState::Locked) {
                locker.lock();
                info!("session locked");
            }
        }
    }

    fn after_render(&self, states: &RenderElementStates, time: Duration) {
        let scene = scene!(self, None, None);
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

    /// Read one bounded frame without performing file I/O or compression.
    fn capture_frame(&mut self, include_cursor: bool) -> Result<render::CapturedFrame, render::ScreenshotError> {
        if self.lock.is_locked() {
            return Err(render::ScreenshotError::Render("capture is disabled while locking or locked".into()));
        }
        let cursor = if include_cursor { self.cursor_surface() } else { None };
        let fullscreen = self.top_fullscreen_window();
        let scene = scene!(
            self,
            fullscreen.as_ref(),
            cursor.as_ref().map(|(surface, pos)| (surface, *pos))
        );
        match &mut self.backend {
            Backend::Winit(backend) => {
                render::capture_rgba::<_, GlesRenderbuffer>(backend.renderer(), &scene)
            }
            Backend::Headless(backend) => {
                render::capture_rgba::<_, Image<'static, 'static>>(backend.renderer(), &scene)
            }
        }
    }

    fn capture_recording_frame(&mut self) -> Result<Option<render::CapturedFrame>, render::ScreenshotError> {
        if self.lock.is_locked() {
            self.clear_recording_capture();
            return Err(render::ScreenshotError::Render("capture is disabled while locking or locked".into()));
        }
        let fullscreen = self.top_fullscreen_window();
        let scene = scene!(self, fullscreen.as_ref(), None);
        match &mut self.backend {
            Backend::Winit(backend) => render::capture_rgba_cached(
                backend.renderer(), &scene, &mut self.recording_capture.winit),
            Backend::Headless(backend) => render::capture_rgba_cached(
                backend.renderer(), &scene, &mut self.recording_capture.headless),
        }
    }

    pub fn clear_recording_capture(&mut self) {
        self.recording_capture = RecordingCapture::default();
    }

    /// Explicit startup screenshot used by headless tests and development.
    pub fn take_screenshot(&mut self, path: &Path) {
        match self.capture_frame(true).and_then(|frame| {
            frame.save_png(path)?;
            Ok(frame.size)
        }) {
            Ok(size) => info!(path = %path.display(), width = size.w, height = size.h, "screenshot written"),
            Err(err) => warn!(%err, path = %path.display(), "screenshot failed"),
        }
    }

    fn recording_geometry(&self) -> Option<crate::recording::Geometry> {
        let mode = self.output.current_mode()?;
        Some(crate::recording::Geometry {
            width: mode.size.w,
            height: mode.size.h,
            scale: self.output.current_scale().fractional_scale(),
        })
    }

    pub fn begin_recording(&mut self, path: &Path, seconds: u32, lease: crate::recording_lease::RecordingLease) -> std::io::Result<()> {
        if self.lock.is_locked() || self.recording.is_some() {
            return Err(std::io::Error::other("recording is unavailable"));
        }
        let geometry = self.recording_geometry()
            .ok_or_else(|| std::io::Error::other("output mode unavailable"))?;
        self.clear_recording_capture();
        self.recording = Some(crate::recording::Recording::start(path, geometry, seconds, lease)?);
        Ok(())
    }

    // The timer exists only for an explicitly started recording. Check the
    // lease before every readback and again before publishing the worker result.
    pub fn tick_recording(&mut self, before_publish: impl FnOnce() -> bool) -> Option<std::io::Result<PathBuf>> {
        let mut recording = self.recording.take()?;
        if self.lock.is_locked() {
            recording.abort();
        }
        if let Some(slot) = recording.next_slot(std::time::Instant::now(), self.recording_geometry()) {
            match self.capture_recording_frame() {
                Ok(Some(frame)) => recording.submit(slot, frame),
                Ok(None) => recording.submit_unchanged(slot),
                Err(err) => {
                    warn!(%err, "recording capture failed");
                    recording.abort();
                }
            }
        }
        if !recording.active() || recording.stopping() {
            self.clear_recording_capture();
        }
        if recording.completion_ready() && !before_publish() {
            recording.abort();
        }
        if let Some(result) = recording.complete() {
            self.clear_recording_capture();
            match &result {
                Ok(path) => info!(path = %path.display(), captured = recording.captured, unchanged = recording.unchanged, "recording saved"),
                Err(err) => warn!(%err, "recording discarded"),
            }
            Some(result)
        } else {
            self.recording = Some(recording);
            None
        }
    }

    /// Native Print Screen: one in-flight job, no external capture client.
    pub fn take_user_screenshot(&mut self) {
        if self.lock.is_locked() || self.recording.is_some() {
            return;
        }
        if self.screenshot_job.as_ref().is_some_and(|job| !job.is_finished()) {
            return;
        }
        if let Some(job) = self.screenshot_job.take() {
            if job.join().is_err() {
                warn!("screenshot worker terminated unexpectedly");
            }
        }
        let folder = std::env::var_os("MARSHMALLOW_SCREENSHOT_DIR").map(PathBuf::from)
            .or_else(|| std::env::var_os("HOME").map(|home| PathBuf::from(home).join("Pictures/Screenshots")));
        let Some(folder) = folder.filter(|folder| folder.is_absolute()) else {
            warn!("no absolute screenshot directory");
            return;
        };
        let frame = match self.capture_frame(false) {
            Ok(frame) => frame,
            Err(err) => {
                warn!(%err, "screenshot failed");
                return;
            }
        };
        let filename = format!("marshmallow-native-{}.png", render::capture_id());
        let path = folder.join(&filename);
        let socket = self.socket_name.clone();
        // No renderer, Wayland objects or mutable compositor state cross the
        // thread boundary. Only the owned pixels are sent to the PNG worker.
        match thread::Builder::new().name("screenshot".into()).spawn(move || {
            let result = fs::create_dir_all(&folder)
                .map_err(|err| render::ScreenshotError::Encode(err.to_string()))
                .and_then(|()| frame.save_png(&path));
            match result {
                Ok(()) => {
                    info!(path = %path.display(), "screenshot written");
                    crate::spawn::spawn(&["notify-send".into(), "--".into(), "스크린샷을 저장했습니다".into(), filename], &socket);
                }
                Err(err) => {
                    warn!(%err, "screenshot failed");
                    crate::spawn::spawn(&["notify-send".into(), "--".into(), "스크린샷을 저장하지 못했습니다".into(), "저장 폴더와 공간을 확인하세요.".into()], &socket);
                }
            }
        }) {
            Ok(job) => self.screenshot_job = Some(job),
            Err(err) => warn!(%err, "cannot start screenshot worker"),
        }
    }
}
