// SPDX-License-Identifier: GPL-3.0-or-later
//! Headless backend: one virtual output rendered on the CPU with pixman.
//!
//! Used by automated tests and screenshots on machines without a session or
//! GPU. There is no input device; clients still get a seat with keyboard,
//! pointer and touch capabilities.

use std::{path::Path, time::{Duration, Instant}};

use smithay::{
    backend::{
        allocator::{dmabuf::Dmabuf, Fourcc},
        egl::{native::EGLSurfacelessDisplay, EGLContext, EGLDevice, EGLDisplay},
        renderer::{
            damage::OutputDamageTracker, element::RenderElementStates, pixman::PixmanRenderer,
            gles::{GlesRenderbuffer, GlesRenderer}, Bind, ExportMem, ImportAll, ImportDma, ImportMem, ImportMemWl, Offscreen, Renderer, Texture,
        },
    },
    output::{Mode, Output, PhysicalProperties, Subpixel},
    reexports::{
        calloop::{
            timer::{TimeoutAction, Timer},
            generic::Generic, Interest, LoopHandle, Mode as EventMode, PostAction, RegistrationToken,
        },
        pixman::Image,
    },
    utils::{Physical, Rectangle, Size, Transform},
    wayland::dmabuf::DmabufFeedbackBuilder,
};

use super::{buffer_age::BufferAges, kms_recovery::RecoveryBudget, Backend, PendingPresentation};
use crate::{drm_probe::{plan::OfferedMode, FlipCompletion, VkmsOutput}, render, state::State};
#[cfg(feature = "native-session")]
use crate::drm_probe::client_scanout::ClientScanout;
#[cfg(feature = "native-session")]
use crate::drm_probe::plan::{fallback_mode, ConnectorStatus, FallbackReason, ModeSpec, ModeWish};

/// A display mode chosen after the display stopped offering the previous one.
#[cfg(feature = "native-session")]
#[derive(Debug, Clone, Copy)]
pub(crate) struct ModeRefit {
    pub(crate) previous: ModeSpec,
    pub(crate) chosen: ModeSpec,
    pub(crate) reason: FallbackReason,
}

/// The target is declared before the renderer so GPU storage is dropped first.
enum RenderTarget {
    Pixman { image: Image<'static, 'static>, renderer: PixmanRenderer },
    Gles { image: GlesRenderbuffer, renderer: GlesRenderer },
    GlesDirect { images: Option<[Dmabuf; 2]>, renderer: GlesRenderer },
}

pub struct HeadlessBackend {
    target: RenderTarget,
    damage_tracker: OutputDamageTracker,
    /// How old each direct scanout buffer is in `damage_tracker` frames.
    buffer_ages: BufferAges<2>,
    vkms: Option<VkmsOutput>,
    /// Opt-in software ramp size (`MARSHMALLOW_VIRTUAL_GAMMA`) for non-KMS outputs; the ramp is accepted but never scanned out.
    virtual_gamma: Option<usize>,
    kms_source: Option<RegistrationToken>,
    kms_generation: u64,
    suspended_mode: Option<smithay::reexports::drm::control::Mode>,
    /// The connector the output was driving when the session paused. Resume
    /// goes back to the same display even when it was opened with `auto`.
    #[cfg_attr(not(feature = "native-session"), allow(dead_code))]
    suspended_connector: Option<String>,
    /// Keep the last advertised inventory while libseat has released the DRM fd.
    #[cfg(feature = "native-session")]
    suspended_modes: Option<Vec<OfferedMode>>,
    pub(super) pending_presentation: Option<PendingPresentation>,
    fatal: bool,
    watchdog_armed: bool,
    /// Consecutive scanout faults since the last presented frame.
    pub(super) recovery: RecoveryBudget,
    /// A recovery timer is armed; nothing is drawn until it fires.
    pub(super) recovery_pending: bool,
    pacer: FramePacer,
    /// Last frame's direct-scanout planner verdict (telemetry only).
    pub(crate) direct_scanout: bool,
    /// Dmabuf feedback with this output's own scanout tranche. Used for a
    /// secondary output; the primary's feedback lives in `State`.
    scanout_feedback: super::output_features::OutputScanoutFeedback,
}

/// Independent demand-driven clock. A clean output has no timer armed.
/// Pace actual starts rather than replaying missed vblanks after a stall.
struct FramePacer {
    period: Duration,
    last_start: Option<Instant>,
    armed: bool,
}

impl FramePacer {
    fn new(refresh_millihertz: i32) -> Self {
        debug_assert!(refresh_millihertz > 0);
        Self {
            period: Duration::from_nanos(1_000_000_000_000u64.div_ceil(refresh_millihertz as u64)),
            last_start: None,
            armed: false,
        }
    }

    fn deadline(&mut self, now: Instant, dirty: bool) -> Option<Instant> {
        if !dirty || self.armed { return None; }
        self.armed = true;
        Some(self.last_start.and_then(|start| start.checked_add(self.period)).map_or(now, |next| next.max(now)))
    }

    fn start(&mut self, now: Instant) {
        self.armed = false;
        self.last_start = Some(now);
    }

    fn not_before(&self, now: Instant) -> Option<Instant> {
        self.last_start.and_then(|last| last.checked_add(self.period)).filter(|deadline| *deadline > now)
    }
}

impl HeadlessBackend {
    fn ready_for_frame(&self) -> bool {
        !self.failed() && !self.is_suspended() && !self.busy() && !self.halted()
    }

    fn start_scheduled_frame(&mut self) -> Result<(), TimeoutAction> {
        // A pause, park or recovery can race an armed timer. Leave the dirty
        // request intact and pace the retry from the last actual frame.
        if !self.ready_for_frame() {
            self.pacer.armed = false;
            return Err(TimeoutAction::Drop);
        }
        let now = Instant::now();
        if let Some(deadline) = self.pacer.not_before(now) {
            return Err(TimeoutAction::ToInstant(deadline));
        }
        self.pacer.start(now);
        Ok(())
    }

    /// Schedule a single demand-driven frame; KMS completion releases a busy output.
    pub fn schedule_redraw(&mut self, handle: &LoopHandle<'static, State>) {
        if !self.ready_for_frame() { return; }
        let Some(deadline) = self.pacer.deadline(Instant::now(), true) else { return };
        if let Err(err) = handle.insert_source(Timer::from_deadline(deadline), |_, _, state| {
            let Backend::Headless(backend) = &mut state.backend else { return TimeoutAction::Drop };
            if let Err(action) = backend.start_scheduled_frame() { return action; }
            state.fanout_redraw();
            if state.primary_dirty { state.render_frame(); }
            if let Err(err) = schedule_virtual_frames(state) { state.fail_kms(&err); }
            TimeoutAction::Drop
        }) {
            self.pacer.armed = false;
            tracing::warn!(%err, "cannot schedule headless frame");
        }
    }

    #[cfg(test)]
    pub fn renderer(&mut self) -> &mut PixmanRenderer {
        match &mut self.target {
            RenderTarget::Pixman { renderer, .. } => renderer,
            _ => panic!("test requires a pixman renderer"),
        }
    }

    /// Preserve close snapshots in storage owned by the active renderer.
    pub fn capture_close_texture(&mut self, window: &smithay::desktop::Window,
        size: smithay::utils::Size<i32, smithay::utils::Logical>,
        decoration: Option<crate::snapshot::CloseDecoration<'_>>,
    ) -> Result<crate::snapshot::CloseTexture, String> {
        match &mut self.target {
            RenderTarget::Pixman { renderer, .. } => crate::snapshot::CloseTexture::capture_pixman(renderer, window, size, decoration),
            RenderTarget::Gles { renderer, .. } | RenderTarget::GlesDirect { renderer, .. } =>
                crate::snapshot::CloseTexture::capture_gles(renderer, window, size, decoration),
        }
    }

    pub fn capture_rgba(&mut self, scene: &render::Scene<'_>) -> Result<render::CapturedFrame, render::ScreenshotError> {
        match &mut self.target {
            RenderTarget::Pixman { renderer, .. } => render::capture_rgba::<_, Image<'static, 'static>>(renderer, scene),
            RenderTarget::Gles { renderer, .. } | RenderTarget::GlesDirect { renderer, .. } => render::capture_rgba::<_, GlesRenderbuffer>(renderer, scene),
        }
    }

