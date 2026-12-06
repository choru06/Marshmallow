// SPDX-License-Identifier: GPL-3.0-or-later
//! Headless backend: one virtual output rendered on the CPU with pixman.
//!
//! Used by automated tests and screenshots on machines without a session or
//! GPU. There is no input device; clients still get a seat with keyboard,
//! pointer and touch capabilities.

use std::time::Duration;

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

use super::Backend;
use crate::{render, state::State};

const REFRESH_MILLIHERTZ: i32 = 60_000;
const FRAME_INTERVAL: Duration = Duration::from_micros(16_667);

pub struct HeadlessBackend {
    renderer: PixmanRenderer,
    target: Image<'static, 'static>,
    damage_tracker: OutputDamageTracker,
}

impl HeadlessBackend {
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
    handle
        .insert_source(Timer::from_duration(FRAME_INTERVAL), |_, _, state| {
            if state.needs_redraw {
                state.render_frame();
            }
            TimeoutAction::ToDuration(FRAME_INTERVAL)
        })
        .map_err(|err| err.to_string())?;
    Ok(())
}
