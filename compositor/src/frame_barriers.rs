// SPDX-License-Identifier: GPL-3.0-or-later
//! `wp_fifo_v1` and `wp_commit_timing_v1` barriers.
//!
//! Smithay runs both protocols in managed mode: a commit that waits on a
//! fifo barrier, or that carries a target time, is held back by a blocker
//! until the compositor signals it. This module decides when to signal.
//!
//! * A frame on an output releases the fifo barriers of surfaces that are
//!   primarily shown there, and the timed commits due before the next frame.
//! * Every other surface (another workspace, a hidden Overview tile, an
//!   output that is asleep or suspended) is released at most once a second,
//!   like its frame callbacks. A barrier is never held forever.
//! * A timed commit whose target lies in the future arms a wake-up, so an
//!   idle desktop still applies it near its target time.

use std::{sync::Mutex, time::Duration};

use smithay::{
    desktop::utils::surface_primary_scanout_output,
    output::Output,
    reexports::{
        calloop::{
            timer::{TimeoutAction, Timer},
            RegistrationToken,
        },
        wayland_server::{protocol::wl_surface::WlSurface, Client, Resource},
    },
    utils::{Monotonic, Time},
    wayland::{
        commit_timing::{CommitTimerBarrierStateUserData, CommitTimerStateUserData, Timestamp},
        compositor::{with_states, CompositorHandler, SurfaceData},
        fifo::FifoBarrierCachedState,
    },
};

use crate::state::State;

/// How long a surface that is not shown may hold its fifo barrier. Matches
/// the frame-callback throttle for hidden surfaces.
pub const HIDDEN_INTERVAL: Duration = Duration::from_secs(1);

/// The refresh period assumed for a timed commit before a frame has shown
/// which output it is on.
const NOMINAL_FRAME: Duration = Duration::from_micros(16_667);

/// When this surface's fifo barrier was last released.
#[derive(Default)]
struct LastRelease(Mutex<Option<Duration>>);

/// Clients whose blocked commits may now apply, and the next time a held
/// barrier needs attention.
#[derive(Default)]
pub struct Released {
    pub clients: Vec<Client>,
    pub next_wake: Option<Duration>,
}

impl Released {
    fn note_client(&mut self, surface: &WlSurface) {
        if let Some(client) = surface.client() {
            if !self.clients.iter().any(|known| known.id() == client.id()) {
                self.clients.push(client);
            }
        }
    }

    fn note_wake(&mut self, at: Duration) {
        self.next_wake = Some(self.next_wake.map_or(at, |known| known.min(at)));
    }

    pub fn merge(&mut self, other: Released) {
        for client in other.clients {
            if !self.clients.iter().any(|known| known.id() == client.id()) {
                self.clients.push(client);
            }
        }
        if let Some(at) = other.next_wake {
            self.note_wake(at);
        }
    }
}

/// The frame being released for, when there is one.
#[derive(Clone, Copy)]
pub struct Frame<'a> {
    pub output: &'a Output,
    /// When the frame now being submitted is expected on screen.
    pub target: Duration,
    /// The output's refresh period.
    pub period: Duration,
}

/// Whether a fifo barrier is released now. A surface shown on the frame's
/// output is released every frame; any other at most once per interval.
pub(crate) fn fifo_due(shown: bool, last: Option<Duration>, now: Duration) -> bool {
    shown || last.map_or(true, |last| now.saturating_sub(last) >= HIDDEN_INTERVAL)
}

/// Release what is due on one surface. Call from a surface traversal.
pub fn release_surface(
    surface: &WlSurface,
    states: &SurfaceData,
    now: Duration,
    frame: Option<Frame<'_>>,
    out: &mut Released,
) {
    let shown = frame.is_some_and(|frame| {
        surface_primary_scanout_output(surface, states).as_ref() == Some(frame.output)
    });

    let mut fifo = states.cached_state.get::<FifoBarrierCachedState>();
    if fifo.current().barrier.is_some() {
        states.data_map.insert_if_missing_threadsafe(LastRelease::default);
        let mut last = states
            .data_map
            .get::<LastRelease>()
            .and_then(|last| last.0.lock().ok());
        let previous = last.as_deref().copied().flatten();
        if fifo_due(shown, previous, now) {
            if let Some(barrier) = fifo.current().barrier.take() {
                barrier.signal();
                out.note_client(surface);
            }
            if let Some(last) = last.as_deref_mut() {
                *last = Some(now);
            }
        } else if let Some(previous) = previous {
            out.note_wake(previous + HIDDEN_INTERVAL);
        }
    }
    drop(fifo);

    if let Some(timers) = states.data_map.get::<CommitTimerBarrierStateUserData>() {
        let Ok(mut timers) = timers.lock() else { return };
        // A commit released now is drawn in the next frame, one period
        // after this one reaches the screen. Release what that frame shows
        // closer to its target than the frame after it would.
        let until = match frame {
            Some(frame) if shown => frame.target + frame.period + frame.period / 2,
            _ => now,
        };
        if timers.signal_until(timestamp(until)) {
            out.note_client(surface);
        }
        if let Some(next) = timers.next_deadline() {
            let next = duration(next);
            // Wake two periods early for a shown surface: the frame drawn
            // then releases it, and the frame after that shows it on time.
            let lead = frame.filter(|_| shown).map_or(Duration::ZERO, |frame| frame.period * 2);
            out.note_wake(next.saturating_sub(lead).max(now));
        }
    }
}