    pub fn capture_recording(&mut self, scene: &render::Scene<'_>,
        pixman: &mut Option<render::CaptureTarget<Image<'static, 'static>>>,
        gles: &mut Option<render::CaptureTarget<GlesRenderbuffer>>,
    ) -> Result<Option<render::CapturedFrame>, render::ScreenshotError> {
        match &mut self.target {
            RenderTarget::Pixman { renderer, .. } => render::capture_rgba_cached(renderer, scene, pixman),
            RenderTarget::Gles { renderer, .. } | RenderTarget::GlesDirect { renderer, .. } => render::capture_rgba_cached(renderer, scene, gles),
        }
    }
    /// Bring this backend's retained screencopy target up to date.
    pub fn capture_screencopy(&mut self, scene: &render::Scene<'_>,
        pixman: &mut Option<render::screencopy_target::ScreencopyTarget<Image<'static, 'static>>>,
        gles: &mut Option<render::screencopy_target::ScreencopyTarget<GlesRenderbuffer>>,
    ) -> Result<(), render::ScreenshotError> {
        match &mut self.target {
            RenderTarget::Pixman { renderer, .. } => render::screencopy_target::refresh(renderer, scene, pixman),
            RenderTarget::Gles { renderer, .. } | RenderTarget::GlesDirect { renderer, .. } =>
                render::screencopy_target::refresh(renderer, scene, gles),
        }
    }
    /// Bring a retained capture of one toplevel window up to date.
    pub fn capture_toplevel(&mut self, window: &smithay::desktop::Window, scale: f64,
        pixman: &mut Option<render::screencopy_target::ScreencopyTarget<Image<'static, 'static>>>,
        gles: &mut Option<render::screencopy_target::ScreencopyTarget<GlesRenderbuffer>>,
    ) -> Result<(), render::ScreenshotError> {
        match &mut self.target {
            RenderTarget::Pixman { renderer, .. } => render::screencopy_target::refresh_window(renderer, window, scale, pixman),
            RenderTarget::Gles { renderer, .. } | RenderTarget::GlesDirect { renderer, .. } =>
                render::screencopy_target::refresh_window(renderer, window, scale, gles),
        }
    }
    /// Read the retained screencopy target back for an SHM client.
    pub fn screencopy_read_back(&mut self,
        pixman: &mut Option<render::screencopy_target::ScreencopyTarget<Image<'static, 'static>>>,
        gles: &mut Option<render::screencopy_target::ScreencopyTarget<GlesRenderbuffer>>,
    ) -> Result<(), render::ScreenshotError> {
        match &mut self.target {
            RenderTarget::Pixman { renderer, .. } => render::screencopy_target::read_back(renderer, pixman),
            RenderTarget::Gles { renderer, .. } | RenderTarget::GlesDirect { renderer, .. } =>
                render::screencopy_target::read_back(renderer, gles),
        }
    }

    /// Copy part of the retained screencopy target into a client dmabuf.
    pub fn screencopy_blit(&mut self,
        gles: &mut Option<render::screencopy_target::ScreencopyTarget<GlesRenderbuffer>>,
        dmabuf: &mut Dmabuf,
        region: smithay::utils::Rectangle<i32, smithay::utils::Buffer>,
    ) -> Result<(), render::ScreenshotError> {
        match &mut self.target {
            RenderTarget::Pixman { .. } =>
                Err(render::ScreenshotError::Render("dmabuf capture needs the GLES renderer".into())),
            RenderTarget::Gles { renderer, .. } | RenderTarget::GlesDirect { renderer, .. } =>
                render::screencopy_target::blit_to_dmabuf(renderer, gles, dmabuf, region),
        }
    }

    /// Dmabuf formats capture clients may use; empty for pixman.
    pub fn dmabuf_capture_info(&self) -> render::screencopy_target::DmabufCaptureInfo {
        match &self.target {
            RenderTarget::Pixman { .. } => Default::default(),
            RenderTarget::Gles { renderer, .. } | RenderTarget::GlesDirect { renderer, .. } =>
                render::screencopy_target::dmabuf_capture_info(renderer),
        }
    }

    pub fn is_kms(&self) -> bool {
        self.vkms.is_some() || self.is_suspended()
    }

    /// Prepare the actual backing storage before changing a virtual output's
    /// advertised mode. Physical/leased/VKMS targets require a real modeset.
    pub(crate) fn prepare_virtual_mode(&mut self, current: Option<Mode>, mode: Mode) -> Result<(), String> {
        if self.is_kms() || self.failed() {
            return Err("backend does not own a resizable virtual target".into());
        }
        let period = super::frame_clock::FrameClock::interval_for(mode.refresh)
            .ok_or("invalid virtual refresh")?;
        let pixels = i64::from(mode.size.w) * i64::from(mode.size.h);
        // The same 16-million-pixel budget as capture. Avoid allocating an
        // unbounded replacement while the previous framebuffer is still live.
        if mode.size.w <= 0 || mode.size.h <= 0 || !(1..=16_000_000).contains(&pixels) {
            return Err("virtual output mode exceeds 16 million pixels".into());
        }
        if current.map(|old| old.size) != Some(mode.size) {
            let size = mode.size.to_logical(1).to_buffer(1, Transform::Normal);
            match &mut self.target {
                RenderTarget::Pixman { renderer, image } => {
                    let next = renderer.create_buffer(Fourcc::Argb8888, size).map_err(|err| err.to_string())?;
                    *image = next;
                }
                RenderTarget::Gles { renderer, image } => {
                    let next = renderer.create_buffer(Fourcc::Abgr8888, size).map_err(|err| err.to_string())?;
                    *image = next;
                }
                RenderTarget::GlesDirect { .. } => return Err("direct scanout target cannot resize here".into()),
            }
        }
        // Keep an already armed timer's ownership. Its callback rechecks the
        // new period before rendering, avoiding duplicate timers or a burst.
        self.pacer.period = period;
        Ok(())
    }

    pub fn is_native(&self) -> bool {
        self.is_suspended() || self.vkms.as_ref().is_some_and(VkmsOutput::is_native)
    }

    pub fn is_suspended(&self) -> bool {
        self.suspended_mode.is_some()
    }

    /// Cached connector modes for output management. An empty native list is authoritative.
    pub(crate) fn native_mode_choices(&self) -> Option<Vec<OfferedMode>> {
        #[cfg(feature = "native-session")]
        {
            self.vkms.as_ref().filter(|kms| kms.is_native()).map(VkmsOutput::offered_mode_choices)
                .or_else(|| self.suspended_modes.clone())
        }
        #[cfg(not(feature = "native-session"))]
        { None }
    }

    #[cfg(feature = "native-session")]
    pub fn suspend_native(&mut self, handle: &LoopHandle<'static, State>) -> Result<(), String> {
        if self.is_suspended() { return Ok(()); }
        let output = self.vkms.as_mut().filter(|output| output.is_native()).ok_or("missing native output")?;
        self.suspended_mode = Some(output.drm_mode());
        self.suspended_connector = Some(output.connector_name().to_owned());
        self.suspended_modes = Some(output.offered_mode_choices());
        // The generation bump also invalidates an armed recovery timer: the
        // resume path builds a fresh output with a full modeset anyway.
        self.kms_generation = self.kms_generation.wrapping_add(1);
        self.recovery_pending = false;
        self.recovery.record_success();
        if let Some(token) = self.kms_source.take() { handle.remove(token); }
        self.pending_presentation = None;
        // Pause has already been acknowledged by Smithay/libseat. Do not
        // modeset, wait for an old flip, or reuse any old scanout target.
        output.pause_native();
        let RenderTarget::GlesDirect { images, .. } = &mut self.target else {
            return Err("native output is not a direct GLES target".into());
        };
        *images = None;
        drop(self.vkms.take());
        Ok(())
    }

    #[cfg(feature = "native-session")]
    pub fn resume_native(&mut self, session: &smithay::backend::session::libseat::LibSeatSession,
        path: &Path, connector: &str, gbm: bool, output: &Output, handle: &LoopHandle<'static, State>) -> Result<(), String> {
        let Some(mode) = self.suspended_mode else { return Ok(()); };
        let RenderTarget::GlesDirect { images, renderer } = &mut self.target else {
            return Err("native resume requires direct GLES".into());
        };
        // Keep the existing EGL context (and advertised DMA-BUF formats), but
        // obtain a fresh broker fd and freshly initialized scanout buffers.
        renderer.cleanup_texture_cache().map_err(|err| err.to_string())?;
        // The CRTC was ours before the VT switch; whatever the other VT left on it
        // (fbcon, a greeter, another compositor) is replaced by a full modeset.
        // Reopen the connector this output used at pause time, which may differ
        // from the configured one after a hot-plug fallback.
        let connector = self.suspended_connector.as_deref().unwrap_or(connector);
        let kms = VkmsOutput::open_native(session, path, connector, gbm.then_some(&mut *renderer), Some(mode), true)?;
        let mut targets = kms.export_targets().map_err(|err| err.to_string())?;
        for target in &mut targets {
            let _binding = renderer.bind(target).map_err(|err| err.to_string())?;
        }
        let file = kms.event_file().map_err(|err| err.to_string())?;
        let token = register_kms_source(handle, file, self.kms_generation)?;
        *images = Some(targets);
        self.vkms = Some(kms);
        self.kms_source = Some(token);
        self.suspended_mode = None;
        self.suspended_connector = None;
        self.suspended_modes = None;
        self.reset_damage(output);
        Ok(())
    }

    /// Bring a secondary output back after the primary has resumed. It is
    /// opened again on the primary's fresh DRM file, with the same display,
    /// the same mode and its own EGL context, and fresh scanout buffers.
    #[cfg(feature = "native-session")]
    pub fn resume_native_extra(&mut self, primary: &HeadlessBackend, output: &Output) -> Result<(), String> {
        let Some(mode) = self.suspended_mode else { return Ok(()); };
        let connector = self.suspended_connector.clone().ok_or("suspended output lost its connector name")?;
        let primary = primary.vkms.as_ref().filter(|kms| kms.is_native()).ok_or("primary output has not resumed")?;
        let RenderTarget::GlesDirect { images, renderer } = &mut self.target else {
            return Err("native resume requires direct GLES".into());
        };
        renderer.cleanup_texture_cache().map_err(|err| err.to_string())?;
        let kms = VkmsOutput::open_native_extra(primary, &connector, primary.uses_gbm().then_some(&mut *renderer), Some(mode))?;
        let mut targets = kms.export_targets().map_err(|err| err.to_string())?;
        for target in &mut targets {
            let _binding = renderer.bind(target).map_err(|err| err.to_string())?;
        }
        *images = Some(targets);
        self.vkms = Some(kms);
        self.suspended_mode = None;
        self.suspended_connector = None;
        self.suspended_modes = None;
        self.reset_damage(output);
        Ok(())
    }

