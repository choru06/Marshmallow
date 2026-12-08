// SPDX-License-Identifier: GPL-3.0-or-later
//! Headless backend: one virtual output rendered on the CPU with pixman.
//!
//! Used by automated tests and screenshots on machines without a session or
//! GPU. There is no input device; clients still get a seat with keyboard,
//! pointer and touch capabilities.

use std::time::Instant;

use smithay::{
    backend::{
        allocator::Fourcc,
        renderer::{
            damage::OutputDamageTracker, element::RenderElementStates, pixman::PixmanRenderer,
            Bind, ImportMemWl, Offscreen,
        },
    },
    output::{Mode, Output, PhysicalProperties, Subpixel},
    reexports::{
        calloop::{
            timer::{TimeoutAction, Timer},
            LoopHandle,
        },
        pixman::Image,
    },
    utils::{Size, Transform},
};

use tracing::warn;

use super::{frame_clock::FrameClock, Backend};
use crate::{render, state::State};

pub struct HeadlessBackend {
    renderer: PixmanRenderer,
    target: Image<'static, 'static>,
    damage_tracker: OutputDamageTracker,
    frame_pending: bool,
    frame_clock: FrameClock,
}

impl HeadlessBackend {
    /// At most one timer is armed, and only while a redraw is needed.
    pub fn schedule_redraw(&mut self, handle: &LoopHandle<'static, State>) {
        if self.frame_pending {
            return;
        }
        let delay = self.frame_clock.delay_at(Instant::now());
        let timer = Timer::from_duration(delay);
        match handle.insert_source(timer, |_, _, state| {
            let Backend::Headless(backend) = &mut state.backend else {
                return TimeoutAction::Drop;
            };
            backend.frame_pending = false;
            if state.needs_redraw {
                backend.frame_clock.started_at(Instant::now());
                state.render_frame();
            }
            TimeoutAction::Drop
        }) {
            Ok(_) => self.frame_pending = true,
            Err(err) => warn!(%err, "cannot schedule headless frame"),
        }
    }

    pub fn renderer(&mut self) -> &mut PixmanRenderer {
        &mut self.renderer
    }

    pub fn render(
        &mut self,
        scene: &render::Scene<'_>,
        pending_lock: bool,
    ) -> Result<Option<RenderElementStates>, String> {
        // A new lock must render even if the previous frame was already black.
        let age = if pending_lock { 0 } else { 1 };
        let elements = render::scene_elements(&mut self.renderer, scene);
        let mut framebuffer = self
            .renderer
            .bind(&mut self.target)
            .map_err(|err| err.to_string())?;
        let result = self
            .damage_tracker
            .render_output(&mut self.renderer, &mut framebuffer, age, &elements, scene.clear_color())
            .map_err(|err| format!("{err:?}"))?;
        Ok(result.damage.is_some().then_some(result.states))
    }
}

pub fn init(size: (i32, i32), refresh_millihertz: i32) -> Result<(HeadlessBackend, Output), String> {
    let frame_clock = FrameClock::new(refresh_millihertz).ok_or("invalid headless refresh rate")?;
    let mut renderer = PixmanRenderer::new().map_err(|err| err.to_string())?;
    let size: Size<i32, smithay::utils::Physical> = size.into();
    let target = renderer
        .create_buffer(Fourcc::Argb8888, size.to_logical(1).to_buffer(1, Transform::Normal))
        .map_err(|err| err.to_string())?;
    let mode = Mode {
        size,
        refresh: refresh_millihertz,
    };
    let output = Output::new(
        "HEADLESS-1".to_owned(),
        PhysicalProperties {
            size: (0, 0).into(),
            subpixel: Subpixel::Unknown,
            make: "Marshmallow".into(),
            model: "Headless".into(),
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
            frame_pending: false,
            frame_clock,
        },
        output,
    ))
}

/// Advertises shm formats. Frame timers are armed on demand by the main loop.
pub fn register(state: &mut State) -> Result<(), String> {
    let Backend::Headless(backend) = &mut state.backend else {
        return Err("not a headless backend".into());
    };
    state.shm_state.update_formats(backend.renderer.shm_formats());
    Ok(())
}
