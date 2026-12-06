// SPDX-License-Identifier: GPL-3.0-or-later
//! Headless backend: one virtual output rendered on the CPU with pixman.
//!
//! Used by automated tests and screenshots on machines without a session or
//! GPU. There is no input device; clients still get a seat with keyboard,
//! pointer and touch capabilities.

use std::time::{Duration, Instant};

use smithay::{
    backend::{
        allocator::Fourcc,
        renderer::{
            damage::OutputDamageTracker, element::RenderElementStates, pixman::PixmanRenderer,
            Bind, ExportMem, ImportMemWl, Offscreen,
        },
    },
    output::{Mode, Output, PhysicalProperties, Subpixel},
    reexports::{
        calloop::{
            timer::{TimeoutAction, Timer},
            generic::Generic, Interest, LoopHandle, Mode as EventMode, PostAction,
        },
        pixman::Image,
    },
    utils::{Rectangle, Size, Transform},
};

use super::{Backend, PendingPresentation};
use crate::{drm_probe::{FlipCompletion, VkmsOutput}, render, state::State};

const REFRESH_MILLIHERTZ: i32 = 60_000;
const FRAME_INTERVAL: Duration = Duration::from_micros(16_667);

pub struct HeadlessBackend {
    renderer: PixmanRenderer,
    target: Image<'static, 'static>,
    damage_tracker: OutputDamageTracker,
    vkms: Option<VkmsOutput>,
    pub(super) pending_presentation: Option<PendingPresentation>,
    fatal: bool,
    interval: Duration,
}

impl HeadlessBackend {
    pub fn is_vkms(&self) -> bool {
        self.vkms.is_some()
    }

    pub fn mark_failed(&mut self) {
        self.fatal = true;
        self.pending_presentation = None;
    }

    pub fn failed(&self) -> bool {
        self.fatal
    }

    pub(super) fn busy(&self) -> bool {
        self.vkms.as_ref().is_some_and(VkmsOutput::busy)
    }

    pub(super) fn timed_out(&self) -> bool {
        self.vkms.as_ref().is_some_and(|vkms| vkms.timed_out(Instant::now()))
    }

    pub(super) fn receive_completion(&mut self) -> Result<Option<FlipCompletion>, String> {
        match self.vkms.as_mut() {
            Some(vkms) => vkms.receive_completion().map_err(|err| err.to_string()),
            None => Err("DRM event on non-VKMS backend".into()),
        }
    }

    pub fn renderer(&mut self) -> &mut PixmanRenderer {
        &mut self.renderer
    }

    pub fn reset_damage(&mut self, output: &Output) {
        self.damage_tracker = OutputDamageTracker::from_output(output);
    }

    pub fn render(&mut self, scene: &render::Scene<'_>, force_redraw: bool) -> Result<Option<RenderElementStates>, String> {
        let elements = render::scene_elements(&mut self.renderer, scene);
        let mut framebuffer = self
            .renderer
            .bind(&mut self.target)
            .map_err(|err| err.to_string())?;
        let result = self
            .damage_tracker
            .render_output(&mut self.renderer, &mut framebuffer, if force_redraw { 0 } else { 1 }, &elements, scene.clear_color())
            .map_err(|err| format!("{err:?}"))?;
        if result.damage.is_none() {
            return Ok(None);
        }
        let states = result.states;
        if let Some(vkms) = &mut self.vkms {
            // A persistent CPU staging target keeps damage history intact.
            // Copy into the inactive KMS buffer; only reuse the old front
            // buffer after a matching completion event.
            let size = scene.output.current_mode().ok_or("missing VKMS mode")?.size;
            let region = Rectangle::from_size(size.to_logical(1).to_buffer(1, Transform::Normal));
            let mapping = self.renderer.copy_framebuffer(&framebuffer, region, Fourcc::Xrgb8888)
                .map_err(|err| err.to_string())?;
            let pixels = self.renderer.map_texture(&mapping).map_err(|err| err.to_string())?;
            vkms.present(pixels).map_err(|err| err.to_string())?;
        }
        Ok(Some(states))
    }
}

pub fn init(size: (i32, i32)) -> Result<(HeadlessBackend, Output), String> {
    init_output(size, REFRESH_MILLIHERTZ, None)
}

pub fn init_vkms(path: &std::path::Path, connector: &str) -> Result<(HeadlessBackend, Output), String> {
    let vkms = VkmsOutput::open(path, connector).map_err(|err| err.to_string())?;
    let (size, refresh) = vkms.mode();
    init_output(size, refresh, Some(vkms))
}

fn init_output(size: (i32, i32), refresh: i32, vkms: Option<VkmsOutput>) -> Result<(HeadlessBackend, Output), String> {
    let mut renderer = PixmanRenderer::new().map_err(|err| err.to_string())?;
    let size: Size<i32, smithay::utils::Physical> = size.into();
    let target = renderer
        .create_buffer(Fourcc::Argb8888, size.to_logical(1).to_buffer(1, Transform::Normal))
        .map_err(|err| err.to_string())?;
    let mode = Mode {
        size,
        refresh,
    };
    let output = Output::new(
        if vkms.is_some() { "VKMS-1" } else { "HEADLESS-1" }.to_owned(),
        PhysicalProperties {
            size: (0, 0).into(),
            subpixel: Subpixel::Unknown,
            make: "Marshmallow".into(),
            model: if vkms.is_some() { "VKMS CPU scanout" } else { "Headless" }.into(),
        },
    );
    output.change_current_state(Some(mode), Some(Transform::Normal), None, Some((0, 0).into()));
    output.set_preferred(mode);
    let damage_tracker = OutputDamageTracker::from_output(&output);
    Ok((
        HeadlessBackend {
            renderer,
            target,
            damage_tracker,
            interval: if vkms.is_some() { Duration::from_nanos(1_000_000_000_000_u64.div_ceil(refresh as u64)) } else { FRAME_INTERVAL },
            vkms,
            pending_presentation: None,
            fatal: false,
        },
        output,
    ))
}

/// Starts the frame clock and advertises the renderer's shm formats.
pub fn register(state: &mut State, handle: &LoopHandle<'static, State>) -> Result<(), String> {
    let Backend::Headless(backend) = &mut state.backend else {
        return Err("not a headless backend".into());
    };
    state.shm_state.update_formats(backend.renderer.shm_formats());
    let interval = backend.interval;
    if let Some(vkms) = &backend.vkms {
        let file = vkms.event_file().map_err(|err| err.to_string())?;
        handle.insert_source(Generic::new(file, Interest::READ, EventMode::Level), |_, _, state| {
            state.handle_vkms_event();
            Ok(PostAction::Continue)
        }).map_err(|err| err.to_string())?;
    }
    handle
        .insert_source(Timer::from_duration(interval), move |_, _, state| {
            if matches!(&state.backend, Backend::Headless(backend) if backend.timed_out()) {
                state.fail_vkms("page flip completion timed out");
                return TimeoutAction::Drop;
            }
            if state.needs_redraw {
                state.render_frame();
            }
            TimeoutAction::ToDuration(interval)
        })
        .map_err(|err| err.to_string())?;
    Ok(())
}