    /// Light this output's display with another mode it offers, keeping the
    /// EGL context, the wl_output and the DRM event reader. On `Err` the bool
    /// says whether the output is left without a usable scanout: when the
    /// previous mode could be restored, the output keeps drawing.
    #[cfg(feature = "native-session")]
    pub fn switch_native_mode(&mut self, output: &Output, spec: ((i32, i32), i32)) -> Result<(), (bool, String)> {
        self.change_native_mode(output, spec, false)
    }

    /// The display is connected but no longer offers the mode this output
    /// was lit with: light it with the mode [`fallback_mode`] picks from the
    /// modes it offers now, keeping the wl_output. A parked output is lit
    /// again. `Ok(None)`: the display offers no mode this backend can drive.
    /// Errors are those of [`Self::switch_native_mode`].
    #[cfg(feature = "native-session")]
    pub(crate) fn refit_native_mode(&mut self, output: &Output, configured: Option<ModeWish>) -> Result<Option<ModeRefit>, (bool, String)> {
        let kms = self.vkms.as_ref().filter(|kms| kms.is_native()).ok_or((false, "not a native display".to_owned()))?;
        let previous = kms.mode();
        let Some((chosen, reason)) = fallback_mode(previous, configured, &kms.offered_mode_choices()) else {
            return Ok(None);
        };
        // Same size and refresh with new timings still needs a modeset.
        self.change_native_mode(output, chosen, true)?;
        Ok(Some(ModeRefit { previous, chosen, reason }))
    }

    #[cfg(feature = "native-session")]
    fn change_native_mode(&mut self, output: &Output, spec: ((i32, i32), i32), force: bool) -> Result<(), (bool, String)> {
        let kms = self.vkms.as_ref().filter(|kms| kms.is_native()).ok_or((false, "not a native display".to_owned()))?;
        if !force && kms.mode() == spec { return Ok(()); }
        if !kms.offered_mode_specs().contains(&spec) {
            return Err((false, "the display does not offer that mode".into()));
        }
        let gbm = kms.uses_gbm();
        let RenderTarget::GlesDirect { images, renderer } = &mut self.target else {
            return Err((false, "native output is not a direct GLES target".into()));
        };
        renderer.cleanup_texture_cache().map_err(|err| (false, err.to_string()))?;
        let kms = self.vkms.take().ok_or((false, "missing KMS output".to_owned()))?;
        // The old scanout buffers are freed with the old KMS state.
        *images = None;
        self.pending_presentation = None;
        let (kms, outcome) = match kms.switch_mode(spec, gbm.then_some(&mut *renderer)) {
            Ok(kms) => (kms, Ok(())),
            Err((Some(kms), err)) => (kms, Err(err)),
            Err((None, err)) => return Err((true, err)),
        };
        let targets = kms.export_targets().map_err(|err| err.to_string()).and_then(|mut targets| {
            for target in &mut targets {
                let _binding = renderer.bind(target).map_err(|err| err.to_string())?;
            }
            Ok(targets)
        });
        let (size, refresh) = kms.mode();
        self.vkms = Some(kms);
        match targets {
            Ok(targets) => *images = Some(targets),
            Err(err) => return Err((true, err)),
        }
        if let Some(period) = super::frame_clock::FrameClock::interval_for(refresh) {
            self.pacer.period = period;
        }
        self.recovery_pending = false;
        self.recovery.record_success();
        output.change_current_state(Some(Mode { size: size.into(), refresh }), None, None, None);
        self.reset_damage(output);
        outcome.map_err(|err| (false, err))
    }

    /// Kernel connector name of the display this output drives.
    #[cfg(feature = "native-session")]
    pub fn connector_name(&self) -> Option<&str> {
        match &self.vkms {
            Some(kms) => Some(kms.connector_name()),
            None => self.suspended_connector.as_deref(),
        }
    }

    #[cfg(feature = "native-session")]
    pub fn crtc_id(&self) -> Option<u32> {
        self.vkms.as_ref().map(|output| output.crtc().into())
    }

    #[cfg(feature = "native-session")]
    pub(crate) fn connector_inventory(&self) -> Result<crate::drm_probe::ConnectorInventory, String> {
        self.vkms.as_ref().ok_or("missing KMS output")?.connector_inventory()
    }

    #[cfg(feature = "native-session")]
    pub fn pause_native(&mut self) {
        if let Some(output) = &mut self.vkms {
            output.pause_native();
        }
    }

    pub fn is_leased(&self) -> bool {
        self.vkms.as_ref().is_some_and(VkmsOutput::is_leased)
    }

    pub(crate) fn plane_formats(&self) -> &[(u32, u64)] {
        self.vkms.as_ref().map_or(&[], VkmsOutput::plane_formats)
    }

    /// Dmabuf feedback whose scanout tranche targets this output's own
    /// primary plane on its own KMS device. Rebuilt when that device, the
    /// mode or the plane formats change; `None` unless the output is a
    /// native KMS output rendered with GLES.
    pub(crate) fn scanout_feedback(&mut self) -> Option<&super::ScanoutFeedback> {
        let renderer = match &self.target {
            RenderTarget::Gles { renderer, .. } | RenderTarget::GlesDirect { renderer, .. } => Some(renderer),
            RenderTarget::Pixman { .. } => None,
        };
        let kms = self.vkms.as_ref().filter(|kms| kms.is_native());
        let key = renderer.and(kms).and_then(|kms| Some(super::output_features::ScanoutFeedbackKey {
            kms_node: kms.kms_node()?,
            mode: kms.mode(),
            plane_formats: super::output_features::plane_formats_key(kms.plane_formats()),
        }));
        let plane_formats = kms.map_or(&[][..], VkmsOutput::plane_formats);
        self.scanout_feedback.get(
            key,
            || renderer.and_then(|renderer| EGLDevice::device_for_display(renderer.egl_context().display())
                .and_then(|device| device.try_get_render_node()).ok().flatten()),
            || renderer.map(|renderer| renderer.dmabuf_formats()),
            plane_formats,
        )
    }

    /// Offer the fullscreen client's own buffer to the primary plane of a
    /// native GBM output. `Ok(None)` means nothing was queued and the frame
    /// has to be composited as usual.
    #[cfg(feature = "native-session")]
    pub(crate) fn scanout_client(&mut self, dmabuf: &Dmabuf, key: u64, hold: Box<dyn std::any::Any>)
        -> Result<Option<ClientScanout>, String>
    {
        if !matches!(self.target, RenderTarget::GlesDirect { .. }) { return Ok(None); }
        let Some(vkms) = self.vkms.as_mut().filter(|vkms| vkms.is_native() && vkms.uses_gbm()) else { return Ok(None); };
        match vkms.present_client(dmabuf, key, hold).map_err(|err| err.to_string())? {
            ClientScanout::Declined => Ok(None),
            ClientScanout::Queued => {
                // Our own scanout buffers fall behind the screen while the
                // client's buffer is shown; draw the next composited frame in full.
                self.buffer_ages.invalidate();
                Ok(Some(ClientScanout::Queued))
            }
            ClientScanout::Unchanged => Ok(Some(ClientScanout::Unchanged)),
        }
    }

    pub fn vrr_capable(&self) -> bool {
        self.vkms.as_ref().is_some_and(VkmsOutput::vrr_capable)
    }

    pub fn vrr_enabled(&self) -> bool {
        self.vkms.as_ref().is_some_and(VkmsOutput::vrr_enabled)
    }

    pub fn set_vrr(&mut self, on: bool) -> Result<(), String> {
        self.vkms.as_mut().ok_or("backend has no KMS output")?.set_vrr(on).map_err(|err| err.to_string())
    }

    pub(crate) fn hw_cursor_caps(&self) -> Option<crate::drm_probe::cursor_plane::CursorPlaneCaps> {
        self.vkms.as_ref().and_then(VkmsOutput::hw_cursor_caps)
    }

    pub(crate) fn show_hw_cursor(&mut self, key: u64, pixels: &[u8], size: (u32, u32), hotspot: (u32, u32), position: (i32, i32)) -> Result<(), String> {
        self.vkms.as_mut().ok_or("backend has no KMS output")?
            .show_hw_cursor(key, pixels, size, hotspot, position).map_err(|err| err.to_string())
    }

    pub(crate) fn hide_hw_cursor(&mut self) {
        if let Some(output) = &mut self.vkms {
            output.hide_hw_cursor();
        }
    }

    /// Parked (display unplugged) or waiting for a recovery retry. Input and
    /// clients keep running; only this output stops drawing.
    pub fn halted(&self) -> bool {
        self.recovery_pending || self.parked()
    }

    pub fn parked(&self) -> bool {
        self.vkms.as_ref().is_some_and(VkmsOutput::is_parked)
    }

    pub(super) fn kms_generation(&self) -> u64 {
        self.kms_generation
    }