/// The earliest target among a surface's timed commits, including one
/// being committed right now (read before Smithay takes it).
pub(crate) fn pending_target(states: &SurfaceData) -> Option<Duration> {
    let committing = states
        .data_map
        .get::<CommitTimerStateUserData>()
        .and_then(|timer| timer.try_borrow().ok().and_then(|timer| timer.timestamp));
    let registered = states
        .data_map
        .get::<CommitTimerBarrierStateUserData>()
        .and_then(|timers| timers.lock().ok().and_then(|timers| timers.next_deadline()));
    [committing, registered].into_iter().flatten().map(duration).min()
}

fn timestamp(at: Duration) -> Timestamp {
    Timestamp::from(Time::<Monotonic>::from(at))
}

fn duration(at: Timestamp) -> Duration {
    Duration::from(Time::<Monotonic>::from(at))
}

impl State {
    /// Let the clients whose barriers were released apply their held
    /// commits, then make sure the next held barrier wakes us.
    pub(crate) fn finish_barrier_release(&mut self, released: Released) {
        let dh = self.display_handle.clone();
        for client in released.clients {
            self.client_compositor_state(&client).blocker_cleared(self, &dh);
        }
        if let Some(at) = released.next_wake {
            self.arm_barrier_wake(at);
        }
    }

    /// A commit applied. A fifo barrier it set must not wait for a frame
    /// that may never come, as on a hidden workspace.
    pub(crate) fn watch_fifo_barrier(&mut self, surface: &WlSurface) {
        let fifo = with_states(surface, |states| {
            states.cached_state.get::<FifoBarrierCachedState>().current().barrier.is_some()
        });
        if fifo {
            let now = Duration::from(self.clock.now());
            self.arm_barrier_wake(now + HIDDEN_INTERVAL);
        }
    }

    /// A commit is about to be checked for blockers. A target time it
    /// carries holds it back, so wake up in time to release it even when
    /// nothing else on screen changes.
    pub(crate) fn watch_timed_commit(&mut self, surface: &WlSurface) {
        if let Some(target) = with_states(surface, pending_target) {
            let now = Duration::from(self.clock.now());
            self.arm_barrier_wake(target.saturating_sub(NOMINAL_FRAME * 2).max(now));
        }
    }

    /// Wake at `at` (monotonic) unless an earlier wake is already armed.
    pub(crate) fn arm_barrier_wake(&mut self, at: Duration) {
        if self.barrier_wake.is_some_and(|(_, armed)| armed <= at) {
            return;
        }
        if let Some((token, _)) = self.barrier_wake.take() {
            self.loop_handle.remove(token);
        }
        let now = Duration::from(self.clock.now());
        let timer = Timer::from_duration(at.saturating_sub(now));
        let token: Option<RegistrationToken> = self
            .loop_handle
            .insert_source(timer, |_, _, state| {
                state.barrier_wake = None;
                state.barrier_wake_fired();
                TimeoutAction::Drop
            })
            .map_err(|err| tracing::warn!(%err, "cannot arm the frame barrier wake-up"))
            .ok();
        self.barrier_wake = token.map(|token| (token, at));
    }

    /// A held barrier is due. Draw a frame for the surfaces that are shown,
    /// and release the rest directly.
    fn barrier_wake_fired(&mut self) {
        self.needs_redraw = true;
        let released = self.release_all_barriers();
        self.finish_barrier_release(released);
    }

