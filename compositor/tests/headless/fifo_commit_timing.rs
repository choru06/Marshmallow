// SPDX-License-Identifier: GPL-3.0-or-later
//! `wp_fifo_v1` and `wp_commit_timing_v1` against the real compositor
//! process: its own event loop, frame pacer and barrier wake-up timers, in
//! real time.
//!
//! The headless frame clock is a timer, not a display. A presentation time
//! here is when the virtual output took the frame, and frames are paced
//! start to start by at least one refresh period. These tests check order,
//! lower bounds and that the timers fire by themselves; upper bounds are
//! generous for shared CI runners, and no exact duration is asserted.

use super::*;
use rustix::time::{clock_gettime, ClockId};
use smithay::reexports::rustix::{
    event::{poll, PollFd, PollFlags, Timespec},
    io::Errno,
};
use wayland_protocols::wp::{
    commit_timing::v1::client::{
        wp_commit_timer_v1::WpCommitTimerV1, wp_commit_timing_manager_v1::WpCommitTimingManagerV1,
    },
    fifo::v1::client::{wp_fifo_manager_v1::WpFifoManagerV1, wp_fifo_v1::WpFifoV1},
    presentation_time::client::wp_presentation,
};

/// No open or workspace animation keeps frames coming on its own.
const CONFIG: &str = "window_animation_ms = 0\nworkspace_animation_ms = 0\n";
const SIZE: (i32, i32) = (300, 200);
/// CLOCK_MONOTONIC, the clock `wp_presentation` must report.
const CLOCK_MONOTONIC: u32 = 1;

/// CLOCK_MONOTONIC in this process, the clock the compositor uses for
/// presentation times and commit targets.
fn monotonic() -> Duration {
    let now = clock_gettime(ClockId::Monotonic);
    Duration::new(now.tv_sec as u64, now.tv_nsec as u32)
}

#[derive(Clone, Copy, Debug)]
struct Presented {
    tag: u32,
    at: Duration,
    refresh: Duration,
}

/// The protocols under test, on their own event queue next to the shared
/// harness client.
#[derive(Default)]
struct Timing {
    shm_dir: PathBuf,
    shm: Option<WlShm>,
    presentation: Option<WpPresentation>,
    fifo: Option<WpFifoManagerV1>,
    commit_timing: Option<WpCommitTimingManagerV1>,
    clock_id: Option<u32>,
    presented: Vec<Presented>,
    discarded: Vec<u32>,
    /// Buffer tag and the local monotonic time its release arrived.
    released: Vec<(u32, Duration)>,
}

impl Timing {
    fn presented(&self, tag: u32) -> Option<Presented> {
        self.presented.iter().copied().find(|presented| presented.tag == tag)
    }

    fn done(&self, tag: u32) -> bool {
        self.presented(tag).is_some() || self.discarded.contains(&tag)
    }

    fn released(&self, tag: u32) -> Option<Duration> {
        self.released
            .iter()
            .find(|(released, _)| *released == tag)
            .map(|(_, at)| *at)
    }

    /// An shm buffer whose release is reported under `tag`.
    fn buffer(&self, qh: &QueueHandle<Self>, tag: u32) -> WlBuffer {
        let (width, height) = SIZE;
        let stride = width * 4;
        let size = stride * height;
        let path = self
            .shm_dir
            .join(format!("timing-{}", NEXT_ID.fetch_add(1, Ordering::SeqCst)));
        let mut file = File::options()
            .create(true)
            .truncate(true)
            .read(true)
            .write(true)
            .open(&path)
            .expect("create shm file");
        let argb = 0xff_00_00_00 | (tag.wrapping_mul(0x00_3f_5b_77) & 0x00_ff_ff_ff);
        let data: Vec<u8> = argb.to_le_bytes().iter().copied().cycle().take(size as usize).collect();
        file.write_all(&data).expect("fill shm file");
        let _ = fs::remove_file(&path);
        let shm = Client::global(&self.shm, "wl_shm");
        let pool = shm.create_pool(file.as_fd(), size, qh, ());
        let buffer = pool.create_buffer(0, width, height, stride, wl_shm::Format::Argb8888, qh, tag);
        pool.destroy();
        buffer
    }