    /// A flip did not complete in time: drop it so the retry re-commits the mode.
    pub(super) fn abandon_flip(&mut self) {
        self.pending_presentation = None;
        if let Some(output) = &mut self.vkms { output.abandon_flip(); }
    }

    /// Re-commit the mode when the last fault left the output unusable, and
    /// redraw everything into buffers whose contents are no longer tracked.
    pub(super) fn recover_kms(&mut self, output: &Output) -> Result<(), String> {
        let vkms = self.vkms.as_mut().ok_or("missing KMS output")?;
        if vkms.is_poisoned() {
            vkms.reactivate().map_err(|err| err.to_string())?;
        }
        self.pending_presentation = None;
        self.reset_damage(output);
        Ok(())
    }

    /// The system woke from sleep: commit the mode again with the last
    /// presented buffer, whatever state the kernel restored, and drop the
    /// frame that was waiting for a flip before the suspend.
    #[cfg(feature = "native-session")]
    pub(super) fn refresh_after_sleep(&mut self, output: &Output) -> Result<(), String> {
        let vkms = self.vkms.as_mut().filter(|kms| kms.is_native()).ok_or("missing native KMS output")?;
        vkms.reactivate().map_err(|err| err.to_string())?;
        self.pending_presentation = None;
        self.reset_damage(output);
        Ok(())
    }

    /// The display came back: turn the CRTC on again with the same mode.
    #[cfg(feature = "native-session")]
    pub(super) fn unpark_kms(&mut self, output: &Output) -> Result<(), String> {
        self.vkms.as_mut().ok_or("missing KMS output")?.reactivate().map_err(|err| err.to_string())?;
        self.recovery.record_success();
        self.reset_damage(output);
        Ok(())
    }

    #[cfg(feature = "native-session")]
    pub(super) fn park_kms(&mut self) {
        self.pending_presentation = None;
        self.recovery.record_success();
        if let Some(output) = &mut self.vkms { output.park(); }
    }

    /// Probe the display again; see [`VkmsOutput::reprobe_native_connector`].
    #[cfg(feature = "native-session")]
    pub(crate) fn reprobe_native_connector(&mut self) -> Result<ConnectorStatus, String> {
        self.vkms.as_mut().ok_or("missing KMS output")?.reprobe_native_connector()
    }

    /// The EDID identity of the display this backend drives right now, if
    /// it has one. `None` while the KMS output is closed (a VT switch).
    pub(crate) fn monitor_identity(&self) -> Option<&crate::edid::MonitorIdentity> {
        self.vkms.as_ref().and_then(VkmsOutput::monitor_identity)
    }

    pub fn mark_failed(&mut self) {
        self.fatal = true;
        self.pending_presentation = None;
    }

    pub fn failed(&self) -> bool {
        self.fatal
    }

    pub(super) fn dispatch_lease(&mut self) -> Result<(), String> {
        self.vkms.as_mut().ok_or("missing KMS output")?.dispatch_lease()
    }

    pub(super) fn busy(&self) -> bool {
        self.vkms.as_ref().is_some_and(VkmsOutput::busy)
    }

    pub(super) fn timed_out(&self) -> bool {
        self.vkms.as_ref().is_some_and(|vkms| vkms.timed_out(Instant::now()))
    }

    pub(super) fn read_flip_events(&self) -> Result<Vec<smithay::reexports::drm::control::PageFlipEvent>, String> {
        self.vkms.as_ref().ok_or("missing DRM device")?.read_flip_events().map_err(|err| err.to_string())
    }

    pub(super) fn matches_crtc(&self, event: &smithay::reexports::drm::control::PageFlipEvent) -> bool {
        self.vkms.as_ref().is_some_and(|output| output.crtc() == event.crtc)
    }

    pub(super) fn complete_event(&mut self, event: &smithay::reexports::drm::control::PageFlipEvent) -> Result<Option<FlipCompletion>, String> {
        self.vkms.as_mut().ok_or("missing DRM output")?.complete_event(event).map_err(|err| err.to_string())
    }

    pub(super) fn receive_completion(&mut self) -> Result<Option<FlipCompletion>, String> {
        match self.vkms.as_mut() {
            Some(vkms) => vkms.receive_completion().map_err(|err| err.to_string()),
            None => Err("DRM event on non-VKMS backend".into()),
        }
    }

    pub fn is_gles(&self) -> bool {
        matches!(&self.target, RenderTarget::Gles { .. } | RenderTarget::GlesDirect { .. })
    }

    pub fn import_dmabuf(&mut self, dmabuf: &Dmabuf) -> bool {
        match &mut self.target {
            RenderTarget::Gles { renderer, .. } | RenderTarget::GlesDirect { renderer, .. } => renderer.import_dmabuf(dmabuf, None).is_ok(),
            RenderTarget::Pixman { .. } => false,
        }
    }

    pub fn capture(&mut self, scene: &render::Scene<'_>, path: &Path) -> Result<Size<i32, Physical>, render::ScreenshotError> {
        match &mut self.target {
            RenderTarget::Pixman { renderer, .. } => render::capture_png::<_, Image<'static, 'static>>(renderer, scene, path),
            RenderTarget::Gles { renderer, .. } | RenderTarget::GlesDirect { renderer, .. } => render::capture_png::<_, GlesRenderbuffer>(renderer, scene, path),
        }
    }

    pub fn reset_damage(&mut self, output: &Output) {
        self.damage_tracker = OutputDamageTracker::from_output(output);
        self.buffer_ages.invalidate();
    }

    pub fn gamma_length(&self) -> Option<usize> {
        match &self.vkms {
            Some(output) => output.gamma_length(),
            None => self.virtual_gamma,
        }
    }

    pub fn set_gamma(&self, red: &[u16], green: &[u16], blue: &[u16]) -> Result<(), String> {
        match &self.vkms {
            Some(output) => output.set_gamma(red, green, blue).map_err(|err| err.to_string()),
            None if self.virtual_gamma.is_some() => Ok(()),
            None => Err("backend has no gamma-capable scanout".into()),
        }
    }

    pub fn dpms_supported(&self) -> bool {
        self.vkms.as_ref().is_some_and(|output| output.dpms_supported())
    }

    pub fn set_dpms(&self, on: bool) -> Result<(), String> {
        match &self.vkms {
            Some(output) => output.set_dpms(on).map_err(|err| err.to_string()),
            None => Err("backend has no DPMS-capable scanout".into()),
        }
    }

    pub fn render(&mut self, scene: &render::Scene<'_>, force_redraw: bool) -> Result<Option<RenderElementStates>, String> {
        match &mut self.target {
            RenderTarget::Pixman { renderer, image } =>
                render_target(renderer, image, &mut self.damage_tracker, self.vkms.as_mut(), scene, force_redraw, false),
            RenderTarget::Gles { renderer, image } =>
                render_target(renderer, image, &mut self.damage_tracker, self.vkms.as_mut(), scene, force_redraw, true),
            RenderTarget::GlesDirect { renderer, images } => {
                let vkms = self.vkms.as_mut().ok_or("missing direct scanout output")?;
                render_direct(renderer, images.as_mut().ok_or("missing direct scanout buffers")?, &mut self.damage_tracker, &mut self.buffer_ages, vkms, scene)
            }
        }
    }
}

/// Draw the complete scene directly into the exact KMS back buffer. No
/// copy_framebuffer, map_texture, channel conversion or CPU buffer mapping.
/// Buffer age 0 is conservative while the two targets alternate.
/// Draw into the back scanout buffer and flip to it. The buffer still holds
/// the frame drawn into it two flips ago, so only the damage since then is
/// redrawn (buffer age); unknown contents are redrawn in full.
fn render_direct(
    renderer: &mut GlesRenderer, images: &mut [Dmabuf; 2],
    tracker: &mut OutputDamageTracker, ages: &mut BufferAges<2>, vkms: &mut VkmsOutput, scene: &render::Scene<'_>,
) -> Result<Option<RenderElementStates>, String> {
    let index = vkms.back_index().map_err(|err| err.to_string())?;
    let result = draw_direct(renderer, images, tracker, ages, vkms, scene, index);
    if result.is_err() {
        // A partly drawn or never flipped buffer no longer matches the
        // tracker's history.
        ages.invalidate();
    }
    result
}

fn draw_direct(
    renderer: &mut GlesRenderer, images: &mut [Dmabuf; 2],
    tracker: &mut OutputDamageTracker, ages: &mut BufferAges<2>, vkms: &mut VkmsOutput, scene: &render::Scene<'_>,
    index: usize,
) -> Result<Option<RenderElementStates>, String> {
    let elements = render::scene_elements(renderer, scene);
    let mut framebuffer = renderer.bind(&mut images[index]).map_err(|err| err.to_string())?;
    let clear = scene.clear_color();
    let age = ages.begin(index, [clear.r(), clear.g(), clear.b(), clear.a()]);
    let result = tracker.render_output(renderer, &mut framebuffer, age, &elements, clear)
        .map_err(|err| format!("{err:?}"))?;
    if result.damage.is_none() {
        // Nothing was drawn, so the buffer keeps its older contents.
        return Ok(None);
    }
    ages.drawn(index);
    let states = result.states;
    let sync = result.sync;
    drop(framebuffer);
    vkms.present_rendered(index, sync).map_err(|err| err.to_string())?;
    Ok(Some(states))
}