    /// Release whatever is due on every surface, without a frame.
    pub(crate) fn release_all_barriers(&self) -> Released {
        let now = Duration::from(self.clock.now());
        let mut out = Released::default();
        let mut visit = |surface: &WlSurface, states: &SurfaceData| {
            release_surface(surface, states, now, None, &mut out);
        };
        for window in self.stack.all() {
            window.with_surfaces(&mut visit);
        }
        let outputs = std::iter::once(&self.output).chain(self.extra_outputs.iter().map(|extra| &extra.output));
        for output in outputs {
            for layer in smithay::desktop::layer_map_for_output(output).layers() {
                layer.with_surfaces(&mut visit);
            }
        }
        let locks = self.lock_surface.iter().chain(self.extra_outputs.iter().filter_map(|extra| extra.lock_surface.as_ref()));
        for lock in locks {
            smithay::desktop::utils::with_surfaces_surface_tree(lock.wl_surface(), &mut visit);
        }
        if let smithay::input::pointer::CursorImageStatus::Surface(cursor) = &self.cursor_status {
            smithay::desktop::utils::with_surfaces_surface_tree(cursor, &mut visit);
        }
        if let Some(icon) = &self.dnd_icon {
            smithay::desktop::utils::with_surfaces_surface_tree(icon, &mut visit);
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_shown_surface_is_released_every_frame() {
        let now = Duration::from_secs(10);
        assert!(fifo_due(true, Some(now), now));
    }

    #[test]
    fn a_hidden_surface_is_released_once_a_second() {
        let now = Duration::from_secs(10);
        assert!(fifo_due(false, None, now), "a first barrier is not held");
        assert!(!fifo_due(false, Some(now - Duration::from_millis(400)), now));
        assert!(fifo_due(false, Some(now - HIDDEN_INTERVAL), now));
    }
}

#[cfg(test)]
mod protocol_tests {
    #![allow(clippy::expect_used)]

    use super::*;
    use crate::test_support::TestServer;
    use smithay::backend::renderer::utils::with_renderer_surface_state;

    fn shown_width(surface: &WlSurface) -> Option<i32> {
        with_renderer_surface_state(surface, |state| state.buffer_size().map(|size| size.w)).flatten()
    }

    #[test]
    fn a_fifo_commit_waits_for_the_next_frame() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 200, 150);
        let qh = client.queue.handle();
        let fifo = client.data.fifo_manager.as_ref().expect("wp_fifo_manager_v1").get_fifo(&window.surface, &qh, ());
        fifo.set_barrier();
        window.surface.commit();
        server.roundtrip(&mut client);
        assert!(server.state.barrier_wake.is_some(), "a set barrier cannot be held forever");

        fifo.wait_barrier();
        let wider = server.buffer(&client, 240, 150);
        window.surface.attach(Some(&wider), 0, 0);
        window.surface.damage_buffer(0, 0, 240, 150);
        window.surface.commit();
        server.roundtrip(&mut client);
        assert_eq!(shown_width(&window.server_surface), Some(200), "the commit waits for a frame");

        server.state.render_frame();
        server.roundtrip(&mut client);
        assert_eq!(shown_width(&window.server_surface), Some(240), "a frame releases the barrier");
    }

    #[test]
    fn a_timed_commit_waits_for_its_target_and_arms_a_wake_up() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 200, 150);
        let qh = client.queue.handle();
        let timer = client.data.commit_timing.as_ref().expect("wp_commit_timing_manager_v1")
            .get_timer(&window.surface, &qh, ());
        let target = Duration::from(server.state.clock.now()) + Duration::from_secs(30);
        let seconds = target.as_secs();
        timer.set_timestamp((seconds >> 32) as u32, seconds as u32, target.subsec_nanos());
        let wider = server.buffer(&client, 240, 150);
        window.surface.attach(Some(&wider), 0, 0);
        window.surface.damage_buffer(0, 0, 240, 150);
        window.surface.commit();
        server.roundtrip(&mut client);
        assert_eq!(shown_width(&window.server_surface), Some(200), "held until its target");
        let (_, wake) = server.state.barrier_wake.expect("an idle desktop still wakes for the target");
        assert!(wake < target && wake + Duration::from_secs(1) > target, "wake-up {wake:?} for {target:?}");

        server.state.render_frame();
        server.roundtrip(&mut client);
        assert_eq!(shown_width(&window.server_surface), Some(200), "a frame long before the target keeps it");

        let mut released = Released::default();
        with_states(&window.server_surface, |states| {
            release_surface(&window.server_surface, states, target, None, &mut released);
        });
        server.state.finish_barrier_release(released);
        server.roundtrip(&mut client);
        assert_eq!(shown_width(&window.server_surface), Some(240), "applied once the target is reached");
    }
}