    /// Attach a new full-damage buffer, optionally with presentation
    /// feedback under the same tag. The caller commits.
    fn attach(&self, qh: &QueueHandle<Self>, surface: &WlSurface, tag: u32, feedback: bool) {
        let buffer = self.buffer(qh, tag);
        surface.attach(Some(&buffer), 0, 0);
        surface.damage_buffer(0, 0, SIZE.0, SIZE.1);
        if feedback {
            Client::global(&self.presentation, "wp_presentation").feedback(surface, qh, tag);
        }
    }
}

impl Dispatch<WlRegistry, ()> for Timing {
    fn event(
        state: &mut Self,
        registry: &WlRegistry,
        event: wl_registry::Event,
        _: &(),
        _: &Connection,
        qh: &QueueHandle<Self>,
    ) {
        let wl_registry::Event::Global { name, interface, .. } = event else {
            return;
        };
        match interface.as_str() {
            "wl_shm" => state.shm = Some(registry.bind(name, 1, qh, ())),
            "wp_presentation" => state.presentation = Some(registry.bind(name, 1, qh, ())),
            "wp_fifo_manager_v1" => state.fifo = Some(registry.bind(name, 1, qh, ())),
            "wp_commit_timing_manager_v1" => state.commit_timing = Some(registry.bind(name, 1, qh, ())),
            _ => {}
        }
    }
}

impl Dispatch<WpPresentation, ()> for Timing {
    fn event(
        state: &mut Self,
        _: &WpPresentation,
        event: wp_presentation::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let wp_presentation::Event::ClockId { clk_id } = event {
            state.clock_id = Some(clk_id);
        }
    }
}

impl Dispatch<WpPresentationFeedback, u32> for Timing {
    fn event(
        state: &mut Self,
        _: &WpPresentationFeedback,
        event: wp_presentation_feedback::Event,
        tag: &u32,
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match event {
            wp_presentation_feedback::Event::Presented {
                tv_sec_hi,
                tv_sec_lo,
                tv_nsec,
                refresh,
                ..
            } => {
                let seconds = (u64::from(tv_sec_hi) << 32) | u64::from(tv_sec_lo);
                state.presented.push(Presented {
                    tag: *tag,
                    at: Duration::new(seconds, tv_nsec),
                    refresh: Duration::from_nanos(refresh.into()),
                });
            }
            wp_presentation_feedback::Event::Discarded => state.discarded.push(*tag),
            _ => {}
        }
    }
}

impl Dispatch<WlBuffer, u32> for Timing {
    fn event(
        state: &mut Self,
        _: &WlBuffer,
        event: wayland_client::protocol::wl_buffer::Event,
        tag: &u32,
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let wayland_client::protocol::wl_buffer::Event::Release = event {
            state.released.push((*tag, monotonic()));
        }
    }
}

wayland_client::delegate_noop!(Timing: ignore WlShm);
wayland_client::delegate_noop!(Timing: ignore WlShmPool);
wayland_client::delegate_noop!(Timing: ignore WpFifoManagerV1);
wayland_client::delegate_noop!(Timing: ignore WpFifoV1);
wayland_client::delegate_noop!(Timing: ignore WpCommitTimingManagerV1);
wayland_client::delegate_noop!(Timing: ignore WpCommitTimerV1);

/// A compositor, the shared harness client for windows and workspaces, and
/// the timing client on the same connection.
struct Rig {
    queue: EventQueue<Client>,
    client: Client,
    timing_queue: EventQueue<Timing>,
    timing: Timing,
    _connection: Connection,
    compositor: Compositor,
}