fn render_target<R, T>(
    renderer: &mut R, target: &mut T, tracker: &mut OutputDamageTracker,
    vkms: Option<&mut VkmsOutput>, scene: &render::Scene<'_>, force_redraw: bool, rgba_readback: bool,
) -> Result<Option<RenderElementStates>, String>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer + Bind<T> + ExportMem + crate::snapshot::SnapshotRenderer,
    R::TextureId: Clone + Texture + Send + 'static,
{
    let elements = render::scene_elements(renderer, scene);
    let mut framebuffer = renderer.bind(target).map_err(|err| err.to_string())?;
    let result = tracker.render_output(renderer, &mut framebuffer, if force_redraw { 0 } else { 1 },
        &elements, scene.clear_color()).map_err(|err| format!("{err:?}"))?;
    if result.damage.is_none() {
        return Ok(None);
    }
    let states = result.states;
    if let Some(vkms) = vkms {
        let size = scene.output.current_mode().ok_or("missing VKMS mode")?.size;
        let region = Rectangle::from_size(size.to_logical(1).to_buffer(1, Transform::Normal));
        // GLES supports portable RGBA8 readback, not XRGB8888 readback on
        // every implementation. Offscreen Normal transform matches capture_png.
        let format = if rgba_readback { Fourcc::Abgr8888 } else { Fourcc::Xrgb8888 };
        let mapping = renderer.copy_framebuffer(&framebuffer, region, format).map_err(|err| err.to_string())?;
        let pixels = renderer.map_texture(&mapping).map_err(|err| err.to_string())?;
        if rgba_readback {
            let xrgb = rgba_to_xrgb(pixels)?;
            vkms.present(&xrgb).map_err(|err| err.to_string())?;
        } else {
            vkms.present(pixels).map_err(|err| err.to_string())?;
        }
    }
    Ok(Some(states))
}

/// DRM XRGB8888 is little-endian B,G,R,X; GLES RGBA8 returns R,G,B,A.
/// Alpha has already been composited against the opaque desktop background.
fn rgba_to_xrgb(pixels: &[u8]) -> Result<Vec<u8>, String> {
    if pixels.len() % 4 != 0 {
        return Err("incomplete RGBA pixel".into());
    }
    let mut result = Vec::with_capacity(pixels.len());
    for pixel in pixels.chunks_exact(4) {
        result.extend_from_slice(&[pixel[2], pixel[1], pixel[0], 0xff]);
    }
    Ok(result)
}

// This process owns the EGL display through Smithay only; no other code can
// terminate it. A new unshared EGL context is created and used exclusively on
// the compositor event-loop thread. Never move this renderer across threads.
// These two Smithay constructors require unsafe to express those invariants.
#[allow(unsafe_code)]
fn create_gles(render_node: Option<&Path>) -> Result<GlesRenderer, String> {
    let display = if let Some(path) = render_node {
        let requested = path.canonicalize().map_err(|err| format!("render node {}: {err}", path.display()))?;
        let device = EGLDevice::enumerate().map_err(|err| err.to_string())?
            .find(|device| device.render_device_path().ok().and_then(|p| p.canonicalize().ok()).as_ref() == Some(&requested))
            .ok_or_else(|| format!("no EGL device matches {}", requested.display()))?;
        // SAFETY: this process uses only Smithay-owned EGL display handles.
        unsafe { EGLDisplay::new(device) }.map_err(|err| err.to_string())?
    } else {
        // SAFETY: same exclusive ownership, on Mesa surfaceless platform.
        unsafe { EGLDisplay::new(EGLSurfacelessDisplay) }.map_err(|err| err.to_string())?
    };
    gles_on_display(&display)
}

/// A renderer with its own unshared context on a Smithay-owned EGL display.
#[allow(unsafe_code)]
fn gles_on_display(display: &EGLDisplay) -> Result<GlesRenderer, String> {
    let context = EGLContext::new(display).map_err(|err| err.to_string())?;
    // SAFETY: fresh context, used only on the event-loop thread and never
    // current on another one.
    unsafe { GlesRenderer::new(context) }.map_err(|err| err.to_string())
}

#[cfg(test)]
pub fn init(size: (i32, i32), refresh: i32) -> Result<(HeadlessBackend, Output), String> {
    init_with_renderer(size, refresh, false, None)
}

pub fn init_with_renderer(size: (i32, i32), refresh: i32, gles: bool, render_node: Option<&Path>) -> Result<(HeadlessBackend, Output), String> {
    if super::frame_clock::FrameClock::new(refresh).is_none() { return Err("invalid headless refresh rate".into()); }
    init_output(size, refresh, None, gles, render_node, false, None)
}

pub fn init_vkms(path: &Path, connector: &str, gles: bool, render_node: Option<&Path>, direct: bool) -> Result<(HeadlessBackend, Output), String> {
    let vkms = VkmsOutput::open(path, connector).map_err(|err| err.to_string())?;
    let (size, refresh) = vkms.mode();
    init_output(size, refresh, Some(vkms), gles, render_node, direct, None)
}

/// Actual multi-CRTC Wayland runtime on a dedicated VKMS device. Each
/// output has its own Pixman target, scanout buffers and damage tracker,
/// but all DRM events are consumed by the primary's single source.
pub fn init_multi_vkms(path: &Path, names: &[String]) -> Result<(HeadlessBackend, Output, Vec<VirtualOutput>), String> {
    let mut kms = VkmsOutput::open_multi_vkms(path, names).map_err(|err| err.to_string())?.into_iter();
    let primary = kms.next().ok_or("missing primary KMS output")?;
    let (size, refresh) = primary.mode();
    let (backend, output) = init_named_output(size, refresh, Some(primary), false, None, false, None, Some("VKMS-1".into()))?;
    let mut x = size.0;
    let mut extra = Vec::new();
    for (index, kms) in kms.enumerate() {
        let (size, refresh) = kms.mode();
        let (backend, output) = init_named_output(size, refresh, Some(kms), false, None, false, None, Some(format!("VKMS-{}", index+2)))?;
        output.change_current_state(None, None, None, Some((x, 0).into()));
        x = x.checked_add(size.0).ok_or("multi-output layout overflow")?;
        extra.push(VirtualOutput { output, backend, lock_surface: None, dirty: true, lock_epoch: None });
    }
    Ok((backend, output, extra))
}

/// Physical multi-output uses one seat-owned DRM file and a distinct
/// EGL context for each output, all on the same EGL display/render node.
#[cfg(feature = "native-session")]
pub fn init_multi_native(session: &smithay::backend::session::libseat::LibSeatSession,
    path: &Path, names: &[String], render_node: &Path,
) -> Result<(HeadlessBackend, Output, Vec<VirtualOutput>), String> {
    use smithay::backend::drm::{DrmNode, NodeType};
    let node = DrmNode::from_path(path).map_err(|err| err.to_string())?;
    let sibling = node.dev_path_with_type(NodeType::Render).ok_or("native GPU has no sibling render node")?
        .canonicalize().map_err(|err| err.to_string())?;
    if sibling != render_node.canonicalize().map_err(|err| err.to_string())? {
        return Err("native multi-output requires the KMS GPU's own render node".into());
    }
    let mut renderers = vec![create_gles(Some(render_node))?];
    for _ in 1..names.len() {
        // Every output uses the same Smithay-owned EGLDisplay handle.
        let renderer = gles_on_display(renderers[0].egl_context().display())?;
        renderers.push(renderer);
    }
    let kms = VkmsOutput::open_multi_native(session, path, names, &mut renderers)?;
    let mut outputs = kms.into_iter().zip(renderers).zip(names);
    let ((primary, renderer), name) = outputs.next().ok_or("missing primary native output")?;
    let (size, refresh) = primary.mode();
    let (backend, output) = init_named_output(size, refresh, Some(primary), true, Some(render_node), true, Some(renderer), Some(name.clone()))?;
    let mut x = size.0;
    let mut extra = Vec::new();
    for ((kms, renderer), name) in outputs {
        let (size, refresh) = kms.mode();
        let (backend, output) = init_named_output(size, refresh, Some(kms), true, Some(render_node), true, Some(renderer), Some(name.clone()))?;
        output.change_current_state(None, None, None, Some((x, 0).into()));
        x = x.checked_add(size.0).ok_or("multi-output layout overflow")?;
        extra.push(VirtualOutput { output, backend, lock_surface: None, dirty: true, lock_epoch: None });
    }
    Ok((backend, output, extra))
}

/// A display plugged in while the session runs, or found at startup next to
/// the primary display. It gets its own EGL context on the primary's EGL
/// display, so client buffers import the same way on every output.
#[cfg(feature = "native-session")]
pub fn init_native_extra(primary: &HeadlessBackend, connector: &str, position: (i32, i32)) -> Result<VirtualOutput, String> {
    let RenderTarget::GlesDirect { renderer: primary_renderer, .. } = &primary.target else {
        return Err("additional displays need direct GLES scanout on the primary output".into());
    };
    let primary_kms = primary.vkms.as_ref().filter(|kms| kms.is_native())
        .ok_or("additional displays need an active native primary output")?;
    // The same Smithay-owned EGLDisplay handle the primary renders with.
    let mut renderer = gles_on_display(primary_renderer.egl_context().display())?;
    let kms = VkmsOutput::open_native_extra(primary_kms, connector, primary_kms.uses_gbm().then_some(&mut renderer), None)?;
    let (size, refresh) = kms.mode();
    let (backend, output) = init_named_output(size, refresh, Some(kms), true, None, true, Some(renderer), Some(connector.to_owned()))?;
    output.change_current_state(None, None, None, Some(position.into()));
    Ok(VirtualOutput { output, backend, lock_surface: None, dirty: true, lock_epoch: None })
}

