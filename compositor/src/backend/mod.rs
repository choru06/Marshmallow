// SPDX-License-Identifier: GPL-3.0-or-later
//! Output/input backends.
//!
//! Stage 0 has two: `winit` (a nested window inside an existing Wayland or X11
//! session, GLES rendering) and `headless` (no window, pixman rendering, for
//! automated tests). Stage 1 adds a `Udev` variant (DRM/KMS outputs, libinput,
//! libseat session) next to these; the rest of the compositor only talks to
//! the methods on [`Backend`] and to [`State::render_frame`].

mod buffer_age;
mod frame_clock;
mod output_features;
pub mod headless;
pub(crate) mod kms_recovery;
mod primary_output;
pub mod winit;

use std::{fs, path::{Path, PathBuf}, thread, time::Duration};

use smithay::{
    backend::renderer::gles::GlesRenderbuffer,
    desktop::utils::OutputPresentationFeedback,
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
    drm_probe::client_scanout::ClientScanout,
    frame_stats::{FrameMark, Presented},
    render::{self, Scene},
    state::{LockState, State},
};

pub(crate) use primary_output::PrimaryOff;
pub(crate) use output_features::ScanoutFeedback;

/// Session-local recording buffers; only the active backend populates one.
#[derive(Default)]
pub struct RecordingCapture {
    winit: Option<render::CaptureTarget<GlesRenderbuffer>>,
    headless: Option<render::CaptureTarget<Image<'static, 'static>>>,
    headless_gles: Option<render::CaptureTarget<GlesRenderbuffer>>,
}

/// One output's retained screencopy targets; only the backend that renders
/// that output populates one of them.
#[derive(Default)]
pub struct ScreencopyCapture {
    winit: Option<render::screencopy_target::ScreencopyTarget<GlesRenderbuffer>>,
    headless: Option<render::screencopy_target::ScreencopyTarget<Image<'static, 'static>>>,
    headless_gles: Option<render::screencopy_target::ScreencopyTarget<GlesRenderbuffer>>,
}

impl ScreencopyCapture {
    pub fn pixels(&self) -> Option<&render::screencopy_target::ScreencopyPixels> {
        self.winit.as_ref().map(|target| target.pixels())
            .or_else(|| self.headless.as_ref().map(|target| target.pixels()))
            .or_else(|| self.headless_gles.as_ref().map(|target| target.pixels()))
    }
}

/// How a refreshed screencopy target reaches its client.
pub(crate) enum ScreencopyDelivery<'a> {
    /// Read the target back into memory, for SHM buffers.
    ReadBack,
    /// Copy `region` (buffer coordinates of the target) into a client dmabuf.
    Dmabuf {
        dmabuf: &'a mut smithay::backend::allocator::dmabuf::Dmabuf,
        region: smithay::utils::Rectangle<i32, smithay::utils::Buffer>,
    },
}

struct PendingPresentation {
    feedback: OutputPresentationFeedback,
    lock_epoch: Option<u64>,
    /// Render timing of this frame, completed by its page-flip event.
    mark: Option<FrameMark>,
}

impl Drop for PendingPresentation {
    fn drop(&mut self) { self.feedback.discarded(); }
}

/// The output a KMS fault belongs to. Secondary outputs are named rather
/// than indexed because retiring one shifts the indices of the others.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) enum KmsTarget {
    Primary,
    Extra(String),
}

fn confirms_lock(submitted: Option<u64>, current: u64) -> bool {
    submitted == Some(current)
}

/// Use the same interval as the demand clock on every presentation path.
/// Invalid or absent modes must not cause division by zero at flip completion.
fn output_refresh(output: &smithay::output::Output) -> Refresh {
    refresh_for_rate(output.current_mode().map(|mode| mode.refresh))
}

/// The output's refresh period, for counting missed vblanks.
fn output_period(output: &smithay::output::Output) -> Option<Duration> {
    output.current_mode().and_then(|mode| frame_clock::FrameClock::interval_for(mode.refresh))
}

/// A frame KMS shows straight from the fullscreen client's buffer.
type DirectFrame = (ClientScanout, smithay::desktop::Window);

/// Both output paths must reserve a pending presentation only for a queued flip.
fn direct_scanout_feedback(scene: &Scene<'_>, direct: Option<&DirectFrame>) -> Option<OutputPresentationFeedback> {
    match direct {
        Some((ClientScanout::Queued, window)) => Some(render::take_direct_scanout_feedback(scene, window)),
        Some((ClientScanout::Unchanged, window)) => {
            // The same buffer can regain this output after another one
            // disappears. Refresh callback ownership, but there is no new
            // flip: do not let this commit's requests claim a later one.
            render::take_direct_scanout_feedback(scene, window).discarded();
            None
        }
        Some((ClientScanout::Declined, _)) | None => None,
    }
}

/// Offer `scene`'s fullscreen client buffer to `backend`'s primary plane,
/// for the primary and every secondary output alike. The planner judges the
/// scene against this output's own mode and plane formats. `Ok(None)` means
/// nothing was handed to KMS and the frame has to be composited as usual;
/// `Err` is a failed flip and counts as a render error for this output only.
fn offer_direct_scanout(backend: &mut headless::HeadlessBackend, scene: &Scene<'_>) -> Result<Option<DirectFrame>, String> {
    // The planner runs on every native frame; only a native-session build
    // can hand the buffer to KMS.
    if !backend.is_native() || output_features::direct_scanout_verdict(scene, backend.plane_formats()).is_none() {
        return Ok(None);
    }
    #[cfg(feature = "native-session")]
    {
        if let Some((window, buffer, dmabuf)) = output_features::direct_scanout_buffer(scene) {
            let key = output_features::buffer_key(&buffer);
            return Ok(backend.scanout_client(&dmabuf, key, Box::new(buffer))?.map(|outcome| (outcome, window)));
        }
    }
    Ok(None)
}

fn refresh_for_rate(rate: Option<i32>) -> Refresh {
    rate.and_then(frame_clock::FrameClock::interval_for)
        // Smithay 0.7 casts Duration::as_nanos() to u32 at the wire
        // boundary. An unrepresentable period must be unknown, not wrap.
        .filter(|period| period.as_nanos() <= u128::from(u32::MAX))
        .map(Refresh::fixed).unwrap_or(Refresh::Unknown)
}

pub enum Backend {
    Winit(winit::WinitBackend),
    Headless(headless::HeadlessBackend),
}

impl Backend {
    /// None of the current backends implements a confirmed DPMS transition.
    /// A dirty-bit/render pause is not a display power operation.
    pub fn supports_output_power(&self) -> bool {
        match self {
            Self::Headless(backend) => backend.dpms_supported(),
            Self::Winit(_) => false,
        }
    }

    pub fn is_native_output(&self) -> bool {
        matches!(self, Self::Headless(backend) if backend.is_native())
    }