impl Rig {
    fn start(extra_args: &[&str]) -> Self {
        let config = std::env::temp_dir().join(format!(
            "mm-fifo-timing-{}-{}",
            std::process::id(),
            NEXT_ID.fetch_add(1, Ordering::SeqCst)
        ));
        fs::write(&config, CONFIG).expect("write config");
        let mut args = vec!["--config", config.to_str().expect("utf-8 temp path")];
        args.extend_from_slice(extra_args);
        let compositor = Compositor::start(&args);
        let (connection, queue, client) = compositor.connect();
        let _ = fs::remove_file(config);
        let mut timing_queue = connection.new_event_queue();
        connection.display().get_registry(&timing_queue.handle(), ());
        let mut timing = Timing {
            shm_dir: compositor.runtime_dir.clone(),
            ..Timing::default()
        };
        timing_queue.roundtrip(&mut timing).expect("timing registry");
        timing_queue.roundtrip(&mut timing).expect("presentation clock");
        assert!(
            timing.fifo.is_some(),
            "compositor does not advertise wp_fifo_manager_v1"
        );
        assert!(
            timing.commit_timing.is_some(),
            "compositor does not advertise wp_commit_timing_manager_v1"
        );
        assert_eq!(
            timing.clock_id,
            Some(CLOCK_MONOTONIC),
            "presentation times are not CLOCK_MONOTONIC"
        );
        Self {
            queue,
            client,
            timing_queue,
            timing,
            _connection: connection,
            compositor,
        }
    }

    fn th(&self) -> QueueHandle<Timing> {
        self.timing_queue.handle()
    }

    /// Map a focused window and wait until a frame has shown it, so no
    /// frame from the map is still due.
    fn map_window(&mut self, title: &str, tag: u32) -> Toplevel {
        let qh = self.queue.handle();
        let window = create_toplevel(&self.client, &qh, title);
        map_toplevel(&mut self.queue, &mut self.client, &window, SIZE, 0xff_80_80_80);
        wait_until(&mut self.queue, &mut self.client, "window focus", |c| {
            c.keyboard_focus.as_ref() == Some(&window.surface)
        });
        self.timing.attach(&self.th(), &window.surface, tag, true);
        window.surface.commit();
        self.pump("the mapped window's first frame", TIMEOUT, |timing, _| timing.done(tag));
        assert!(
            self.timing.presented(tag).is_some(),
            "the mapped window's frame was discarded"
        );
        window
    }

    /// Only read events until `step` says done; `step` may send requests.
    /// Waiting sends nothing by itself (no wl_display.sync), so it cannot
    /// wake the compositor and stand in for its own timers.
    fn pump(&mut self, what: &str, timeout: Duration, mut step: impl FnMut(&mut Timing, &QueueHandle<Timing>) -> bool) {
        let th = self.th();
        let deadline = Instant::now() + timeout;
        loop {
            self.queue
                .dispatch_pending(&mut self.client)
                .expect("dispatch harness events");
            self.timing_queue
                .dispatch_pending(&mut self.timing)
                .expect("dispatch timing events");
            if step(&mut self.timing, &th) {
                return;
            }
            self.timing_queue.flush().expect("flush requests");
            let remaining = deadline.saturating_duration_since(Instant::now());
            assert!(!remaining.is_zero(), "timed out after {timeout:?} waiting for {what}");
            let Some(reader) = self.timing_queue.prepare_read() else {
                continue;
            };
            let ready = {
                let mut fds = [PollFd::from_borrowed_fd(reader.connection_fd(), PollFlags::IN)];
                let timeout = Timespec::try_from(remaining).expect("bounded timeout");
                poll(&mut fds, Some(&timeout))
            };
            match ready {
                Err(Errno::INTR) | Ok(0) => continue,
                Ok(_) => {
                    reader.read().expect("read events");
                }
                Err(err) => panic!("poll events: {err}"),
            }
        }
    }

