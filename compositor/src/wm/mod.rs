// SPDX-License-Identifier: GPL-3.0-or-later
//! Window-management rules that do not depend on Smithay state.
//!
//! Everything here is plain data in, plain data out, so it can be unit tested
//! without a Wayland display. The Smithay glue lives in `crate::shell`.

pub mod animation;
pub mod gesture;
pub mod focus;
pub mod geometry;
pub mod keyboard_geometry;
pub mod batch_layout;
pub mod magnet;
pub mod reduced_motion;
pub mod stack;

pub mod snap_assist;
pub mod snap_groups;