    pub fn seat_name(&self) -> &'static str {
        match self {
            Self::Winit(_) => "winit",
            Self::Headless(b) if b.is_native() => "native-kms",
            Self::Headless(b) if b.is_leased() => "drm-lease",
            Self::Headless(b) if b.is_kms() => "vkms",
            Self::Headless(b) if b.is_gles() => "headless-gles",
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

/// The Alt+Tab HUD and the OSD that `$output` draws, borrowed from disjoint
/// fields of the state like [`scene!`]. Each overlay is drawn by one output
/// only: the one under the pointer when it appeared (see
/// [`State::switcher_host`] and [`State::osd_host`]). The OSD carries the
/// usable area of that output, which it is laid out in.
macro_rules! overlays {
    ($state:expr, $output:expr) => {{
        let switcher_here = $state.switcher_on($output);
        let osd_area = $state.osd_area_on($output);
        let animated = $state.config.window_animation_ms > 0;
        (
            $state.switcher.as_ref().filter(|_| switcher_here)
                .map(|switcher| (switcher, &$state.switcher_paint)),
            osd_area.and_then(|area| $state.osd.as_ref().and_then(|osd| {
                osd.opacity(std::time::Instant::now(), animated)
                    .map(|opacity| (&osd.kind, &$state.osd_paint, opacity, area))
            })),
        )
    }};
}

/// Builds a [`Scene`] from disjoint fields of the state so the backend can be
/// borrowed mutably at the same time.
macro_rules! scene {
    ($state:expr, $fullscreen:expr, $cursor:expr) => {{
        let assist = $state.snap_assist_scene_on(&$state.output);
        // Only the output the Overview opened on draws it.
        let shows_overview = $state.shows_overview(&$state.output);
        // Ordinary drag-snap still needs the white outline preview: the
        // frosted drop zone (drop_preview) is inset 6px from the target, so
        // without this the exact snap border is invisible. 156f371 dropped
        // the fallback when it added the frosted preview, which broke the
        // nested shift_drag pixel tests (EDGE_OUTLINE expects white).
        let target = assist.map(|(_, target, _)| target).or_else(|| {
            let rect = $state.snap_preview_rect()?;
            $state.space.output_geometry(&$state.output)?.intersection(rect).map(|_| rect)
        });
        let (switcher, osd) = overlays!($state, &$state.output);
        Scene {
            ssd_titlebars: Some(&$state.ssd_titlebars),
            ssd_hover: $state.ssd_hover.clone(),
            osd,
            switcher,
            drop_preview: if assist.is_none() && target.is_some() { $state.drop_preview_scene() } else { None },
            zoom: $state.zoom_scene_on(&$state.output),
            output: &$state.output,
            space: &$state.space,
            usable: $state.usable_area(),
            viewport_offset: $state.viewport_offset_on(&$state.layout_primary()),
            secondary_strips: $state.secondary_strips(),
            strip_settle_offsets: $state.strip_settle_render_offsets(),
            window_fades: $state.window_fade_scene(),
            close_frames: $state.close_animation_frames(),
            windows: $state.stack.visible_bottom_to_top().collect(),
            fullscreen: $fullscreen.map_or_else(Vec::new, |root| $state.stack.visible_transient_tree(root)),
            lock: $state
                .lock
                .is_locked()
                .then_some($state.lock_surface.as_ref()),
            cursor: $cursor,
            named_cursor: if $state.software_named_cursor() && !$state.pointer_locked() {
                match &$state.effective_cursor_status() {
                    CursorImageStatus::Named(icon) => $state.seat.get_pointer()
                        .map(|pointer| (*icon, pointer.current_location())),
                    _ => None,
                }
            } else { None },
            cursor_paint: &$state.constraint_cursor_paint,
            cursor_size: $state.config.cursor.software_size(),
            cursor_theme: $state.config.cursor.theme.as_deref().or($state.inherited_cursor_theme.as_deref()),
            dnd_icon: None,
            previews: [
                assist.map(|(source, _, _)| (source, &$state.assist_candidate_paint)),
                target.map(|rect| (rect, &$state.snap_preview_paint)),
            ],
            assist_cards: assist.map_or_else(Vec::new, |(_, _, cards)| cards.to_vec()),
            thumbnail_paint: &$state.assist_thumbnail_paint,
            overview: $state.overview.as_ref().filter(|_| shows_overview).map(|view| (view, &$state.overview_paint)),
            overview_exit: $state.overview_exit.as_ref().filter(|_| shows_overview).map(|exit| (exit, &$state.overview_paint)),
            strip_preview: $state.strip_reorder_preview_on(&$state.output)
                .map(|preview| (preview, &$state.strip_ghost_paint, &$state.strip_marker_paint)),
            wallpaper: Some(&$state.wallpaper_paint),
            focus_ring: Some((&$state.focus_ring_paint, &$state.config.appearance, $state.focused_window())),
        }
    }};
}

/// Whether a secondary output draws a frame now: it is idle, and it is
/// damaged or still owes the pending lock screen a frame.
fn virtual_frame_due(extra: &headless::VirtualOutput, pending: bool, epoch: u64) -> bool {
    !(extra.backend.busy() || extra.backend.failed() || extra.backend.is_suspended() || extra.backend.halted())
        && (extra.dirty || (pending && extra.lock_epoch != Some(epoch)))
}

/// Build the same per-output scene for presentation, screenshots and
/// screencopy. Resolve output-specific state before borrowing the backend
/// mutably. The caller attaches the lock surface from that mutable borrow.
macro_rules! virtual_scene {
    ($state:expr, $output:expr, $cursor:expr, $named_cursor:expr) => {{
        let output = $output;
        let fullscreen = $state.fullscreen_window_on(output);
        let shows_overview = $state.shows_overview(output);
        let (switcher, osd) = overlays!($state, output);
        let assist = $state.snap_assist_scene_on(output);
        // The chooser takes precedence over the ordinary drag outline.
        let drop_preview = if assist.is_none() { $state.drag_snap_scene_on(output) } else { None };
        let target = assist.map(|(_, target, _)| target)
            .or_else(|| drop_preview.as_ref().map(|(_, rect)| *rect));
        Scene {
            output,
            space: &$state.space,
            usable: $state.usable_area(),
            viewport_offset: $state.viewport_offset_on(&$state.layout_primary()),
            secondary_strips: $state.secondary_strips(),
            strip_settle_offsets: $state.strip_settle_render_offsets(),
            strip_preview: $state.strip_reorder_preview_on(output)
                .map(|preview| (preview, &$state.strip_ghost_paint, &$state.strip_marker_paint)),
            window_fades: $state.window_fade_scene(),
            close_frames: $state.close_animation_frames(),
            windows: $state.stack.visible_bottom_to_top().collect(),
            fullscreen: fullscreen.as_ref().map_or_else(Vec::new, |root| $state.stack.visible_transient_tree(root)),
            lock: $state.lock.is_locked().then_some(None),
            cursor: $cursor,
            named_cursor: $named_cursor,
            cursor_paint: &$state.constraint_cursor_paint,
            cursor_size: $state.config.cursor.software_size(),
            cursor_theme: $state.config.cursor.theme.as_deref().or($state.inherited_cursor_theme.as_deref()),
            dnd_icon: None,
            ssd_titlebars: Some(&$state.ssd_titlebars),
            ssd_hover: $state.ssd_hover.clone(),
            switcher, osd, drop_preview,
            zoom: $state.zoom_scene_on(output),
            previews: [
                assist.map(|(source, _, _)| (source, &$state.assist_candidate_paint)),
                target.map(|rect| (rect, &$state.snap_preview_paint)),
            ],
            assist_cards: assist.map_or_else(Vec::new, |(_, _, cards)| cards.to_vec()),
            thumbnail_paint: &$state.assist_thumbnail_paint,
            overview: $state.overview.as_ref().filter(|_| shows_overview).map(|view| (view, &$state.overview_paint)),
            overview_exit: $state.overview_exit.as_ref().filter(|_| shows_overview).map(|exit| (exit, &$state.overview_paint)),
            wallpaper: Some(&$state.wallpaper_paint),
            focus_ring: Some((&$state.focus_ring_paint, &$state.config.appearance, $state.focused_window())),
        }
    }};
}

impl State {
    fn cursor_surface(&self) -> Option<(WlSurface, Point<i32, Logical>)> {
        if self.pointer_locked() {
            return None;
        }
        let CursorImageStatus::Surface(surface) = self.effective_cursor_status() else {
            return None;
        };
        if !surface.is_alive() {
            return None;
        }
        let hotspot = with_states(&surface, |states| {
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
        if matches!(&self.backend, Backend::Headless(backend) if backend.busy() || backend.failed() || backend.is_suspended() || backend.halted()) {
            return;
        }
        self.validate_overview();
        self.fanout_redraw();
        // Screencopy frames waiting for damage see exactly what is about to
        // be shown; an unchanged scene costs them no rendering.
        crate::handlers::screencopy::service_waiting(self, 0);
        self.primary_dirty = false;
        // Only the output that shows the Overview advances its animation.
        let animation_pending = self.drives_overview_animation(&self.output)
            && self.advance_overview_animation();
        self.refresh_overview_cursor();
        let cursor = self.cursor_surface();
        let fullscreen = self.fullscreen_window_on(&self.output);
        let pointer_location = self
            .seat
            .get_pointer()
            .map(|pointer| pointer.current_location().to_i32_round())
            .unwrap_or_default();

        let pending_lock = matches!(self.lock, LockState::Pending(_)) && self.primary_lock_epoch != Some(self.lock_epoch);
        let lock_epoch = pending_lock.then_some(self.lock_epoch);
        // A visible hardware cursor replaces the software element entirely.
        let hw_cursor = self.drive_hw_cursor(0);
        // A frame KMS shows straight from the fullscreen client's buffer.
        let mut direct: Option<DirectFrame> = None;
        let render_started = Duration::from(self.clock.now());
        let result = {
            let mut scene = scene!(
                self,
                fullscreen.as_ref(),
                cursor.as_ref().map(|(surface, pos)| (surface, *pos))
            );
            scene.dnd_icon = self.dnd_icon.as_ref().map(|icon| (icon, pointer_location));
            if hw_cursor { scene.named_cursor = None; }
            let offered = match &mut self.backend {
                Backend::Headless(backend) => offer_direct_scanout(backend, &scene),
                Backend::Winit(_) => Ok(None),
            };
            match offered {
                Err(err) => Err(err),
                Ok(Some(frame)) => {
                    // KMS shows (or already showed) the client's own buffer.
                    direct = Some(frame);
                    Ok(None)
                }
                Ok(None) => match &mut self.backend {
                    Backend::Winit(backend) => backend.render(&scene, pending_lock),
                    Backend::Headless(backend) => backend.render(&scene, pending_lock),
                },
            }
        };
        let direct_queued = matches!(direct, Some((ClientScanout::Queued, _)));
        if let Backend::Headless(backend) = &mut self.backend { backend.direct_scanout = direct.is_some(); }
        let time = Duration::from(self.clock.now());
        let frame_rendered = matches!(&result, Ok(Some(_)));
        let primary_name = self.output.name();
        let mark = match &result {
            Ok(Some(_)) => Some(self.frame_stats.rendered(&primary_name, render_started, time)),
            Ok(None) if direct_queued => Some(self.frame_stats.rendered(&primary_name, render_started, time)),
            Ok(None) => None,
            Err(_) => {
                self.frame_stats.render_failed(&primary_name);
                None
            }
        };
        if let Err(err) = &result {
            warn!(%err, "rendering failed");
            if matches!(&self.backend, Backend::Headless(backend) if backend.is_kms()) {
                // Only this output pauses; it re-commits its mode and redraws.
                self.kms_fault(KmsTarget::Primary, err);
                return;
            }
            if let Backend::Headless(backend) = &mut self.backend {
                backend.reset_damage(&self.output);
            }
            // A transient EGL/pixman failure must not strand the desktop.
            self.needs_redraw = true;
        }
        // A skipped frame also leaves a pending lock unconfirmed. Both
        // backends pace the redraw and use a full repaint for a pending lock.
        self.needs_redraw |= pending_lock && !frame_rendered;

        // Request another backend-paced frame only until the animation ends.
        self.needs_redraw |= animation_pending;

        // Frame callbacks are due even when nothing was damaged, otherwise
        // clients waiting for one would stall. So are fifo barriers.
        let released;
        {
            // Reconstruct the same scene for both output attribution and callbacks.
            // The mutable backend borrow has ended; no client event interleaves.
            let mut scene = scene!(self, fullscreen.as_ref(),
                cursor.as_ref().map(|(surface, pos)| (surface, *pos)));
            scene.dnd_icon = self.dnd_icon.as_ref().map(|icon| (icon, pointer_location));
            if hw_cursor { scene.named_cursor = None; }
            let feedback = if let Ok(Some(states)) = &result {
                render::update_primary_outputs(&scene, states);
                Some(render::take_presentation_feedback(&scene, states))
            } else {
                direct_scanout_feedback(&scene, direct.as_ref())
            };
            render::send_frames(&scene, time);
            let period = output_period(scene.output).unwrap_or(Duration::from_micros(16_667));
            released = render::release_frame_barriers(&scene, time, period);
            if let Some(dmabuf) = &self.scanout_feedback {
                render::send_dmabuf_feedback(&scene, &dmabuf.render, &dmabuf.scanout);
            }
            if let Some(mut feedback) = feedback {
                let refresh = self.presentation_refresh();
                if let Backend::Headless(backend) = &mut self.backend {
                    if backend.is_kms() {
                        backend.pending_presentation = Some(PendingPresentation { feedback, lock_epoch, mark });
                    } else {
                        feedback.presented::<_, Monotonic>(time, refresh, 0, wp_presentation_feedback::Kind::empty());
                    }
                } else {
                    feedback.presented::<_, Monotonic>(time, refresh, 0, wp_presentation_feedback::Kind::empty());
                }
            }
        }
        self.finish_barrier_release(released);
        if let Some(mark) = mark {
            if !matches!(&self.backend, Backend::Headless(backend) if backend.is_kms()) {
                self.frame_stats.presented(&primary_name, mark, Presented::Submitted);
            }
        }

        if let Err(err) = headless::ensure_watchdog(self) {
            self.fail_kms(&err);
            return;
        }
        // ext-session-lock: `locked` may only be sent once nothing but the
        // lock screen is on screen, which is the case after this frame.
        if pending_lock && frame_rendered && !matches!(&self.backend, Backend::Headless(backend) if backend.is_kms()) {
            self.confirm_lock(lock_epoch);
        }
    }

    /// The output may be completely idle while a hidden client has an
    /// outstanding frame request. Service only those clients without
    /// repainting or changing the active output's animation clock.
    pub fn service_occluded_frames(&self) {
        // Parked viewport/strip tiles use the same hidden-surface throttle
        // as filtered Overview windows. A callback-only commit may render
        // once before that throttle is due, then leave the output idle.
        if self.overview.is_none() && self.overview_exit.is_none() && !self.lock.is_locked()
            && !self.stack.viewport_enabled() {
            return;
        }
        let time = Duration::from(self.clock.now());
        render::send_occluded_frames(&scene!(self, None, None), time);
        for extra in &self.extra_outputs {
            let mut scene = scene!(self, None, None);
            scene.output = &extra.output;
            let shows_overview = self.shows_overview(&extra.output);
            scene.overview = self.overview.as_ref().filter(|_| shows_overview).map(|view| (view, &self.overview_paint));
            scene.overview_exit = self.overview_exit.as_ref().filter(|_| shows_overview).map(|exit| (exit, &self.overview_paint));
            scene.lock = self.lock.is_locked().then_some(extra.lock_surface.as_ref());
            scene.zoom = self.zoom_scene_on(&extra.output);
            scene.strip_preview = self.strip_reorder_preview_on(&extra.output)
                .map(|preview| (preview, &self.strip_ghost_paint, &self.strip_marker_paint));
            (scene.switcher, scene.osd) = overlays!(self, &extra.output);
            render::send_occluded_frames(&scene, time);
        }
    }

    fn presentation_refresh(&self) -> Refresh {
        output_refresh(&self.output)
    }

    fn confirm_lock(&mut self, epoch: Option<u64>) {
        if confirms_lock(epoch, self.lock_epoch) {
            self.primary_lock_epoch = epoch;
        }
        self.finish_multi_lock();
    }

    fn finish_multi_lock(&mut self) {
        // A primary display that left the layout is dark and shows nothing,
        // like a secondary display turned off below.
        let primary_dark = self.space.output_geometry(&self.output).is_none()
            && matches!(&self.backend, Backend::Headless(backend) if backend.parked());
        if (self.primary_lock_epoch == Some(self.lock_epoch) || primary_dark)
            // A secondary display turned off through output management shows
            // nothing at all, so it never has to present the locked frame.
            && self.extra_outputs.iter().all(|extra| extra.lock_epoch == Some(self.lock_epoch) || extra.backend.parked())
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

    /// One output's scanout failed. Pause that output, and retry after a
    /// growing delay with a fresh modeset if the fault left it unusable.
    /// The session ends only when the primary output keeps failing without
    /// presenting a frame in between; a failing secondary output is removed.
    /// A revoked DRM lease belongs to the host compositor and still ends.
    pub(crate) fn kms_fault(&mut self, target: KmsTarget, error: &str) {
        let decision = match &target {
            KmsTarget::Primary => match &mut self.backend {
                Backend::Headless(backend) if backend.failed() => return,
                Backend::Headless(backend) if !backend.is_leased() => {
                    backend.pending_presentation = None;
                    Some((backend.recovery.record_failure(), backend.recovery.failures(), backend.kms_generation()))
                }
                _ => None,
            },
            KmsTarget::Extra(name) => {
                let Some(extra) = self.extra_outputs.iter_mut().find(|extra| extra.output.name() == *name) else { return };
                extra.backend.pending_presentation = None;
                Some((extra.backend.recovery.record_failure(), extra.backend.recovery.failures(), extra.backend.kms_generation()))
            }
        };
        let Some((decision, attempt, generation)) = decision else {
            self.fail_kms(error);
            return;
        };
        match decision {
            kms_recovery::Recovery::GiveUp => match target {
                KmsTarget::Primary => self.fail_kms(&format!("{error} (recovery failed {} times in a row)", kms_recovery::MAX_ATTEMPTS)),
                KmsTarget::Extra(name) => {
                    warn!(output = %name, %error, "KMS output keeps failing; removing it");
                    if let Some(index) = self.extra_outputs.iter().position(|extra| extra.output.name() == name) {
                        self.retire_extra_output(index);
                    }
                }
            },
            kms_recovery::Recovery::RetryAfter(delay) => {
                warn!(output = ?target, %error, attempt, ?delay, "KMS scanout fault; pausing the output and retrying");
                self.set_recovery_pending(&target, true);
                let retry = target.clone();
                let scheduled_output = match &target {
                    KmsTarget::Primary => self.output.clone(),
                    KmsTarget::Extra(name) => {
                        let Some(extra) = self.extra_outputs.iter().find(|extra| extra.output.name() == *name) else { return };
                        extra.output.clone()
                    }
                };
                let timer = smithay::reexports::calloop::timer::Timer::from_duration(delay);
                let inserted = self.loop_handle.clone().insert_source(timer, move |_, _, state| {
                    state.retry_kms(&retry, &scheduled_output, generation);
                    smithay::reexports::calloop::timer::TimeoutAction::Drop
                });
                if let Err(err) = inserted {
                    self.fail_kms(&format!("{error}; cannot schedule KMS recovery: {err}"));
                }
            }
        }
    }

    fn set_recovery_pending(&mut self, target: &KmsTarget, pending: bool) {
        match target {
            KmsTarget::Primary => if let Backend::Headless(backend) = &mut self.backend { backend.recovery_pending = pending; },
            KmsTarget::Extra(name) => if let Some(extra) = self.extra_outputs.iter_mut().find(|extra| extra.output.name() == *name) {
                extra.backend.recovery_pending = pending;
            },
        }
    }

    fn retry_kms(&mut self, target: &KmsTarget, output: &smithay::output::Output, generation: u64) {
        if matches!(&self.backend, Backend::Headless(backend) if backend.failed()) { return; }
        let result = match target {
            KmsTarget::Primary => {
                let Backend::Headless(backend) = &mut self.backend else { return };
                // A VT switch in between rebuilt the output from scratch.
                if &self.output != output || backend.kms_generation() != generation
                    || backend.is_suspended() || !backend.recovery_pending { return; }
                if backend.parked() {
                    // A failed nonblocking unpark (e.g. EBUSY) leaves the
                    // display parked. Another udev event is not guaranteed.
                    // Probe again: the display may have gone away or changed
                    // modes, or the user may have turned it off meanwhile.
                    #[cfg(feature = "native-session")]
                    self.probe_primary_with(true, headless::HeadlessBackend::reprobe_native_connector,
                        headless::HeadlessBackend::unpark_kms);
                    #[cfg(not(feature = "native-session"))]
                    { backend.recovery_pending = false; }
                    return;
                }
                backend.recovery_pending = false;
                backend.recover_kms(&self.output)
            }
            KmsTarget::Extra(name) => {
                let Some(extra) = self.extra_outputs.iter_mut().find(|extra| extra.output.name() == *name) else { return };
                // A replug can reuse both the connector name and the initial
                // generation. Never clear a replacement's pending retry.
                if &extra.output != output || extra.backend.kms_generation() != generation
                    || extra.backend.is_suspended() || !extra.backend.recovery_pending { return; }
                extra.backend.recovery_pending = false;
                if extra.backend.parked() { return; }
                let result = extra.backend.recover_kms(&extra.output);
                extra.dirty = true;
                result
            }
        };
        match result {
            Ok(()) => {
                info!(output = ?target, "KMS output recovered; redrawing");
                if *target == KmsTarget::Primary {
                    self.primary_dirty = true;
                    self.needs_redraw = true;
                }
            }
            Err(err) => self.kms_fault(target.clone(), &err),
        }
    }

    /// Remove a secondary output: move its windows, drop its global and its
    /// gamma, VRR and cursor state, and turn its CRTC off.
    pub(crate) fn retire_extra_output(&mut self, index: usize) {
        if index >= self.extra_outputs.len() { return; }
        let extra = self.extra_outputs.remove(index);
        let name = extra.output.name();
        self.handle_output_removed(&extra.output);
        if let Some(global) = self.output_globals.remove(&name) {
            self.display_handle.remove_global::<State>(global);
        }
        self.adaptive_sync_overrides.remove(&name);
        self.vrr_failed.remove(&name);
        // Dropping disables the CRTC and frees its cursor and framebuffers.
        drop(extra);
        // With no active secondary to run the lock completion path, the
        // primary's unchanged scene could skip every remaining frame. Let its
        // next scheduled redraw confirm a fresh frame, not a receipt checked
        // before the rest of this hotplug batch or recovery has settled.
        if matches!(self.lock, LockState::Pending(_))
            && self.primary_lock_epoch == Some(self.lock_epoch)
            && self.extra_outputs.iter().all(|extra| extra.backend.parked())
        {
            if let Backend::Headless(backend) = &mut self.backend {
                self.primary_lock_epoch = None;
                backend.reset_damage(&self.output);
            }
        }
        // Output slots shifted; decoded cursor images are re-resolved lazily.
        self.hw_cursor_images.clear();
        self.needs_redraw = true;
        // The last display left while the lid kept the panel off.
        self.apply_lid_policy();
    }

    /// The primary display was unplugged, lost its mode or came back.
    /// Unplugging parks the output (CRTC off, nothing drawn) instead of
    /// ending the session; plugging the same display back re-commits its
    /// mode. A display that comes back without that exact mode (a replug
    /// with other timings, or a mode list that changed while it stayed
    /// plugged in) is lit with the closest mode it offers now; see
    /// [`Self::refit_output_mode`].
    #[cfg(feature = "native-session")]
    pub(crate) fn reconcile_primary_connector(&mut self) {
        // Every connector change and every resume passes here first: offer
        // newly connected VR headsets for leasing and withdraw unplugged ones.
        self.refresh_drm_lease();
        let Backend::Headless(backend) = &mut self.backend else { return };
        // Coalesce hotplug bursts during backoff. The timer takes a fresh
        // probe, not a snapshot of the original connection.
        if backend.parked() && backend.recovery_pending { return; }
        let parked = backend.parked();
        self.probe_primary_with(parked, headless::HeadlessBackend::reprobe_native_connector,
            headless::HeadlessBackend::unpark_kms);
    }

    #[cfg(feature = "native-session")]
    fn probe_primary_with(&mut self, parked: bool,
        probe: impl FnOnce(&mut headless::HeadlessBackend) -> Result<crate::drm_probe::plan::ConnectorStatus, String>,
        unpark: impl FnOnce(&mut headless::HeadlessBackend, &smithay::output::Output) -> Result<(), String>,
    ) {
        use crate::backend::kms_recovery::{connector_action, ConnectorAction};
        let Backend::Headless(backend) = &mut self.backend else { return };
        // A parked display with a pending recovery reaches this point only
        // from the timer. Release the slot before scheduling another retry.
        let retry = parked && backend.recovery_pending;
        if retry {
            backend.recovery_pending = false;
            if self.primary_off.requested { return; }
        }
        let status = match probe(backend) {
            Ok(status) => status,
            Err(err) => {
                warn!(%err, "cannot query the primary connector after a hotplug event");
                // An inconclusive probe during recovery must not consume the
                // only wakeup. Ordinary hotplug probes still just warn.
                if retry { self.primary_reconnect_fault(&err); }
                return;
            }
        };
        match connector_action(parked, status) {
            ConnectorAction::Keep => {
                if parked && !self.primary_off.requested {
                    // A real unplug ends this recovery burst.
                    backend.recovery.record_success();
                    info!(output = %self.output.name(), "primary display still missing; output stays off");
                }
            }
            ConnectorAction::Park => {
                warn!(output = %self.output.name(), "primary display disconnected; turning the output off and keeping the session");
                self.park_primary();
            }
            // Turned off through output management or by the lid: the
            // display being there is no reason to turn it on.
            ConnectorAction::Unpark if self.primary_off.requested => {}
            ConnectorAction::Unpark => match unpark(backend, &self.output) {
                Ok(()) => {
                    info!(output = %self.output.name(), "primary display reconnected");
                    self.reapply_gamma_after_resume();
                    self.primary_dirty = true;
                    self.needs_redraw = true;
                    self.primary_display_returned();
                    if retry { self.apply_lid_policy(); }
                }
                Err(err) => self.primary_reconnect_fault(&err),
            },
            ConnectorAction::Refit => {
                if self.refit_output_mode(&KmsTarget::Primary) && retry { self.apply_lid_policy(); }
            }
        }
    }

    /// An exhausted reconnect must not end a usable secondary desktop.
    /// If the primary is the only display, keep the usual greeter fallback.
    #[cfg(feature = "native-session")]
    fn primary_reconnect_fault(&mut self, error: &str) {
        let Backend::Headless(backend) = &mut self.backend else { return };
        if backend.recovery.failures() >= kms_recovery::MAX_ATTEMPTS
            && self.extra_outputs.iter().any(|extra| self.space.output_geometry(&extra.output).is_some()
                && !extra.backend.failed() && !extra.backend.is_suspended() && !extra.backend.halted())
        {
            warn!(%error, "primary display stayed off; waiting for another hotplug event");
            backend.recovery = Default::default();
            return;
        }
        self.kms_fault(KmsTarget::Primary, error);
    }

    /// Turn the primary output off while its display is gone or unusable,
    /// keeping the session.
    #[cfg(feature = "native-session")]
    fn park_primary(&mut self) {
        let Backend::Headless(backend) = &mut self.backend else { return };
        if backend.parked() { return; }
        backend.park_kms();
        self.primary_display_lost();
        // The only display stays in the layout while its connector is dark.
        if self.lock.is_locked() {
            self.update_focus();
            self.refresh_workspace_pointer();
        }
        self.revalidate_direct_input();
        crate::handlers::screencopy::prune_outputs(self);
        if matches!(self.lock, LockState::Pending(_)) {
            let epoch = Some(self.lock_epoch);
            self.confirm_lock(epoch);
        }
    }

    /// A native display is connected but no longer offers the mode its output
    /// was lit with. Light it with the closest mode it offers now instead of
    /// leaving it dark: the mode from the user's `[[output]]` entry when the
    /// display has that size, otherwise the same size at the nearest refresh
    /// rate, otherwise the display's preferred mode. The wl_output, its
    /// position and its windows stay. Returns whether hotplug should keep
    /// the connected output, including one deliberately left off.
    #[cfg(feature = "native-session")]
    pub(crate) fn refit_output_mode(&mut self, target: &KmsTarget) -> bool {
        let output = match target {
            KmsTarget::Primary if self.primary_off.requested => return true,
            KmsTarget::Primary => self.output.clone(),
            KmsTarget::Extra(name) => match self.extra_outputs.iter().find(|extra| extra.output.name() == *name) {
                Some(extra) if self.space.output_geometry(&extra.output).is_none() => return true,
                Some(extra) => extra.output.clone(),
                None => return false,
            },
        };
        let before = output.current_mode();
        self.cancel_window_grabs_for_output(&output);
        if self.refit_scanout(target, &output).is_err() { return false; }
        if *target == KmsTarget::Primary {
            self.primary_display_returned();
        }
        self.reapply_gamma_after_resume();
        if output.current_mode() != before {
            self.output_layout_changed();
        }
        self.needs_redraw = true;
        true
    }

    #[cfg(feature = "native-session")]
    fn refit_scanout(&mut self, target: &KmsTarget, output: &smithay::output::Output) -> Result<(), String> {
        use crate::drm_probe::plan::ModeWish;
        let configured = self.output_preference(&output.name())
            .and_then(|config| config.mode)
            .map(|mode| ModeWish { size: (mode.width, mode.height), refresh: mode.refresh_mhz });
        let result = match target {
            KmsTarget::Primary => {
                let Backend::Headless(backend) = &mut self.backend else { return Err("missing native backend".into()) };
                if backend.is_suspended() { return Err("the session is paused".into()); }
                let result = backend.refit_native_mode(output, configured);
                self.primary_dirty = true;
                result
            }
            KmsTarget::Extra(name) => {
                let extra = self.extra_outputs.iter_mut().find(|extra| extra.output.name() == *name).ok_or("unknown output")?;
                if extra.backend.is_suspended() { return Err("the session is paused".into()); }
                let result = extra.backend.refit_native_mode(&extra.output, configured);
                extra.dirty = true;
                result
            }
        };
        match result {
            Ok(Some(refit)) => {
                info!(output = %output.name(), previous = ?refit.previous, chosen = ?refit.chosen, reason = ?refit.reason,
                    "display no longer offers the mode it was lit with; using the closest mode it offers now");
                Ok(())
            }
            Ok(None) => {
                warn!(output = %output.name(), "display is connected but offers no usable mode; output stays off");
                match target {
                    KmsTarget::Primary => self.park_primary(),
                    KmsTarget::Extra(_) => {
                        if let Some(extra) = self.extra_outputs.iter_mut().find(|extra| &extra.output == output) {
                            if !extra.backend.parked() { extra.backend.park_kms(); }
                        }
                    }
                }
                Err("display offers no usable mode".into())
            }
            Err((true, err)) => {
                warn!(output = %output.name(), %err, "display lost its scanout while changing to another mode");
                match target {
                    KmsTarget::Primary => self.kms_fault(KmsTarget::Primary, &err),
                    KmsTarget::Extra(_) => {
                        if let Some(index) = self.extra_outputs.iter().position(|extra| &extra.output == output) {
                            self.retire_extra_output(index);
                        }
                    }
                }
                Err(err)
            }
            Err((false, err)) => {
                // Lit again, but not with the chosen mode: the switch fell
                // back to a mode the display still accepts.
                let lit = match target {
                    KmsTarget::Primary => matches!(&self.backend, Backend::Headless(backend) if !backend.parked()),
                    KmsTarget::Extra(_) => self.extra_outputs.iter().any(|extra| &extra.output == output && !extra.backend.parked()),
                };
                warn!(output = %output.name(), %err, lit, mode = ?output.current_mode(), "the closest mode was rejected");
                if lit { Ok(()) } else { Err(err) }
            }
        }
    }

    /// A user or lid-policy enable uses the modes offered at the moment of
    /// the request, even if no hotplug event arrived while the output was off.
    #[cfg(feature = "native-session")]
    fn enable_parked_output(&mut self, output: &smithay::output::Output) -> Result<(), String> {
        use crate::drm_probe::plan::ConnectorStatus;
        let (target, backend) = if output == &self.output {
            let Backend::Headless(backend) = &mut self.backend else { return Err("missing native backend".into()) };
            (KmsTarget::Primary, backend)
        } else {
            let extra = self.extra_outputs.iter_mut().find(|extra| &extra.output == output).ok_or("unknown output")?;
            (KmsTarget::Extra(output.name()), &mut extra.backend)
        };
        if !backend.parked() { return Ok(()); }
        match backend.reprobe_native_connector()? {
            ConnectorStatus::Ready => backend.unpark_kms(output),
            ConnectorStatus::ModeMissing => self.refit_scanout(&target, output),
            ConnectorStatus::Disconnected => Err("display is disconnected".into()),
        }
    }

    /// Light up a display on the primary's GPU and add it to the right of
    /// the current layout. Its wl_output appears to clients like any other.
    #[cfg(feature = "native-session")]
    pub(crate) fn adopt_native_output(&mut self, connector: &str) -> Result<(), String> {
        let layout: Vec<(i32, i32, i32)> = self.space.outputs()
            .filter_map(|output| self.space.output_geometry(output))
            .map(|geometry| (geometry.loc.x, geometry.loc.y, geometry.size.w))
            .collect();
        let position = crate::drm_probe::plan::next_output_position(&layout).ok_or("output layout overflow")?;
        let Backend::Headless(primary) = &self.backend else { return Err("missing native backend".into()) };
        let extra = headless::init_native_extra(primary, connector, position)?;
        info!(output = %connector, x = position.0, y = position.1, "display connected; output added");
        let output = extra.output.clone();
        self.add_extra_outputs(vec![extra]);
        // Windows moved off this display when it was unplugged go back.
        self.return_to_output(&output);
        // A primary display that is still dark leaves the layout now that
        // another output can take over.
        if matches!(&self.backend, Backend::Headless(backend) if backend.parked()) {
            self.primary_display_lost();
        }
        self.output_layout_changed();
        self.apply_lid_policy();
        Ok(())
    }

    /// The session is pausing: drop every secondary output's KMS state too.
    /// An output that cannot be suspended cleanly is removed instead.
    #[cfg(feature = "native-session")]
    pub(crate) fn suspend_native_extras(&mut self) {
        self.suspend_drm_lease();
        let handle = self.loop_handle.clone();
        let mut broken = Vec::new();
        for extra in &mut self.extra_outputs {
            if let Err(err) = extra.backend.suspend_native(&handle) {
                warn!(output = %extra.output.name(), %err, "cannot suspend output; removing it");
                extra.backend.pause_native();
                broken.push(extra.output.name());
            }
        }
        for name in broken {
            if let Some(index) = self.extra_outputs.iter().position(|extra| extra.output.name() == name) {
                self.retire_extra_output(index);
            }
        }
    }

    /// After the primary output resumed, reopen every secondary output on the
    /// same display and mode. A display that went away or changed its mode
    /// while the session was paused is removed; the hotplug pass that runs
    /// next adopts it again with the mode it offers now.
    #[cfg(feature = "native-session")]
    pub(crate) fn resume_native_extras(&mut self) {
        // A primary display turned off before the pause stays off.
        if self.primary_off.requested && self.space.output_geometry(&self.output).is_none() {
            if let Backend::Headless(primary) = &mut self.backend { primary.park_kms(); }
        }
        let Backend::Headless(primary) = &self.backend else { return };
        let mut lost = Vec::new();
        for extra in &mut self.extra_outputs {
            if !extra.backend.is_suspended() { continue; }
            match extra.backend.resume_native_extra(primary, &extra.output) {
                Ok(()) => {
                    extra.dirty = true;
                    info!(output = %extra.output.name(), "output resumed");
                    // Turned off through output management before the pause.
                    if !self.space.outputs().any(|mapped| *mapped == extra.output) {
                        extra.backend.park_kms();
                    }
                }
                Err(err) => {
                    warn!(output = %extra.output.name(), %err, "output did not come back after the session resumed; removing it");
                    lost.push(extra.output.name());
                }
            }
        }
        for name in lost {
            if let Some(index) = self.extra_outputs.iter().position(|extra| extra.output.name() == name) {
                self.retire_extra_output(index);
            }
        }
    }

    /// The system woke from sleep (logind's `PrepareForSleep(false)`). The
    /// session stayed active, so nothing was rebuilt, but the firmware, the
    /// GPU or a display may have lost what the kernel restored: a monitor
    /// that came back dark, a flip whose completion never arrived. Wake
    /// outputs that were powered off, commit every lit output's mode again
    /// with its last presented buffer and draw a fresh frame. A commit that
    /// fails goes through the usual KMS fault recovery. Returns how many
    /// outputs were committed; the caller probes the connectors next.
    #[cfg(feature = "native-session")]
    pub(crate) fn refresh_after_sleep(&mut self) -> usize {
        // A VT switch during the sleep rebuilds everything on activation.
        if !matches!(&self.backend, Backend::Headless(backend)
            if backend.is_native() && !backend.failed() && !backend.is_suspended() && !backend.is_leased()) {
            return 0;
        }
        // Waking the machine is a user action, like input after idle.
        self.wake_outputs_on_input();
        let mut refreshed = 0;
        let mut faults = Vec::new();
        if let Backend::Headless(backend) = &mut self.backend {
            if kms_recovery::refresh_after_sleep(backend.parked(), backend.recovery_pending) {
                match backend.refresh_after_sleep(&self.output) {
                    Ok(()) => refreshed += 1,
                    Err(err) => faults.push((KmsTarget::Primary, err)),
                }
            }
        }
        for extra in &mut self.extra_outputs {
            if !extra.backend.is_native() || extra.backend.is_suspended()
                || !kms_recovery::refresh_after_sleep(extra.backend.parked(), extra.backend.recovery_pending) {
                continue;
            }
            match extra.backend.refresh_after_sleep(&extra.output) {
                Ok(()) => {
                    refreshed += 1;
                    extra.dirty = true;
                }
                Err(err) => faults.push((KmsTarget::Extra(extra.output.name()), err)),
            }
        }
        for (target, err) in faults {
            self.kms_fault(target, &format!("refreshing the output after system sleep failed: {err}"));
        }
        if matches!(&self.backend, Backend::Headless(backend) if backend.failed()) {
            return refreshed;
        }
        self.reapply_gamma_after_resume();
        self.primary_dirty = true;
        self.needs_redraw = true;
        refreshed
    }

    /// Whether output management may change this output's display mode and
    /// turn it on or off: true for native displays.
    pub(crate) fn output_reconfigurable(&self, output: &smithay::output::Output) -> bool {
        #[cfg(feature = "native-session")]
        {
            if *output == self.output {
                return matches!(&self.backend, Backend::Headless(backend) if backend.is_native());
            }
            self.extra_outputs.iter().any(|extra| extra.output == *output && extra.backend.is_native())
        }
        #[cfg(not(feature = "native-session"))]
        {
            let _ = output;
            false
        }
    }

    /// Light a native display with another mode it offers, given as
    /// `(width, height, refresh in mHz)`. When the new mode fails and the old
    /// one is restored, the output keeps drawing; a secondary output that is
    /// left without scanout is removed, and the primary goes through the
    /// usual KMS fault recovery.
    pub(crate) fn switch_output_mode(&mut self, output: &smithay::output::Output, mode: (i32, i32, i32)) -> Result<(), String> {
        #[cfg(not(feature = "native-session"))]
        {
            let _ = (output, mode);
            Err("display modes can only change in a native session".into())
        }
        #[cfg(feature = "native-session")]
        {
            let spec = ((mode.0, mode.1), mode.2);
            let before = output.current_mode();
            if *output == self.output {
                let Backend::Headless(backend) = &mut self.backend else { return Err("missing native backend".into()) };
                if backend.is_suspended() { return Err("the session is paused".into()); }
                let result = backend.switch_native_mode(output, spec);
                self.primary_dirty = true;
                self.needs_redraw = true;
                match result {
                    Ok(()) => {
                        info!(output = %output.name(), width = mode.0, height = mode.1, refresh = mode.2, "display mode changed");
                        self.reapply_gamma_after_resume();
                    }
                    Err((broken, err)) => {
                        if broken { self.kms_fault(KmsTarget::Primary, &err); }
                        // The previous mode may be gone, so the restore can
                        // have lit another one.
                        else if output.current_mode() != before { self.output_layout_changed(); }
                        return Err(err);
                    }
                }
            } else {
                let index = self.extra_outputs.iter().position(|extra| extra.output == *output).ok_or("unknown output")?;
                let extra = &mut self.extra_outputs[index];
                if extra.backend.is_suspended() { return Err("the session is paused".into()); }
                let result = extra.backend.switch_native_mode(&extra.output, spec);
                extra.dirty = true;
                match result {
                    Ok(()) => {
                        info!(output = %output.name(), width = mode.0, height = mode.1, refresh = mode.2, "display mode changed");
                        self.reapply_gamma_after_resume();
                    }
                    Err((broken, err)) => {
                        if broken {
                            warn!(output = %output.name(), %err, "display lost its scanout while changing mode; removing it");
                            self.retire_extra_output(index);
                        } else if output.current_mode() != before {
                            self.output_layout_changed();
                        }
                        return Err(err);
                    }
                }
            }
            self.output_layout_changed();
            self.needs_redraw = true;
            Ok(())
        }
    }

    /// Turn a native display on or off without removing its wl_output: off
    /// means the CRTC is off and the output leaves the layout (its windows
    /// move to the remaining outputs); on lights it again with the same mode,
    /// puts it back at its last position and brings its windows back. The
    /// primary output can be turned off while another output is in the
    /// layout; that output then takes the primary role.
    pub(crate) fn set_output_enabled(&mut self, output: &smithay::output::Output, enabled: bool) -> Result<(), String> {
        if *output == self.output {
            return self.set_primary_enabled(enabled);
        }
        let index = self.extra_outputs.iter().position(|extra| extra.output == *output)
            .ok_or("unknown output")?;
        let mapped = self.space.outputs().any(|mapped| mapped == output);
        if mapped == enabled { return Ok(()); }
        #[cfg(not(feature = "native-session"))]
        {
            let _ = index;
            Err("displays can only be turned on or off in a native session".into())
        }
        #[cfg(feature = "native-session")]
        {
            if self.extra_outputs[index].backend.is_suspended() { return Err("the session is paused".into()); }
            if enabled {
                self.enable_parked_output(output)?;
                self.extra_outputs[index].dirty = true;
                self.return_output_to_layout(output);
                self.reapply_gamma_after_resume();
                info!(output = %output.name(), "display turned on");
            } else {
                self.extra_outputs[index].backend.park_kms();
                self.take_output_out_of_layout(output);
                info!(output = %output.name(), "display turned off");
                self.finish_multi_lock();
            }
            self.output_layout_changed();
            self.needs_redraw = true;
            Ok(())
        }
    }

    pub(super) fn handle_kms_event(&mut self) {
        if self.extra_outputs.iter().any(|extra| extra.backend.is_kms()) {
            self.handle_multi_kms_events();
            return;
        }
        let discarded = match &self.backend {
            // Drain the level-triggered fd: a late completion of a flip
            // abandoned before a recovery or a park belongs to no frame.
            Backend::Headless(backend) if backend.halted() && !backend.failed() && !backend.is_suspended() =>
                Some(backend.read_flip_events()),
            _ => None,
        };
        match discarded {
            Some(Err(err)) => { self.fail_kms(&err); return; }
            Some(Ok(_)) => return,
            None => {}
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
                if let Some(mark) = pending.mark {
                    let (name, period) = (self.output.name(), output_period(&self.output));
                    self.frame_stats.presented(&name, mark, Presented::Vblank { at: time, period });
                }
                if let Backend::Headless(backend) = &mut self.backend { backend.recovery.record_success(); }
                self.confirm_lock(pending.lock_epoch);
                if self.primary_dirty || self.needs_redraw {
                    self.render_frame();
                }
            }
            Ok(Some((_, None))) => self.kms_fault(KmsTarget::Primary, "completion without submitted presentation"),
            Ok(None) => {}
            Err(err) => self.kms_fault(KmsTarget::Primary, &err),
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
            let (target, result) = if primary {
                let Backend::Headless(backend) = &mut self.backend else { return };
                if backend.halted() { continue; }
                (KmsTarget::Primary, backend.complete_event(&event).map(|completion| completion.map(|completion| (completion, backend.pending_presentation.take()))))
            } else {
                let Some(extra) = self.extra_outputs.iter_mut().find(|extra| extra.backend.matches_crtc(&event)) else { continue };
                if extra.backend.halted() { continue; }
                (KmsTarget::Extra(extra.output.name()),
                    extra.backend.complete_event(&event).map(|completion| completion.map(|completion| (completion, extra.backend.pending_presentation.take()))))
            };
            match result {
                Ok(Some((completion, Some(mut pending)))) => {
                    let time = completion.monotonic_time.unwrap_or_else(|| Duration::from(self.clock.now()));
                    let refresh = if primary { self.presentation_refresh() } else {
                        let Some(extra) = self.extra_outputs.iter().find(|extra| extra.backend.matches_crtc(&event)) else { continue };
                        output_refresh(&extra.output)
                    };
                    pending.feedback.presented::<_, Monotonic>(time, refresh, completion.sequence, wp_presentation_feedback::Kind::Vsync);
                    if let Some(mark) = pending.mark {
                        let output = if primary { Some(&self.output) } else {
                            self.extra_outputs.iter().find(|extra| extra.backend.matches_crtc(&event)).map(|extra| &extra.output)
                        };
                        if let Some((name, period)) = output.map(|output| (output.name(), output_period(output))) {
                            self.frame_stats.presented(&name, mark, Presented::Vblank { at: time, period });
                        }
                    }
                    if primary {
                        if let Backend::Headless(backend) = &mut self.backend { backend.recovery.record_success(); }
                        self.confirm_lock(pending.lock_epoch);
                    } else {
                        let confirms = confirms_lock(pending.lock_epoch, self.lock_epoch);
                        if let Some(extra) = self.extra_outputs.iter_mut().find(|extra| extra.backend.matches_crtc(&event)) {
                            extra.backend.recovery.record_success();
                            if confirms { extra.lock_epoch = pending.lock_epoch; }
                        }
                        if confirms { self.finish_multi_lock(); }
                    }
                }
                // One output's bad completion must not stop the others.
                Ok(Some((_, None))) => self.kms_fault(target, "completion without submitted presentation"),
                Ok(None) => {}
                Err(err) => self.kms_fault(target, &err),
            }
            if matches!(&self.backend, Backend::Headless(backend) if backend.failed()) { return; }
        }
        // The main dispatch callback schedules only ready dirty outputs.
        // Do not immediately submit another flip from this event callback.
    }

    /// Render and complete one secondary output independently of the primary.
    pub fn render_virtual(&mut self, index: usize) {
        crate::handlers::screencopy::service_waiting(self, index + 1);
        let pending = matches!(self.lock, LockState::Pending(_));
        let epoch = self.lock_epoch;
        // The output that shows the Overview advances its animation once per
        // frame it draws, as the primary does for an Overview of its own.
        let drives_animation = self.extra_outputs.get(index).is_some_and(|extra|
            virtual_frame_due(extra, pending, epoch) && self.drives_overview_animation(&extra.output));
        if drives_animation { self.validate_overview(); }
        let animation_pending = drives_animation && self.advance_overview_animation();
        let hw_cursor = self.drive_hw_cursor(index + 1);
        let cursor = self.cursor_surface();
        let pointer = self.seat.get_pointer().map(|p| p.current_location()).unwrap_or_default();
        let named_cursor = if !hw_cursor && !self.pointer_locked() && (self.software_named_cursor()
            || self.extra_outputs.get(index).is_some_and(|extra| extra.backend.is_native())) {
            match self.effective_cursor_status() { CursorImageStatus::Named(icon) => Some((icon, pointer)), _ => None }
        } else { None };
        let time = Duration::from(self.clock.now());
        let Some(output) = self.extra_outputs.get(index).map(|extra| extra.output.clone()) else { return };
        let mut scene = virtual_scene!(self, &output,
            cursor.as_ref().map(|(surface, pos)| (surface, *pos)), named_cursor);
        let Some(extra) = self.extra_outputs.get_mut(index) else { return };
        if !virtual_frame_due(extra, pending, epoch) { return; }
        // Request another frame of this output only until the animation ends.
        extra.dirty = animation_pending;
        scene.lock = self.lock.is_locked().then_some(extra.lock_surface.as_ref());
        scene.dnd_icon = self.dnd_icon.as_ref().map(|icon| (icon, pointer.to_i32_round()));
        // Same direct-scanout path as the primary output, judged against
        // this output's own mode and plane formats.
        let mut direct: Option<DirectFrame> = None;
        let result = match offer_direct_scanout(&mut extra.backend, &scene) {
            Err(err) => Err(err),
            Ok(Some(frame)) => {
                // KMS shows (or already showed) the client's own buffer.
                direct = Some(frame);
                Ok(None)
            }
            Ok(None) => extra.backend.render(&scene, pending && extra.lock_epoch != Some(epoch)),
        };
        extra.backend.direct_scanout = direct.is_some();
        let output_name = extra.output.name();
        let submitted = match result {
            Ok(Some(states)) => {
                let mark = self.frame_stats.rendered(&output_name, time, Duration::from(self.clock.now()));
                render::update_primary_outputs(&scene, &states);
                Some((render::take_presentation_feedback(&scene, &states), mark))
            }
            Ok(None) => {
                if pending && extra.lock_epoch != Some(epoch) { extra.dirty = true; }
                let mark = matches!(direct, Some((ClientScanout::Queued, _)))
                    .then(|| self.frame_stats.rendered(&output_name, time, Duration::from(self.clock.now())));
                direct_scanout_feedback(&scene, direct.as_ref()).zip(mark)
            }
            Err(err) => {
                self.frame_stats.render_failed(&output_name);
                if extra.backend.is_kms() {
                    let name = extra.output.name();
                    self.kms_fault(KmsTarget::Extra(name), &err);
                    return;
                }
                // A transient virtual pixman/GLES failure is local to this
                // output. Invalidate damage history and retry on its clock,
                // never terminate an otherwise healthy desktop or confirm lock.
                warn!(%err, "virtual output rendering failed");
                extra.backend.reset_damage(&extra.output);
                extra.dirty = true;
                return;
            }
        };
        if let Some((mut feedback, mark)) = submitted {
            if extra.backend.is_kms() {
                extra.backend.pending_presentation = Some(PendingPresentation { feedback, lock_epoch: pending.then_some(epoch), mark: Some(mark) });
            } else {
                let refresh = output_refresh(&extra.output);
                feedback.presented::<_, Monotonic>(time, refresh, 0, wp_presentation_feedback::Kind::empty());
                self.frame_stats.presented(&output_name, mark, Presented::Submitted);
                if pending { extra.lock_epoch = Some(epoch); }
            }
        }
        render::send_frames(&scene, time);
        let period = output_period(scene.output).unwrap_or(Duration::from_micros(16_667));
        let released = render::release_frame_barriers(&scene, time, period);
        // Windows whose primary scanout output is this one get its own
        // scanout tranche, as the primary's windows get the primary's.
        let own = extra.backend.scanout_feedback().map(|dmabuf| (&dmabuf.render, &dmabuf.scanout));
        let primary_default = self.scanout_feedback.as_ref().map(|dmabuf| &dmabuf.render);
        if let Some((default, scanout)) = output_features::secondary_output_feedback(own, primary_default) {
            render::send_dmabuf_feedback(&scene, default, scanout);
        }
        self.finish_barrier_release(released);
        if let Err(err) = headless::ensure_watchdog(self) {
            self.fail_kms(&err);
            return;
        }
        self.finish_multi_lock();
    }

    pub fn capture_virtual(&mut self, index: usize, path: &Path) {
        let cursor = self.cursor_surface();
        let named_cursor = if !self.pointer_locked() && self.software_named_cursor() {
            match self.effective_cursor_status() {
                CursorImageStatus::Named(icon) => self.seat.get_pointer().map(|p| (icon, p.current_location())),
                _ => None,
            }
        } else { None };
        let Some(output) = self.extra_outputs.get(index).map(|extra| extra.output.clone()) else { return };
        let mut scene = virtual_scene!(self, &output,
            cursor.as_ref().map(|(surface, pos)| (surface, *pos)), named_cursor);
        let Some(extra) = self.extra_outputs.get_mut(index) else { return };
        scene.lock = self.lock.is_locked().then_some(extra.lock_surface.as_ref());
        match extra.backend.capture(&scene, path) {
            Ok(size) => info!(path = %path.display(), width = size.w, height = size.h, "virtual screenshot written"),
            Err(err) => warn!(%err, "virtual screenshot failed"),
        }
    }

    /// Bring a trusted wlr-screencopy target up to date. Only damaged
    /// elements are repainted, and pixels are read back only when changed.
    pub(crate) fn refresh_screencopy(
        &mut self,
        output_index: usize,
        overlay_cursor: bool,
        cache: &mut ScreencopyCapture,
    ) -> Result<(), String> {
        if self.lock.is_locked() {
            return Err("screencopy is disabled while locking or locked".into());
        }
        if output_index == 0 {
            let cursor = if overlay_cursor { self.cursor_surface() } else { None };
            let fullscreen = self.fullscreen_window_on(&self.output);
            let mut scene = scene!(
                self,
                fullscreen.as_ref(),
                cursor.as_ref().map(|(surface, pos)| (surface, *pos))
            );
            if !overlay_cursor {
                scene.named_cursor = None;
            }
            let result = match &mut self.backend {
                Backend::Winit(backend) => render::screencopy_target::refresh(
                    backend.renderer(), &scene, &mut cache.winit),
                Backend::Headless(backend) => backend.capture_screencopy(
                    &scene, &mut cache.headless, &mut cache.headless_gles),
            };
            return result.map_err(|err| err.to_string());
        }
        let cursor = if overlay_cursor { self.cursor_surface() } else { None };
        let named_cursor = if overlay_cursor
            && self.software_named_cursor()
            && !self.pointer_locked()
        {
            match &self.effective_cursor_status() {
                CursorImageStatus::Named(icon) => self
                    .seat
                    .get_pointer()
                    .map(|pointer| (*icon, pointer.current_location())),
                _ => None,
            }
        } else {
            None
        };
        let Some(output) = self.extra_outputs.get(output_index - 1).map(|extra| extra.output.clone()) else {
            return Err("unknown screencopy output index".into());
        };
        let scene = virtual_scene!(self, &output,
            cursor.as_ref().map(|(surface, pos)| (surface, *pos)), named_cursor);
        let Some(extra) = self.extra_outputs.get_mut(output_index - 1) else {
            return Err("unknown screencopy output index".into());
        };
        extra.backend
            .capture_screencopy(&scene, &mut cache.headless, &mut cache.headless_gles)
            .map_err(|err| err.to_string())
    }

    /// Bring a retained capture of one toplevel window up to date, using the
    /// renderer of the output at `output_index`. The session lock is checked
    /// like for output captures; nothing is drawn while locked.
    pub(crate) fn refresh_toplevel_capture(
        &mut self,
        output_index: usize,
        window: &smithay::desktop::Window,
        scale: f64,
        cache: &mut ScreencopyCapture,
    ) -> Result<(), String> {
        if self.lock.is_locked() {
            return Err("capture is disabled while locking or locked".into());
        }
        let result = if output_index == 0 {
            match &mut self.backend {
                Backend::Winit(backend) =>
                    render::screencopy_target::refresh_window(backend.renderer(), window, scale, &mut cache.winit),
                Backend::Headless(backend) =>
                    backend.capture_toplevel(window, scale, &mut cache.headless, &mut cache.headless_gles),
            }
        } else {
            let Some(extra) = self.extra_outputs.get_mut(output_index - 1) else {
                return Err("unknown capture output index".into());
            };
            extra.backend.capture_toplevel(window, scale, &mut cache.headless, &mut cache.headless_gles)
        };
        result.map_err(|err| err.to_string())
    }

    /// Hand a refreshed screencopy target to its client: read it back for
    /// SHM, or blit `region` of it into a dmabuf on the GPU.
    pub(crate) fn deliver_screencopy(
        &mut self,
        output_index: usize,
        cache: &mut ScreencopyCapture,
        delivery: ScreencopyDelivery<'_>,
    ) -> Result<(), String> {
        if self.lock.is_locked() {
            return Err("screencopy is disabled while locking or locked".into());
        }
        let result = if output_index == 0 {
            match (&mut self.backend, delivery) {
                (Backend::Winit(backend), ScreencopyDelivery::ReadBack) =>
                    render::screencopy_target::read_back(backend.renderer(), &mut cache.winit),
                (Backend::Winit(backend), ScreencopyDelivery::Dmabuf { dmabuf, region }) =>
                    render::screencopy_target::blit_to_dmabuf(backend.renderer(), &mut cache.winit, dmabuf, region),
                (Backend::Headless(backend), ScreencopyDelivery::ReadBack) =>
                    backend.screencopy_read_back(&mut cache.headless, &mut cache.headless_gles),
                (Backend::Headless(backend), ScreencopyDelivery::Dmabuf { dmabuf, region }) =>
                    backend.screencopy_blit(&mut cache.headless_gles, dmabuf, region),
            }
        } else {
            let Some(extra) = self.extra_outputs.get_mut(output_index - 1) else {
                return Err("unknown screencopy output index".into());
            };
            match delivery {
                ScreencopyDelivery::ReadBack =>
                    extra.backend.screencopy_read_back(&mut cache.headless, &mut cache.headless_gles),
                ScreencopyDelivery::Dmabuf { dmabuf, region } =>
                    extra.backend.screencopy_blit(&mut cache.headless_gles, dmabuf, region),
            }
        };
        result.map_err(|err| err.to_string())
    }

    /// Dmabuf formats screencopy clients of this output may use.
    pub(crate) fn screencopy_dmabuf_info(&mut self, output_index: usize) -> render::screencopy_target::DmabufCaptureInfo {
        if output_index == 0 {
            match &mut self.backend {
                Backend::Winit(backend) => render::screencopy_target::dmabuf_capture_info(backend.renderer()),
                Backend::Headless(backend) => backend.dmabuf_capture_info(),
            }
        } else {
            self.extra_outputs.get(output_index - 1)
                .map(|extra| extra.backend.dmabuf_capture_info())
                .unwrap_or_default()
        }
    }

    /// Read one bounded frame without performing file I/O or compression.
    fn capture_frame(&mut self, include_cursor: bool) -> Result<render::CapturedFrame, render::ScreenshotError> {
        let cursor = if include_cursor { self.cursor_surface() } else { None };
        let fullscreen = self.fullscreen_window_on(&self.output);
        let mut scene = scene!(
            self,
            fullscreen.as_ref(),
            cursor.as_ref().map(|(surface, pos)| (surface, *pos))
        );
        if !include_cursor {
            scene.named_cursor = None;
        }
        match &mut self.backend {
            Backend::Winit(backend) => {
                render::capture_rgba::<_, GlesRenderbuffer>(backend.renderer(), &scene)
            }
            Backend::Headless(backend) => {
                backend.capture_rgba(&scene)
            }
        }
    }

    fn capture_recording_frame(&mut self) -> Result<Option<render::CapturedFrame>, render::ScreenshotError> {
        if self.lock.is_locked() {
            self.clear_recording_capture();
            return Err(render::ScreenshotError::Render("capture is disabled while locking or locked".into()));
        }
        let fullscreen = self.fullscreen_window_on(&self.output);
        let mut scene = scene!(self, fullscreen.as_ref(), None);
        scene.named_cursor = None;
        match &mut self.backend {
            Backend::Winit(backend) => render::capture_rgba_cached(
                backend.renderer(), &scene, &mut self.recording_capture.winit),
            Backend::Headless(backend) => backend.capture_recording(
                &scene, &mut self.recording_capture.headless, &mut self.recording_capture.headless_gles),
        }
    }

    pub fn clear_recording_capture(&mut self) {
        self.recording_capture = RecordingCapture::default();
    }

    /// Explicit startup screenshot used by headless tests and development.
    pub fn take_screenshot(&mut self, path: &Path) {
        match self.capture_frame(true).and_then(|frame| {
            let file = fs::File::create(path)
                .map_err(|err| render::ScreenshotError::Encode(err.to_string()))?;
            let mut encoder = png::Encoder::new(file, frame.size.w as u32, frame.size.h as u32);
            encoder.set_color(png::ColorType::Rgba);
            encoder.set_depth(png::BitDepth::Eight);
            let mut writer = encoder.write_header()
                .map_err(|err| render::ScreenshotError::Encode(err.to_string()))?;
            writer.write_image_data(&frame.rgba)
                .map_err(|err| render::ScreenshotError::Encode(err.to_string()))?;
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

#[cfg(test)]
mod direct_scanout_facts_tests;

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_support::TestServer;

    #[test]
    fn unsupported_dpms_is_not_advertised_and_cannot_pause_rendering() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        assert!(!server.state.backend.supports_output_power());
        assert!(!client.data.registry_interfaces.iter().any(|name|
            name == "zwlr_output_power_manager_v1"));
        // Prove the trusted client actually sees another privileged global.
        assert!(client.data.registry_interfaces.iter().any(|name|
            name == "zwlr_output_manager_v1"));
        // A stale internal flag must never stop physical rendering.
        let window = server.window(&mut client, 160, 120);
        let name = server.state.output.name();
        server.state.output_power.set_mode(&name, crate::handlers::output_power::PowerMode::Off);
        window.surface.frame(&client.queue.handle(), 101);
        window.surface.commit();
        server.roundtrip(&mut client);
        assert!(!client.data.overlay_frames.contains(&101));
        server.state.needs_redraw = true;
        server.state.render_frame();
        server.roundtrip(&mut client);
        assert!(client.data.overlay_frames.contains(&101), "stale flag must not strand a visible client");
        assert!(!server.state.primary_dirty);
    }

    #[test]
    fn maintenance_services_hidden_secondary_layer_without_a_render() {
        use wayland_protocols_wlr::layer_shell::v1::client::zwlr_layer_shell_v1::Layer;

        let mut server = TestServer::new();
        let outputs = headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)]).unwrap();
        server.state.add_extra_outputs(outputs);
        let mut client = server.connect();
        let output = client.data.output.clone().unwrap();
        let qh = client.queue.handle();
        let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
        let layer = client.data.layer_shell.as_ref().unwrap()
            .get_layer_surface(&surface, Some(&output), Layer::Top, "hidden-secondary".into(), &qh, ());
        layer.set_size(100, 30);
        surface.commit();
        server.roundtrip(&mut client);
        let serial = client.data.layer_configures.iter().find(|(role, ..)| role == &layer).unwrap().1;
        layer.ack_configure(serial);
        let buffer = server.buffer(&client, 100, 30);
        surface.attach(Some(&buffer), 0, 0);
        surface.commit();
        server.roundtrip(&mut client);
        assert_eq!(smithay::desktop::layer_map_for_output(&server.state.extra_outputs[0].output).layers().count(), 1);

        server.state.lock = LockState::Locked;
        surface.frame(&qh, 99);
        surface.commit();
        server.roundtrip(&mut client);
        assert!(!client.data.overlay_frames.contains(&99));
        server.state.service_occluded_frames();
        server.roundtrip(&mut client);
        assert!(client.data.overlay_frames.contains(&99));
    }

    #[test]
    fn presentation_refresh_is_bounded_by_protocol_field() {
        for rate in [None, Some(-1), Some(0), Some(1), Some(232)] {
            assert_eq!(refresh_for_rate(rate), Refresh::Unknown);
        }
        for rate in [233, 59_940, 60_000, 144_000, 240_000, i32::MAX] {
            let interval = frame_clock::FrameClock::interval_for(rate).unwrap();
            assert!(interval.as_nanos() <= u128::from(u32::MAX));
            assert_eq!(refresh_for_rate(Some(rate)), Refresh::fixed(interval));
        }
    }

    #[cfg(feature = "native-session")]
    #[test]
    fn primary_reconnect_retries_a_busy_modeset_and_an_inconclusive_probe() {
        use crate::drm_probe::plan::ConnectorStatus::Ready;
        let mut server = TestServer::new();
        let state = &mut server.state;
        let extras = headless::virtual_outputs(&state.output, &[((640, 480), 60_000)]).unwrap();
        state.add_extra_outputs(extras);
        state.primary_display_lost();
        state.primary_dirty = false;
        state.needs_redraw = false;

        // Feed the same parked state and probe results as the DRM callbacks.
        // A nonblocking modeset can fail without a second hotplug event.
        state.probe_primary_with(true, |_| Ok(Ready), |_, _| Err("EBUSY".into()));
        assert!(matches!(&state.backend, Backend::Headless(b) if b.recovery_pending && b.recovery.failures() == 1));
        state.probe_primary_with(true, |_| Err("unknown".into()), |_, _| unreachable!());
        assert!(matches!(&state.backend, Backend::Headless(b) if b.recovery_pending && b.recovery.failures() == 2));
        assert!(state.space.output_geometry(&state.output).is_none());
        assert!(!state.primary_dirty);

        state.probe_primary_with(true, |_| Ok(Ready), |_, _| Ok(()));
        assert!(matches!(&state.backend, Backend::Headless(b) if !b.recovery_pending && !b.failed()));
        assert!(state.space.output_geometry(&state.output).is_some());
        assert!(state.primary_dirty && state.needs_redraw);
    }

    #[cfg(feature = "native-session")]
    #[test]
    fn primary_reconnect_stops_on_disconnect_or_explicit_off() {
        use crate::drm_probe::plan::ConnectorStatus::{Disconnected, Ready};
        for (requested, status) in [(false, Disconnected), (true, Ready)] {
            let mut server = TestServer::new();
            let state = &mut server.state;
            state.primary_dirty = false;
            state.probe_primary_with(true, |_| Ok(Ready), |_, _| Err("EBUSY".into()));
            state.primary_off.requested = requested;
            state.probe_primary_with(true, |_| {
                assert!(!requested, "do not probe an explicitly disabled panel on retry");
                Ok(status)
            }, |_, _| panic!("must not light the panel"));
            assert!(matches!(&state.backend, Backend::Headless(b) if !b.recovery_pending && !b.failed()));
            assert!(!state.primary_dirty);
        }
    }

    #[cfg(feature = "native-session")]
    #[test]
    fn primary_reconnect_budget_protects_a_working_secondary_only() {
        use crate::drm_probe::plan::ConnectorStatus::Ready;
        for secondary in [false, true] {
            let mut server = TestServer::new();
            let state = &mut server.state;
            if secondary {
                let extras = headless::virtual_outputs(&state.output, &[((640, 480), 60_000)]).unwrap();
                state.add_extra_outputs(extras);
                state.primary_display_lost();
            }
            for _ in 0..=kms_recovery::MAX_ATTEMPTS {
                state.probe_primary_with(true, |_| Ok(Ready), |_, _| Err("EBUSY".into()));
            }
            let Backend::Headless(backend) = &state.backend else { unreachable!() };
            assert!(!backend.recovery_pending);
            assert_eq!(backend.failed(), !secondary);
            if secondary { assert!(!state.extra_outputs[0].backend.failed()); }
        }
    }

    #[test]
    fn stale_extra_kms_retry_cannot_mutate_resumed_output() {
        let mut server = TestServer::new();
        let outputs = headless::virtual_outputs(&server.state.output, &[((640, 480), 144_000)]).unwrap();
        server.state.add_extra_outputs(outputs);
        let state = &mut server.state;
        let target = KmsTarget::Extra(state.extra_outputs[0].output.name());
        state.extra_outputs[0].dirty = false;
        state.kms_fault(target.clone(), "new session fault");
        let current = state.extra_outputs[0].backend.kms_generation();
        let output = state.extra_outputs[0].output.clone();
        state.retry_kms(&target, &output, current.wrapping_sub(1));
        let replacement = headless::virtual_outputs(&state.output, &[((640, 480), 144_000)]).unwrap();
        let same_name = replacement.into_iter().next().unwrap().output;
        assert_eq!(same_name.name(), output.name());
        state.retry_kms(&target, &same_name, current);
        let extra = &state.extra_outputs[0];
        assert!(!extra.dirty);
        assert!(extra.backend.recovery_pending);
        assert_eq!(extra.backend.recovery.failures(), 1);
    }

    #[test]
    fn secondary_virtual_failure_retries_without_stopping_or_confirming_lock() {
        let mut server = TestServer::new();
        let outputs = headless::virtual_outputs(&server.state.output, &[((640, 480), 144_000)]).unwrap();
        server.state.add_extra_outputs(outputs);
        let mut locker = server.connect();
        let _lock = locker.data.lock_manager.as_ref().unwrap().lock(&locker.queue.handle(), ());
        server.roundtrip(&mut locker);
        let output = server.state.extra_outputs[0].output.clone();
        let mode = output.current_mode().unwrap();

        output.delete_mode(mode);
        server.state.render_virtual(0);
        assert!(server.state.extra_outputs[0].dirty);
        assert!(!server.state.extra_outputs[0].backend.failed());
        assert!(matches!(&server.state.backend, Backend::Headless(backend) if !backend.failed()));
        server.state.render_frame();
        server.roundtrip(&mut locker);
        assert!(!locker.data.locked, "primary alone cannot confirm a failed secondary");

        output.change_current_state(Some(mode), None, None, None);
        server.state.render_virtual(0);
        server.roundtrip(&mut locker);
        assert!(locker.data.locked, "both outputs must submit protected content");
        assert!(!server.state.extra_outputs[0].dirty);
    }

    #[test]
    fn secondary_output_keeps_its_own_direct_scanout_state() {
        let mut server = TestServer::new();
        let outputs = headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)]).unwrap();
        server.state.add_extra_outputs(outputs);
        let mut client = server.connect();
        let extra = server.state.extra_outputs[0].output.clone();
        let window = server.window(&mut client, 200, 150);
        server.state.activate_window(&window.window);
        server.state.set_fullscreen_on(&window.window, true, Some(&extra));
        assert_eq!(server.state.fullscreen_window_on(&extra), Some(window.window.clone()));
        // Both outputs claim direct scanout from an earlier frame.
        if let Backend::Headless(backend) = &mut server.state.backend { backend.direct_scanout = true; }
        server.state.extra_outputs[0].backend.direct_scanout = true;

        window.surface.frame(&client.queue.handle(), 7);
        window.surface.commit();
        server.roundtrip(&mut client);
        server.state.extra_outputs[0].dirty = true;
        server.state.render_virtual(0);
        server.roundtrip(&mut client);

        // A virtual output has no KMS plane: the secondary frame is
        // composited as before and only its own flag follows that frame.
        assert!(!server.state.extra_outputs[0].backend.direct_scanout);
        assert!(!server.state.extra_outputs[0].dirty);
        assert!(!server.state.extra_outputs[0].backend.failed());
        assert!(matches!(&server.state.backend, Backend::Headless(backend) if backend.direct_scanout),
            "a secondary frame must not touch the primary output's state");
        assert!(client.data.overlay_frames.contains(&7), "the fullscreen client still gets its frame callback");
        let json = server.state.handle_ipc_request(crate::ipc::IpcRequest::Outputs);
        assert_eq!(json.matches("\"direct_scanout\":true").count(), 1, "{json}");
        assert_eq!(json.matches("\"direct_scanout\":false").count(), 1, "{json}");
    }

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