pub fn init_leased(socket: &Path, connector: &str, render_node: Option<&Path>) -> Result<(HeadlessBackend, Output), String> {
    let output = VkmsOutput::open_leased(socket, connector)?;
    let (size, refresh) = output.mode();
    init_output(size, refresh, Some(output), true, render_node, true, None)
}

#[cfg(feature = "native-session")]
pub fn init_native(session: &smithay::backend::session::libseat::LibSeatSession, path: &Path, connector: &str, render_node: Option<&Path>, gbm: bool, allow_active_takeover: bool) -> Result<(HeadlessBackend, Output), String> {
    // GBM requires the EGL render formats before choosing KMS buffer storage.
    let mut renderer = if gbm { Some(create_gles(render_node)?) } else { None };
    let output = VkmsOutput::open_native(session, path, connector, renderer.as_mut(), None, allow_active_takeover)?;
    let (size, refresh) = output.mode();
    init_output(size, refresh, Some(output), true, render_node, true, renderer)
}

/// Parses `MARSHMALLOW_VIRTUAL_GAMMA=<size>`; only supported ramp sizes count.
fn virtual_gamma_from_env() -> Option<usize> {
    std::env::var("MARSHMALLOW_VIRTUAL_GAMMA")
        .ok()?
        .parse::<usize>()
        .ok()
        .filter(|&size| crate::handlers::gamma_control::supported_size(size))
}

fn init_output(size: (i32, i32), refresh: i32, vkms: Option<VkmsOutput>, gles: bool, render_node: Option<&Path>, direct: bool, prepared_renderer: Option<GlesRenderer>) -> Result<(HeadlessBackend, Output), String> {
    init_named_output(size, refresh, vkms, gles, render_node, direct, prepared_renderer, None)
}

#[allow(clippy::too_many_arguments)]
fn init_named_output(size: (i32, i32), refresh: i32, vkms: Option<VkmsOutput>, gles: bool, render_node: Option<&Path>, direct: bool, prepared_renderer: Option<GlesRenderer>, name: Option<String>) -> Result<(HeadlessBackend, Output), String> {
    let size: Size<i32, Physical> = size.into();
    let buffer_size = size.to_logical(1).to_buffer(1, Transform::Normal);
    let gbm = vkms.as_ref().is_some_and(VkmsOutput::uses_gbm);
    let target = if direct {
        let mut renderer = match prepared_renderer {
            Some(renderer) => renderer,
            None => create_gles(render_node)?,
        };
        let mut images = vkms.as_ref().ok_or("direct output requires VKMS")?
            .export_targets().map_err(|err| err.to_string())?;
        // Verify both framebuffer imports before publishing the Wayland
        // socket. An unsupported driver fails explicitly, never readbacks.
        for image in &mut images {
            let _target = renderer.bind(image).map_err(|err| format!("direct DMA-BUF target: {err}"))?;
        }
        tracing::info!("direct DMA-BUF rendering enabled; no CPU readback");
        RenderTarget::GlesDirect { images: Some(images), renderer }
    } else if gles {
        let mut renderer = create_gles(render_node)?;
        let image = renderer.create_buffer(Fourcc::Abgr8888, buffer_size).map_err(|err| err.to_string())?;
        RenderTarget::Gles { image, renderer }
    } else {
        let mut renderer = PixmanRenderer::new().map_err(|err| err.to_string())?;
        let image = renderer.create_buffer(Fourcc::Argb8888, buffer_size).map_err(|err| err.to_string())?;
        RenderTarget::Pixman { image, renderer }
    };
    let mode = Mode {
        size,
        refresh,
    };
    let leased = vkms.as_ref().is_some_and(VkmsOutput::is_leased);
    let native = vkms.as_ref().is_some_and(VkmsOutput::is_native);
    let backend_kind = if gbm { "Native KMS GBM" } else if native { "Native KMS direct DMA-BUF" } else if leased { "Leased KMS direct DMA-BUF" } else { match (vkms.is_some(), gles, direct) {
        (_, _, true) => "VKMS direct DMA-BUF",
        (true, true, false) => "VKMS GLES readback",
        (true, false, false) => "VKMS CPU scanout",
        (false, true, false) => "Headless GLES",
        (false, false, false) => "Headless",
    }};
    // A display with an EDID is named after the monitor; everything else
    // keeps the compositor's name and the backend kind.
    let monitor = vkms.as_ref().and_then(VkmsOutput::monitor_identity).cloned();
    let (make, model) = match &monitor {
        Some(monitor) => (monitor.make.clone(), monitor.model.clone()),
        None => ("Marshmallow".to_owned(), backend_kind.to_owned()),
    };
    let output = Output::new(
        name.unwrap_or_else(|| if native { "NATIVE-1" } else if leased { "LEASED-1" } else if vkms.is_some() { "VKMS-1" } else { "HEADLESS-1" }.to_owned()),
        PhysicalProperties {
            size: (0, 0).into(),
            subpixel: Subpixel::Unknown,
            make,
            model,
        },
    );
    if let Some(monitor) = &monitor {
        tracing::info!(output = %output.name(), backend = backend_kind, make = %monitor.make, model = %monitor.model,
            "monitor identified from EDID");
    }
    crate::edid::remember(&output, monitor.as_ref());
    // A native display advertises every mode it offers; output management
    // can switch between them. Other KMS targets keep their one mode.
    if let Some(kms) = vkms.as_ref().filter(|kms| kms.is_native()) {
        for ((width, height), refresh) in kms.offered_mode_specs() {
            output.add_mode(Mode { size: (width, height).into(), refresh });
        }
    }
    output.change_current_state(Some(mode), Some(Transform::Normal), None, Some((0, 0).into()));
    output.set_preferred(mode);
    let damage_tracker = OutputDamageTracker::from_output(&output);
    let vkms_is_none = vkms.is_none();
    Ok((
        HeadlessBackend {
            target,
            damage_tracker,
            buffer_ages: BufferAges::default(),
            watchdog_armed: false,
            direct_scanout: false,
            scanout_feedback: Default::default(),
            pacer: FramePacer::new(refresh),
            virtual_gamma: if vkms_is_none { virtual_gamma_from_env() } else { None },
            vkms,
            kms_source: None,
            kms_generation: 0,
            suspended_mode: None,
            suspended_connector: None,
            #[cfg(feature = "native-session")]
            suspended_modes: None,
            pending_presentation: None,
            fatal: false,
            recovery: RecoveryBudget::default(),
            recovery_pending: false,
        },
        output,
    ))
}

/// Each virtual output owns a render target and independent damage tracker.
pub struct VirtualOutput {
    pub output: Output,
    pub backend: HeadlessBackend,
    pub lock_surface: Option<smithay::wayland::session_lock::LockSurface>,
    pub dirty: bool,
    pub lock_epoch: Option<u64>,
}

pub fn virtual_outputs(primary: &Output, specs: &[((i32, i32), i32)]) -> Result<Vec<VirtualOutput>, String> {
    if specs.is_empty() { return Ok(Vec::new()); }
    let mut x = primary.current_mode().ok_or("missing primary mode")?.size.w;
    let mut outputs = Vec::new();
    for (i, &(size, refresh)) in specs.iter().enumerate() {
        let (backend, output) = init_named_output(size, refresh, None, false, None, false, None, Some(format!("HEADLESS-{}", i+2)))?;
        output.change_current_state(None, None, None, Some((x,0).into()));
        x = x.checked_add(size.0).ok_or("virtual output layout overflow")?;
        outputs.push(VirtualOutput { output, backend, lock_surface: None, dirty: true, lock_epoch: None });
    }
    Ok(outputs)
}

/// Starts the frame clock and advertises the renderer's shm formats.
fn accepts_kms_event(generation: u64, current: u64, suspended: bool, failed: bool) -> bool {
    generation == current && !suspended && !failed
}

fn register_kms_source(handle: &LoopHandle<'static, State>, file: std::fs::File, generation: u64) -> Result<RegistrationToken, String> {
    handle.insert_source(Generic::new(file, Interest::READ, EventMode::Level), move |_, _, state| {
        if matches!(&state.backend, Backend::Headless(backend) if accepts_kms_event(generation, backend.kms_generation, backend.is_suspended(), backend.failed())) {
            state.handle_kms_event();
            Ok(PostAction::Continue)
        } else {
            Ok(PostAction::Remove)
        }
    }).map_err(|err| err.to_string())
}

pub fn register(state: &mut State) -> Result<(), String> {
    let handle = state.loop_handle.clone();
    register_with_handle(state, &handle)
}

