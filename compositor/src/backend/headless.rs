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

use super::Backend;
use crate::{render, state::State};

const REFRESH_MILLIHERTZ: i32 = 60_000;
const FRAME_INTERVAL: Duration = Duration::from_micros(16_667);

/// Idle outputs can redraw immediately. Active outputs are paced from the
/// previous frame start, rather than from when a client commits its next buffer.
fn redraw_delay(elapsed: Option<Duration>) -> Duration {
    elapsed.map_or(Duration::ZERO, |elapsed| FRAME_INTERVAL.saturating_sub(elapsed))
}

pub struct HeadlessBackend {
    renderer: PixmanRenderer,
    target: Image<'static, 'static>,
    damage_tracker: OutputDamageTracker,
    frame_pending: bool,
    last_frame_start: Option<Instant>,
}

impl HeadlessBackend {
    /// At most one timer is armed, and only while a redraw is needed.
    pub fn schedule_redraw(&mut self, handle: &LoopHandle<'static, State>) {
        if self.frame_pending {
            return;
        }
        let delay = redraw_delay(self.last_frame_start.map(|instant| instant.elapsed()));
        let timer = Timer::from_duration(delay);
        match handle.insert_source(timer, |_, _, state| {
            let Backend::Headless(backend) = &mut state.backend else {
                return TimeoutAction::Drop;
            };
            backend.frame_pending = false;
            if state.needs_redraw {
                backend.last_frame_start = Some(Instant::now());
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
        Ok(result.damage.is_some().then_some(result.states))
    }
}

pub fn init(size: (i32, i32)) -> Result<(HeadlessBackend, Output), String> {
    let mut renderer = PixmanRenderer::new().map_err(|err| err.to_string())?;
    let size: Size<i32, smithay::utils::Physical> = size.into();
    let target = renderer
        .create_buffer(Fourcc::Argb8888, size.to_logical(1).to_buffer(1, Transform::Normal))
        .map_err(|err| err.to_string())?;
    let mode = Mode {
        size,
        refresh: REFRESH_MILLIHERTZ,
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
            last_frame_start: None,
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn first_and_idle_frames_are_not_delayed() {
        assert_eq!(redraw_delay(None), Duration::ZERO);
        assert_eq!(redraw_delay(Some(FRAME_INTERVAL * 2)), Duration::ZERO);
    }

    #[test]
    fn active_frames_respect_the_refresh_interval() {
        assert_eq!(redraw_delay(Some(Duration::ZERO)), FRAME_INTERVAL);
        assert_eq!(
            redraw_delay(Some(Duration::from_micros(10_000))),
            Duration::from_micros(6_667)
        );
        assert_eq!(redraw_delay(Some(FRAME_INTERVAL)), Duration::ZERO);
    }
}