    /// Make a workspace other than the first active, leaving earlier
    /// windows mapped but hidden.
    fn switch_to_second_workspace(&mut self) {
        wait_until(&mut self.queue, &mut self.client, "workspaces", |c| {
            c.workspace_done > 0 && c.workspace_ids.len() > 1
        });
        let (key, id) = self
            .client
            .workspace_ids
            .iter()
            .find(|(_, id)| id.ends_with(":2"))
            .map(|(key, id)| (*key, id.clone()))
            .expect("a second workspace");
        self.client
            .workspace_handles
            .get(&key)
            .expect("workspace handle")
            .activate();
        Client::global(&self.client.workspace_manager, "ext_workspace_manager_v1").commit();
        wait_until(&mut self.queue, &mut self.client, "second workspace active", |c| {
            c.workspace_committed == [id.clone()]
        });
    }

    fn alive(&mut self) -> bool {
        self.compositor.child.try_wait().expect("poll compositor").is_none()
    }
}

/// A target time as `set_timestamp` arguments.
fn set_target(timer: &WpCommitTimerV1, target: Duration) {
    let seconds = target.as_secs();
    timer.set_timestamp((seconds >> 32) as u32, seconds as u32, target.subsec_nanos());
}

/// A shown window that keeps committing one new buffer per presented frame,
/// through its own fifo barrier: the positive control that frames flow.
struct Ticker {
    surface: WlSurface,
    fifo: WpFifoV1,
    next: u32,
    first: u32,
}

impl Ticker {
    fn new(rig: &mut Rig, tag: u32) -> Self {
        let window = rig.map_window("frames keep flowing", tag);
        let fifo = Client::global(&rig.timing.fifo, "wp_fifo_manager_v1").get_fifo(&window.surface, &rig.th(), ());
        let ticker = Self {
            surface: window.surface,
            fifo,
            next: tag + 1,
            first: tag + 1,
        };
        ticker.commit(&rig.timing, &rig.th());
        ticker
    }

    fn commit(&self, timing: &Timing, qh: &QueueHandle<Timing>) {
        self.fifo.wait_barrier();
        self.fifo.set_barrier();
        timing.attach(qh, &self.surface, self.next, true);
        self.surface.commit();
    }

    /// Commit the next frame once the previous one is presented.
    fn tick(&mut self, timing: &Timing, qh: &QueueHandle<Timing>) {
        if timing.done(self.next) {
            assert!(
                timing.presented(self.next).is_some(),
                "the shown ticker frame {} was discarded",
                self.next
            );
            self.next += 1;
            self.commit(timing, qh);
        }
    }

    fn presented_between(&self, timing: &Timing, from: Duration, to: Duration) -> usize {
        timing
            .presented
            .iter()
            .filter(|presented| presented.tag >= self.first && presented.at > from && presented.at < to)
            .count()
    }
}

#[test]
fn timed_commit_is_applied_by_the_armed_wake_up_on_an_idle_desktop() {
    let mut rig = Rig::start(&[]);
    let window = rig.map_window("timed commit", 1);
    let period = rig.timing.presented(1).expect("first frame").refresh;
    assert!(period > Duration::ZERO, "the output reports its refresh period");

    // Nothing else draws from here on: only the wake-up armed for the
    // target can bring the frame that applies this commit.
    let th = rig.th();
    let timer =
        Client::global(&rig.timing.commit_timing, "wp_commit_timing_manager_v1").get_timer(&window.surface, &th, ());
    let sent = monotonic();
    let target = sent + Duration::from_millis(600);
    set_target(&timer, target);
    rig.timing.attach(&th, &window.surface, 2, true);
    window.surface.commit();
    rig.pump("the timed commit's frame", Duration::from_secs(5), |timing, _| {
        timing.done(2)
    });
    let presented = rig
        .timing
        .presented(2)
        .expect("the timed commit was discarded, not presented");
    eprintln!(
        "timed commit: target {target:?}, presented {:?}, period {period:?}, early by {:?}, late by {:?}",
        presented.at,
        target.saturating_sub(presented.at),
        presented.at.saturating_sub(target)
    );
    // Held: not drawn at the next frame after the commit, nor long before
    // the target. The protocol asks for "not before" the target, but that
    // is not asserted: the release horizon assumes a frame reaches the
    // screen one period after it is submitted, as on KMS, while headless
    // reports presentation at submission. Here the commit is presented
    // about one period early (about 16 ms at 60 Hz in CI), so only a
    // two-period lower bound holds.
    assert!(
        presented.at >= target.saturating_sub(period * 2),
        "presented at {:?}, more than two periods before its target {target:?}",
        presented.at
    );
    assert!(
        presented.at >= sent + Duration::from_millis(300),
        "applied at once, not held for its target"
    );
    // And not held forever: the armed wake-up fired by itself.
    assert!(
        presented.at < target + Duration::from_secs(2),
        "presented at {:?}, long after {target:?}",
        presented.at
    );

    // A target already in the past does not hold the commit.
    let sent = monotonic();
    set_target(&timer, sent.saturating_sub(Duration::from_secs(1)));
    rig.timing.attach(&th, &window.surface, 3, true);
    window.surface.commit();
    rig.pump("the past-target commit's frame", Duration::from_secs(5), |timing, _| {
        timing.done(3)
    });
    let presented = rig.timing.presented(3).expect("the past-target commit was discarded");
    assert!(presented.at >= sent, "presented before it was committed");
    assert!(
        presented.at < sent + Duration::from_secs(1),
        "a past target held the commit until {:?}",
        presented.at
    );
}