fn register_with_handle(state: &mut State, handle: &LoopHandle<'static, State>) -> Result<(), String> {
    let Backend::Headless(backend) = &mut state.backend else {
        return Err("not a headless backend".into());
    };
    // Explicit sync needs the GLES renderer's DRM node; decided after the
    // backend borrow ends.
    let mut syncobj_node = None;
    // The primary plane of a native output, for the scanout tranche.
    let kms_plane = backend.vkms.as_ref().and_then(|vkms| Some((vkms.kms_node()?, vkms.plane_formats().to_vec())));
    let mut scanout_feedback = None;
    match &mut backend.target {
        RenderTarget::Pixman { renderer, .. } => state.shm_state.update_formats(renderer.shm_formats()),
        RenderTarget::Gles { renderer, .. } | RenderTarget::GlesDirect { renderer, .. } => {
            state.shm_state.update_formats(renderer.shm_formats());
            let formats = renderer.dmabuf_formats();
            if !formats.indexset().is_empty() {
                let node = EGLDevice::device_for_display(renderer.egl_context().display())
                    .and_then(|device| device.try_get_render_node()).ok().flatten();
                if let (Some(render_node), Some((kms_node, plane_formats))) = (node.as_ref(), kms_plane.as_ref()) {
                    scanout_feedback = super::output_features::scanout_feedback(render_node, kms_node, &formats, plane_formats);
                }
                let global = match node.as_ref().and_then(|node| DmabufFeedbackBuilder::new(node.dev_id(), formats.clone()).build().ok()) {
                    Some(feedback) => state.dmabuf_state.create_global_with_default_feedback::<State>(&state.display_handle, &feedback),
                    None => state.dmabuf_state.create_global::<State>(&state.display_handle, formats),
                };
                state.dmabuf_global = Some(global);
                syncobj_node = Some(node);
            }
        }
    }
    if let Some(vkms) = &backend.vkms {
        if let Some(fd) = vkms.lease_event_fd()? {
            handle.insert_source(Generic::new(fd, Interest::READ, EventMode::Level), |_, _, state| {
                let result = match &mut state.backend {
                    Backend::Headless(backend) => backend.dispatch_lease(),
                    _ => return Ok(PostAction::Remove),
                };
                if let Err(err) = result {
                    state.fail_kms(&err);
                    return Ok(PostAction::Remove);
                }
                Ok(PostAction::Continue)
            }).map_err(|err| err.to_string())?;
        }
        let file = vkms.event_file().map_err(|err| err.to_string())?;
        if backend.kms_source.is_some() { return Err("KMS source already registered".into()); }
        backend.kms_source = Some(register_kms_source(handle, file, backend.kms_generation)?);
    }
    if let Some(node) = syncobj_node {
        state.advertise_drm_syncobj(node);
    }
    state.scanout_feedback = scanout_feedback;

    Ok(())
}

/// Poll only while at least one kernel page flip is outstanding.
pub(super) fn ensure_watchdog(state: &mut State) -> Result<(), String> {
    let Backend::Headless(backend) = &mut state.backend else { return Ok(()) };
    if backend.watchdog_armed { return Ok(()) }
    let busy = backend.busy() || state.extra_outputs.iter().any(|extra| extra.backend.busy());
    if !busy { return Ok(()) }
    backend.watchdog_armed = true;
    let handle = state.loop_handle.clone();
    if let Err(err) = handle.insert_source(Timer::from_duration(Duration::from_millis(100)), |_, _, state| {
        // A flip that never completes only stalls its own output: abandon
        // it and let the recovery path re-commit the mode after a backoff.
        let mut stalled = Vec::new();
        if let Backend::Headless(backend) = &mut state.backend {
            if backend.timed_out() {
                backend.abandon_flip();
                stalled.push(super::KmsTarget::Primary);
            }
        }
        for extra in &mut state.extra_outputs {
            if extra.backend.timed_out() {
                extra.backend.abandon_flip();
                stalled.push(super::KmsTarget::Extra(extra.output.name()));
            }
        }
        for target in stalled {
            state.kms_fault(target, "page flip completion timed out");
        }
        if matches!(&state.backend, Backend::Headless(backend) if backend.failed()) {
            return TimeoutAction::Drop;
        }
        let busy = matches!(&state.backend, Backend::Headless(backend) if backend.busy())
            || state.extra_outputs.iter().any(|extra| extra.backend.busy());
        if busy { TimeoutAction::ToDuration(Duration::from_millis(100)) } else {
            if let Backend::Headless(backend) = &mut state.backend { backend.watchdog_armed = false; }
            TimeoutAction::Drop
        }
    }) {
        backend.watchdog_armed = false;
        return Err(err.to_string());
    }
    Ok(())
}

/// Called after dispatch, after the global dirty request is fanned out.
/// Each output gets at most one timer; callbacks never schedule other
/// outputs merely because their own refresh period elapsed.
pub fn schedule_virtual_frames(state: &mut State) -> Result<(), String> {
    let handle = state.loop_handle.clone();
    let now = Instant::now();
    let Backend::Headless(backend) = &mut state.backend else { return Ok(()); };
    if backend.failed() || backend.is_suspended() { return Ok(()); }
    if backend.parked() {
        // A dark CRTC shows nothing, so a pending lock is already satisfied
        // on this output; the secondary outputs confirm their own frames.
        if matches!(state.lock, crate::state::LockState::Pending(_)) {
            let epoch = Some(state.lock_epoch);
            state.confirm_lock(epoch);
        }
    }
    let Backend::Headless(backend) = &mut state.backend else { return Ok(()); };
    if backend.ready_for_frame() {
        if let Some(deadline) = backend.pacer.deadline(now, state.primary_dirty) {
            if let Err(err) = handle.insert_source(Timer::from_deadline(deadline), |_, _, state| {
                let Backend::Headless(backend) = &mut state.backend else { return TimeoutAction::Drop; };
                if let Err(action) = backend.start_scheduled_frame() { return action; }
                if state.primary_dirty || state.needs_redraw {
                    state.render_frame();
                }
                TimeoutAction::Drop
            }) {
                backend.pacer.armed = false;
                return Err(err.to_string());
            }
        }
    }
    let pending = matches!(state.lock, crate::state::LockState::Pending(_));
    let epoch = state.lock_epoch;
    for extra in state.extra_outputs.iter_mut() {
        if !extra.backend.ready_for_frame() { continue; }
        let dirty = extra.dirty || (pending && extra.lock_epoch != Some(epoch));
        if let Some(deadline) = extra.backend.pacer.deadline(now, dirty) {
            // Hotplug can shift slots and reuse connector names while a timer is armed.
            let output = extra.output.downgrade();
            if let Err(err) = handle.insert_source(Timer::from_deadline(deadline), move |_, _, state| {
                let Some(output) = output.upgrade() else { return TimeoutAction::Drop };
                let Some(index) = state.extra_outputs.iter().position(|extra| extra.output == output) else {
                    return TimeoutAction::Drop;
                };
                let extra = &mut state.extra_outputs[index];
                if let Err(action) = extra.backend.start_scheduled_frame() { return action; }
                if !matches!(&state.backend, Backend::Headless(backend) if backend.failed()) {
                    state.render_virtual(index);
                }
                TimeoutAction::Drop
            }) {
                extra.backend.pacer.armed = false;
                return Err(err.to_string());
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::{accepts_kms_event, rgba_to_xrgb, FramePacer};
    use crate::test_support::{TestClient, TestServer};
    use wayland_protocols::ext::session_lock::v1::client::ext_session_lock_v1::ExtSessionLockV1;
    use std::time::{Duration, Instant};

    #[cfg(feature = "native-session")]
    #[test]
    fn output_management_keeps_the_last_native_offers_without_a_drm_fd() {
        let (mut backend, _) = super::init((800, 600), 60_000).expect("pixman backend");
        assert_eq!(backend.native_mode_choices(), None);
        let offer = super::OfferedMode { spec: ((1920, 1080), 59_940), preferred: true };
        backend.suspended_modes = Some(vec![offer]);
        assert_eq!(backend.native_mode_choices(), Some(vec![offer]));
    }

    #[test]
    fn clean_outputs_do_not_arm_and_dirty_requests_coalesce() {
        let mut pacer = FramePacer::new(60_000);
        let now = Instant::now();
        assert_eq!(pacer.deadline(now, false), None);
        assert_eq!(pacer.deadline(now, true), Some(now));
        assert_eq!(pacer.deadline(now, true), None);
        pacer.start(now);
        assert_eq!(pacer.deadline(now, false), None);
        assert_eq!(pacer.deadline(now, true), Some(now + Duration::from_nanos(16_666_667)));
    }

    #[test]
    fn pending_frame_follows_the_output_across_hotplug_not_its_name_or_slot() {
        let mut server = crate::test_support::TestServer::new();
        let state = &mut server.state;
        let outputs = super::virtual_outputs(&state.output, &[((320, 240), 59_940), ((320, 240), 144_000)]).unwrap();
        state.add_extra_outputs(outputs);
        super::schedule_virtual_frames(state).unwrap();

        let retired = state.extra_outputs[0].output.clone();
        state.retire_extra_output(0);
        let replacement = super::virtual_outputs(&state.output, &[((320, 240), 60_000)]).unwrap();
        assert_eq!(replacement[0].output.name(), retired.name());
        state.add_extra_outputs(replacement);

        server.event_loop.dispatch(Duration::ZERO, state).unwrap();
        assert!(!state.extra_outputs[0].dirty, "the surviving output lost its timer when its slot changed");
        assert!(state.extra_outputs[1].dirty, "the retired timer rendered the new output");
        super::schedule_virtual_frames(state).unwrap();
        server.event_loop.dispatch(Duration::ZERO, state).unwrap();
        assert!(!state.extra_outputs[1].dirty, "the replacement needs its own first frame");
    }


    fn lock_pending_with_outputs(extra: usize) -> (TestServer, TestClient, ExtSessionLockV1) {
        let mut server = TestServer::new();
        let modes = vec![((320, 240), 60_000); extra];
        let outputs = super::virtual_outputs(&server.state.output, &modes).unwrap();
        server.state.add_extra_outputs(outputs);
        let mut locker = server.connect();
        let lock = locker.data.lock_manager.as_ref().unwrap().lock(&locker.queue.handle(), ());
        server.roundtrip(&mut locker);
        (server, locker, lock)
    }

    fn schedule_output_frames(server: &mut TestServer) {
        server.state.fanout_redraw();
        super::schedule_virtual_frames(&mut server.state).unwrap();
    }

    fn primary_stats(server: &TestServer) -> String {
        let output = [(server.state.output.name(), 60_000)];
        server.state.frame_stats.to_json(&output, Duration::ZERO)
    }

    #[test]
    fn retirement_repaints_primary_once_and_completes_pending_lock() {
        let (mut server, mut locker, _lock) = lock_pending_with_outputs(1);
        server.state.render_frame();
        server.roundtrip(&mut locker);
        assert!(!locker.data.locked);
        assert_eq!(server.state.primary_lock_epoch, Some(server.state.lock_epoch));
        assert!(primary_stats(&server).contains("\"frames\":1,\"render_errors\":0"));

        server.state.retire_extra_output(0);
        schedule_output_frames(&mut server);
        assert!(matches!(server.state.lock, crate::state::LockState::Pending(_)));
        server.event_loop.dispatch(Duration::ZERO, &mut server.state).unwrap();
        server.roundtrip(&mut locker);
        assert!(locker.data.locked);
        assert!(primary_stats(&server).contains("\"frames\":2,\"render_errors\":0"));

        // Finishing the pending request must not arm another clean frame.
        schedule_output_frames(&mut server);
        server.roundtrip(&mut locker);
        assert!(primary_stats(&server).contains("\"frames\":2,\"render_errors\":0"));
    }

    #[test]
    fn retirement_without_a_primary_receipt_still_waits_for_its_frame() {
        let (mut server, mut locker, _lock) = lock_pending_with_outputs(1);
        let super::Backend::Headless(primary) = &mut server.state.backend else { unreachable!() };
        primary.recovery_pending = true;
        server.state.retire_extra_output(0);
        schedule_output_frames(&mut server);
        server.roundtrip(&mut locker);
        assert!(!locker.data.locked);

        let super::Backend::Headless(primary) = &mut server.state.backend else { unreachable!() };
        primary.recovery_pending = false;
        schedule_output_frames(&mut server);
        server.event_loop.dispatch(Duration::ZERO, &mut server.state).unwrap();
        server.roundtrip(&mut locker);
        assert!(locker.data.locked);
        assert!(primary_stats(&server).contains("\"frames\":1,\"render_errors\":0"));
    }

    #[test]
    fn retirement_then_replacement_waits_for_the_new_outputs_own_frame() {
        let (mut server, mut locker, _lock) = lock_pending_with_outputs(1);
        server.state.render_frame();
        server.roundtrip(&mut locker);
        let retired = server.state.extra_outputs[0].output.clone();
        server.state.retire_extra_output(0);
        let mut replacement = super::virtual_outputs(&server.state.output, &[((320, 240), 60_000)]).unwrap();
        assert_eq!(replacement[0].output.name(), retired.name());
        assert_ne!(replacement[0].output, retired);
        replacement[0].backend.recovery_pending = true;
        server.state.add_extra_outputs(replacement);
        schedule_output_frames(&mut server);
        server.event_loop.dispatch(Duration::ZERO, &mut server.state).unwrap();
        server.roundtrip(&mut locker);
        assert_eq!(server.state.primary_lock_epoch, Some(server.state.lock_epoch));
        assert!(!locker.data.locked);
        assert_eq!(server.state.extra_outputs[0].lock_epoch, None);

        server.state.extra_outputs[0].backend.recovery_pending = false;
        schedule_output_frames(&mut server);
        server.event_loop.dispatch(Duration::ZERO, &mut server.state).unwrap();
        server.roundtrip(&mut locker);
        assert!(locker.data.locked);
    }

    #[test]
    fn retirement_with_an_active_confirmed_secondary_does_not_force_both_to_repaint() {
        let (mut server, mut locker, _lock) = lock_pending_with_outputs(2);
        server.state.render_frame();
        server.state.render_virtual(0);
        server.roundtrip(&mut locker);
        assert!(!locker.data.locked);
        assert_eq!(server.state.extra_outputs[0].lock_epoch, Some(server.state.lock_epoch));
        assert_eq!(server.state.extra_outputs[1].lock_epoch, None);

        server.state.retire_extra_output(1);
        schedule_output_frames(&mut server);
        server.event_loop.dispatch(Duration::ZERO, &mut server.state).unwrap();
        server.roundtrip(&mut locker);
        assert!(locker.data.locked);
        assert!(primary_stats(&server).contains("\"frames\":1,\"render_errors\":0"));
    }

    #[test]
    fn retirement_keeps_the_receipt_pending_until_primary_recovery_draws() {
        let (mut server, mut locker, _lock) = lock_pending_with_outputs(1);
        server.state.render_frame();
        server.roundtrip(&mut locker);
        assert_eq!(server.state.primary_lock_epoch, Some(server.state.lock_epoch));
        let super::Backend::Headless(primary) = &mut server.state.backend else { unreachable!() };
        primary.recovery_pending = true;
        server.state.retire_extra_output(0);
        schedule_output_frames(&mut server);
        server.roundtrip(&mut locker);
        assert!(!locker.data.locked);
        assert!(primary_stats(&server).contains("\"frames\":1,\"render_errors\":0"));

        let super::Backend::Headless(primary) = &mut server.state.backend else { unreachable!() };
        primary.recovery_pending = false;
        schedule_output_frames(&mut server);
        assert!(matches!(server.state.lock, crate::state::LockState::Pending(_)));
        server.event_loop.dispatch(Duration::ZERO, &mut server.state).unwrap();
        server.roundtrip(&mut locker);
        assert!(locker.data.locked);
        assert!(primary_stats(&server).contains("\"frames\":2,\"render_errors\":0"));
    }

    #[test]
    fn pending_frame_during_recovery_does_not_delay_retry() {
        let mut server = crate::test_support::TestServer::new();
        let state = &mut server.state;
        let outputs = super::virtual_outputs(&state.output, &[((320, 240), 144_000)]).unwrap();
        state.add_extra_outputs(outputs);
        state.fanout_redraw();
        super::schedule_virtual_frames(state).unwrap();
        let super::Backend::Headless(primary) = &mut state.backend else { unreachable!() };
        primary.recovery_pending = true;
        state.extra_outputs[0].backend.recovery_pending = true;

        let now = Instant::now();
        server.event_loop.dispatch(Duration::ZERO, state).unwrap();
        let super::Backend::Headless(primary) = &mut state.backend else { unreachable!() };
        let extra = &mut state.extra_outputs[0];
        primary.recovery_pending = false;
        extra.backend.recovery_pending = false;
        assert_eq!(primary.pacer.deadline(now, state.primary_dirty), Some(now));
        assert_eq!(extra.backend.pacer.deadline(now, extra.dirty), Some(now));
    }

    #[test]
    fn already_armed_frame_rechecks_a_slower_mode_period() {
        let mut pacer = FramePacer::new(120_000);
        let now = Instant::now();
        pacer.start(now);
        let old_deadline = pacer.deadline(now, true).unwrap();
        pacer.period = Duration::from_nanos(33_333_334);
        assert_eq!(pacer.not_before(old_deadline), Some(now + pacer.period));
        assert!(pacer.armed);
        assert_eq!(pacer.deadline(old_deadline, true), None);
        assert_eq!(pacer.not_before(now + pacer.period), None);
        pacer.start(now + pacer.period);
        assert!(!pacer.armed);
    }

    #[test]
    fn independent_refresh_and_no_catchup_after_stall() {
        let now = Instant::now();
        let mut slow = FramePacer::new(59_940);
        let mut fast = FramePacer::new(144_000);
        slow.start(now);
        fast.start(now);
        assert_eq!(slow.deadline(now, true), Some(now + Duration::from_nanos(16_683_351)));
        assert_eq!(fast.deadline(now, true), Some(now + Duration::from_nanos(6_944_445)));
        let later = now + Duration::from_secs(2);
        fast.start(later);
        assert_eq!(fast.deadline(later, true), Some(later + Duration::from_nanos(6_944_445)));
        let mut idle = FramePacer::new(240_000);
        idle.start(now);
        assert_eq!(idle.deadline(later, true), Some(later));
    }

    #[test]
    fn stale_kms_events_cannot_complete_new_epoch() {
        assert!(accepts_kms_event(2, 2, false, false));
        assert!(!accepts_kms_event(1, 2, false, false));
        assert!(!accepts_kms_event(2, 2, true, false));
        assert!(!accepts_kms_event(2, 2, false, true));
    }

    #[test]
    fn rgba_readback_converts_channels_and_rejects_partial_pixels() {
        assert_eq!(rgba_to_xrgb(&[255, 0, 0, 255, 0, 0, 255, 128]).unwrap(),
            [0, 0, 255, 255, 255, 0, 0, 255]);
        assert!(rgba_to_xrgb(&[1, 2, 3]).is_err());
        assert!(rgba_to_xrgb(&[]).unwrap().is_empty());
    }
}