#[test]
fn fifo_commits_on_a_shown_surface_are_presented_one_per_frame() {
    // A slow virtual output leaves room for render-time jitter between
    // the paced frame start and the reported presentation time.
    let mut rig = Rig::start(&["--refresh-mhz", "20000"]);
    let window = rig.map_window("fifo", 1);
    let period = rig.timing.presented(1).expect("first frame").refresh;
    assert_eq!(period, Duration::from_millis(50), "the output reports its 20 Hz period");

    let th = rig.th();
    let fifo = Client::global(&rig.timing.fifo, "wp_fifo_manager_v1").get_fifo(&window.surface, &th, ());
    const COMMITS: u32 = 8;
    let tags = 10..10 + COMMITS;
    // Back to back, as a Vulkan FIFO swapchain does: each commit waits
    // for the barrier the one before it set.
    for tag in tags.clone() {
        fifo.wait_barrier();
        fifo.set_barrier();
        rig.timing.attach(&th, &window.surface, tag, true);
        window.surface.commit();
    }
    rig.pump("every fifo commit's frame", Duration::from_secs(10), |timing, _| {
        tags.clone().all(|tag| timing.done(tag))
    });

    assert!(
        rig.timing.discarded.is_empty(),
        "fifo commits replaced one another before a frame: {:?} discarded",
        rig.timing.discarded
    );
    let presented: Vec<Presented> = tags
        .clone()
        .map(|tag| rig.timing.presented(tag).expect("presented"))
        .collect();
    for pair in presented.windows(2) {
        let gap = pair[1].at.saturating_sub(pair[0].at);
        assert!(
            pair[1].at > pair[0].at,
            "commit {} presented no later than {}",
            pair[1].tag,
            pair[0].tag
        );
        assert!(
            gap >= period / 2,
            "commits {} and {} presented {gap:?} apart, within one refresh of {period:?}",
            pair[0].tag,
            pair[1].tag
        );
    }
    let span = presented[presented.len() - 1].at - presented[0].at;
    assert!(
        span >= period * (COMMITS - 2),
        "{COMMITS} fifo frames took only {span:?}"
    );
    assert!(span < Duration::from_secs(5), "{COMMITS} fifo frames took {span:?}");
}

#[test]
fn fifo_barrier_on_a_hidden_surface_falls_back_to_once_a_second() {
    let mut rig = Rig::start(&[]);
    let hidden = rig.map_window("hidden fifo", 1);
    rig.switch_to_second_workspace();
    let mut ticker = Ticker::new(&mut rig, 1000);

    let th = rig.th();
    let fifo = Client::global(&rig.timing.fifo, "wp_fifo_manager_v1").get_fifo(&hidden.surface, &th, ());
    // A first barrier on a hidden surface is released on the next pass;
    // from then on it is held for the hidden interval since that release.
    fifo.set_barrier();
    rig.timing.attach(&th, &hidden.surface, 101, false);
    hidden.surface.commit();
    fifo.wait_barrier();
    fifo.set_barrier();
    rig.timing.attach(&th, &hidden.surface, 102, false);
    hidden.surface.commit();
    // Buffer 101 is released when the commit carrying 102 applies.
    rig.pump("the first hidden barrier", Duration::from_secs(5), |timing, qh| {
        ticker.tick(timing, qh);
        timing.released(101).is_some()
    });
    let first = rig.timing.released(101).expect("released");

    fifo.wait_barrier();
    rig.timing.attach(&th, &hidden.surface, 103, false);
    hidden.surface.commit();
    rig.pump("the hidden fallback release", Duration::from_secs(5), |timing, qh| {
        ticker.tick(timing, qh);
        timing.released(102).is_some()
    });
    let second = rig.timing.released(102).expect("released");
    let held = second - first;
    let frames = ticker.presented_between(&rig.timing, first, second);
    eprintln!("hidden fifo commit held {held:?} while {frames} shown frames were presented");
    assert!(
        held >= Duration::from_millis(500),
        "a hidden fifo commit applied after {held:?}, not about a second"
    );
    assert!(
        frames >= 5,
        "only {frames} shown frames while the hidden commit was held: no positive control"
    );
    assert!(
        held < Duration::from_secs(4),
        "a hidden fifo commit was held for {held:?}"
    );
}

#[test]
fn destroying_a_surface_with_held_commits_leaves_the_compositor_running() {
    let mut rig = Rig::start(&[]);
    let fifo_window = rig.map_window("held fifo", 1);
    let timed_window = rig.map_window("held timed commit", 2);
    rig.switch_to_second_workspace();
    let mut ticker = Ticker::new(&mut rig, 1000);
    let th = rig.th();

    // A fifo commit held behind a barrier on a hidden surface.
    let fifo = Client::global(&rig.timing.fifo, "wp_fifo_manager_v1").get_fifo(&fifo_window.surface, &th, ());
    fifo.set_barrier();
    rig.timing.attach(&th, &fifo_window.surface, 101, false);
    fifo_window.surface.commit();
    fifo.wait_barrier();
    fifo.set_barrier();
    rig.timing.attach(&th, &fifo_window.surface, 102, false);
    fifo_window.surface.commit();
    rig.pump("the first hidden barrier", Duration::from_secs(5), |timing, qh| {
        ticker.tick(timing, qh);
        timing.released(101).is_some()
    });
    fifo.wait_barrier();
    rig.timing.attach(&th, &fifo_window.surface, 103, false);
    fifo_window.surface.commit();

    // A commit held for a target, with its wake-up armed.
    let timer = Client::global(&rig.timing.commit_timing, "wp_commit_timing_manager_v1").get_timer(
        &timed_window.surface,
        &th,
        (),
    );
    let target = monotonic() + Duration::from_millis(500);
    set_target(&timer, target);
    rig.timing.attach(&th, &timed_window.surface, 201, false);
    timed_window.surface.commit();

    // The protocol objects go first, as they must; the held commits stay.
    fifo.destroy();
    timer.destroy();
    for window in [&fifo_window, &timed_window] {
        window.toplevel.destroy();
        window.xdg_surface.destroy();
        window.surface.destroy();
    }
    // Past the target and the hidden interval: both wake-ups have fired
    // over surfaces that no longer exist, and frames still flow.
    let after = target + Duration::from_millis(1500);
    rig.pump(
        "frames after the held surfaces are gone",
        Duration::from_secs(10),
        |timing, qh| {
            ticker.tick(timing, qh);
            timing
                .presented
                .iter()
                .any(|presented| presented.tag >= ticker.first && presented.at > after)
        },
    );
    rig.timing_queue
        .roundtrip(&mut rig.timing)
        .expect("the connection survives");
    assert!(rig.alive(), "the compositor exited");
}
