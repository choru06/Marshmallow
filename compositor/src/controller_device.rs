// SPDX-License-Identifier: GPL-3.0-or-later
//! Optional native session gamepad reader. No EVIOCGRAB, no uinput, no
//! arbitrary key injection; games continue to receive their own evdev events.
use std::{fs::{self, File}, io::{self, Read}, os::{fd::{AsFd, OwnedFd}, unix::fs::{FileTypeExt, MetadataExt}},
    path::{Path, PathBuf}, time::{Duration, Instant}};
use smithay::{backend::session::{libseat::LibSeatSession, Session},
    wayland::keyboard_shortcuts_inhibit::KeyboardShortcutsInhibitorSeat,
    reexports::{calloop::{LoopHandle, RegistrationToken, timer::{Timer, TimeoutAction}}, rustix::fs::OFlags}};
use crate::{backend::Backend, controller::{self, Command, Navigation, ResultFrame, EVENT_SIZE}, state::State};

pub(crate) struct Config { pub path: PathBuf, pub stick_range: Option<(i32,i32)> }

struct BrokerFd { session: LibSeatSession, fd: Option<OwnedFd> }
impl Drop for BrokerFd {
    fn drop(&mut self) {
        if let Some(fd) = self.fd.take() {
            if let Err(err) = self.session.close(fd) { tracing::warn!(%err, "controller broker release failed"); }
        }
    }
}

fn joystick_property(data: &str, seat: &str) -> bool {
    let property = |name: &str| data.lines().filter_map(|line| line.strip_prefix("E:"))
        .filter_map(|line| line.split_once('=')).find_map(|(key, value)| (key == name).then_some(value));
    property("ID_INPUT_JOYSTICK") == Some("1")
        && property("ID_INPUT_KEYBOARD") != Some("1")
        && property("ID_SEAT").unwrap_or("seat0") == seat
}

fn validated_path(path: &Path, seat: &str) -> Result<(PathBuf,u64), String> {
    // Stable symlink avoids silently opening an unrelated recycled eventN on
    // resume. Udev's input classification and seat are checked before open.
    let parent = path.parent().ok_or("missing controller path parent")?;
    if !(parent == Path::new("/dev/input/by-id") || parent == Path::new("/dev/input/by-path"))
        || !path.file_name().and_then(|n| n.to_str()).is_some_and(|n| n.ends_with("-event-joystick")) {
        return Err("controller requires /dev/input/by-id or by-path/*-event-joystick".into());
    }
    let target = path.canonicalize().map_err(|e| e.to_string())?;
    let name = target.file_name().and_then(|n| n.to_str()).ok_or("invalid evdev node")?;
    if target.parent() != Some(Path::new("/dev/input"))
        || !name.strip_prefix("event").is_some_and(|suffix| !suffix.is_empty() && suffix.bytes().all(|b| b.is_ascii_digit())) {
        return Err("controller path does not resolve to an evdev node".into());
    }
    let metadata = fs::metadata(&target).map_err(|e| e.to_string())?;
    if !metadata.file_type().is_char_device() { return Err("controller is not a character device".into()); }
    let dev = fs::read_to_string(Path::new("/sys/class/input").join(name).join("dev")).map_err(|e| e.to_string())?;
    let dev = dev.trim();
    if !dev.split_once(':').is_some_and(|(a,b)| !a.is_empty() && !b.is_empty()
        && a.bytes().all(|c| c.is_ascii_digit()) && b.bytes().all(|c| c.is_ascii_digit())) {
        return Err("invalid sysfs device identity".into());
    }
    let data = fs::read_to_string(Path::new("/run/udev/data").join(format!("c{dev}"))).map_err(|e| e.to_string())?;
    if !joystick_property(&data, seat) { return Err("controller is not a joystick assigned to this seat".into()); }
    Ok((target,metadata.rdev()))
}

struct Reader {
    // Drop duplicated reader before returning the broker's original fd.
    file: File,
    _broker: BrokerFd,
    control: ControllerSession,
    started: Instant,
    last_poll: Instant,
}

struct ControllerSession {
    navigation: Navigation,
    owner: Option<u64>,
}

impl Reader {
    fn open(session: LibSeatSession, config: &Config) -> Result<Self,String> {
        if !session.is_active() { return Err("controller requires active libseat session".into()); }
        let (path, dev) = validated_path(&config.path, &session.seat())?;
        let mut session = session;
        let fd = session.open(&path, OFlags::RDONLY | OFlags::CLOEXEC | OFlags::NONBLOCK).map_err(|e| e.to_string())?;
        let broker = BrokerFd { session, fd: Some(fd) };
        let file = broker.fd.as_ref().ok_or("missing broker fd")?.as_fd().try_clone_to_owned().map(File::from).map_err(|e| e.to_string())?;
        if file.metadata().map_err(|e| e.to_string())?.rdev() != dev
            || validated_path(&config.path, &broker.session.seat())? != (path, dev) {
            return Err("controller identity changed during open".into());
        }
        let flags = smithay::reexports::rustix::fs::fcntl_getfl(&file).map_err(|e| e.to_string())?;
        smithay::reexports::rustix::fs::fcntl_setfl(&file, flags | OFlags::NONBLOCK).map_err(|e| e.to_string())?;
        let now = Instant::now();
        Ok(Self { file, _broker: broker, control: ControllerSession::new(config.stick_range),
            started: now, last_poll: now })
    }
}

impl ControllerSession {
    fn new(stick_range: Option<(i32,i32)>) -> Self {
        Self { navigation: Navigation::new(stick_range), owner: None }
    }

    fn revoke(&mut self) {
        self.owner = None;
        self.navigation.set_active(false);
        self.navigation.discard_frame();
    }

    fn sync(&mut self, state: &State) {
        let owns = state.overview.is_some() && self.owner == Some(state.overview_input_epoch)
            && allowed(state) && state.overview_buttons.is_empty() && state.overview_touches.is_empty();
        if !owns && self.owner.is_some() { self.revoke(); }
        self.navigation.set_active(owns);
        if !allowed(state) || !state.overview_buttons.is_empty() || !state.overview_touches.is_empty() {
            self.navigation.discard_frame();
        }
    }

    fn finish_poll(&mut self, state: &State, delayed: bool) {
        // Even if no SYN_REPORT arrived, a press read under a blocked gate
        // must not become a Guide/Confirm once the gate reopens.
        self.sync(state);
        if delayed { self.navigation.discard_frame(); }
    }

    fn command(&mut self, state: &mut State, command: Command) {
        state.validate_overview();
        self.sync(state);
        if !allowed(state) || !state.overview_buttons.is_empty() || !state.overview_touches.is_empty() { return; }
        if command == Command::Guide {
            if self.owner.is_some() {
                state.cancel_overview_or_search();
            } else {
                if state.overview.is_none() {
                    if !state.can_open_overview() { return; }
                    state.toggle_overview();
                }
                if state.overview.is_some() {
                    state.cancel_overview_press();
                    self.owner = Some(state.overview_input_epoch);
                }
            }
        } else {
            if self.owner.is_none() { return; }
            state.overview_scroll.reset();
            match command {
                Command::Move(dir) => state.navigate_overview(dir),
                Command::Page(next) => state.step_overview(!next, true),
                Command::Confirm => state.confirm_overview(),
                Command::Cancel => state.cancel_overview_or_search(),
                Command::Guide => {}
            }
        }
        state.idle_notifier_state.notify_activity(&state.seat);
        self.sync(state);
    }

}

impl Reader {
    fn poll(&mut self, state: &mut State) -> Result<(), String> {
        self.control.sync(state);
        let instant = Instant::now();
        let delayed = instant.saturating_duration_since(self.last_poll) > Duration::from_millis(250);
        self.last_poll = instant;
        if delayed { self.control.revoke(); }
        let now = instant.saturating_duration_since(self.started).as_millis().min(u128::from(u64::MAX)) as u64;
        let mut buffer = [0u8; EVENT_SIZE * 256];
        let read = match self.file.read(&mut buffer) {
            Ok(0) => return Err("controller disconnected".into()),
            Ok(n) => n,
            Err(err) if err.kind() == io::ErrorKind::WouldBlock || err.kind() == io::ErrorKind::Interrupted => 0,
            Err(err) => return Err(err.to_string()),
        };
        if read % EVENT_SIZE != 0 { return Err("partial evdev record".into()); }
        // A full batch may hide a pending SYN_DROPPED or a stale activation
        // behind the read boundary. Prefer explicit restart over replay.
        if read == buffer.len() { return Err("controller event backlog exceeded safe bound".into()); }
        // Fail closed before dispatching any action in a read containing
        // SYN_DROPPED, including good-looking frames before the marker.
        if buffer[..read].chunks_exact(EVENT_SIZE).any(|record|
            controller::decode(record).is_some_and(controller::is_lost)) {
            return Err("controller event synchronization lost; restart to re-arm".into());
        }
        let mut acted = false;
        for record in buffer[..read].chunks_exact(EVENT_SIZE) {
            let event = controller::decode(record).ok_or("malformed controller record")?;
            match self.control.navigation.event(event, now) {
                ResultFrame::Lost => return Err("controller event synchronization lost; restart to re-arm".into()),
                ResultFrame::Action(command) if !delayed && !acted => {
                    self.control.command(state, command);
                    acted = true;
                }
                ResultFrame::Action(_) => self.control.navigation.discard_frame(),
                _ => {}
            }
        }
        self.control.finish_poll(state, delayed);
        if !delayed && !acted {
            if let Some(command) = self.control.navigation.tick(now) { self.control.command(state, command); }
        }
        Ok(())
    }
}

fn allowed(state: &State) -> bool {
    matches!(&state.backend, Backend::Headless(backend) if !backend.failed() && !backend.is_suspended())
        && state.can_toggle_desktop() && !state.seat.keyboard_shortcuts_inhibited()
        && !state.pointer_constrained() && state.viewport_swipe.is_none()
        && state.snap_assist.is_none() && !state.assist_pointer.active() && !state.assist_touch.active()
        && !state.touch_input.has_contacts()
        && !matches!(&state.focus, Some(crate::wm::focus::FocusTarget::Layer(_) | crate::wm::focus::FocusTarget::Lock(_)))
}

pub(crate) fn install(handle: &LoopHandle<'static,State>, session: LibSeatSession, config: Option<&Config>) -> Option<RegistrationToken> {
    let config = config?;
    let mut reader = match Reader::open(session.clone(), config) {
        Ok(reader) => reader,
        Err(err) => { tracing::warn!(%err, "controller navigation unavailable"); return None; }
    };
    let period = Duration::from_millis(16);
    // Bounded optional polling avoids a blocking read and does not consume
    // input while the broker session is inactive. No timer in default mode.
    match handle.insert_source(Timer::from_duration(period), move |_,_,state| {
        if !session.is_active() { return TimeoutAction::Drop; }
        match reader.poll(state) {
            Ok(()) => TimeoutAction::ToDuration(period),
            Err(err) => {
                tracing::warn!(%err, "controller navigation disabled");
                TimeoutAction::Drop
            }
        }
    }) {
        Ok(token) => Some(token),
        Err(err) => { tracing::warn!(%err, "controller registration failed"); None }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn controller_session_requires_explicit_claim_and_never_injects_client_keys() {
        use crate::test_support::TestServer;
        let mut server = TestServer::new();
        let mut client = server.connect();
        let _first = server.window(&mut client, 240, 160);
        let _second = server.window(&mut client, 240, 160);
        let mut controller = ControllerSession::new(None);
        let initial_keys = client.data.keyboard_keys.len();
        let initial_buttons = client.data.pointer_buttons.len();
        controller.command(&mut server.state, Command::Confirm);
        assert!(server.state.overview.is_none());
        controller.command(&mut server.state, Command::Guide);
        assert!(server.state.overview.is_some());
        assert_eq!(controller.owner, Some(server.state.overview_input_epoch));
        controller.command(&mut server.state, Command::Move(crate::overview::Direction::Right));
        // A deliberate other-modality event or reflow revokes ownership.
        server.state.overview_input_epoch = server.state.overview_input_epoch.wrapping_add(1);
        controller.command(&mut server.state, Command::Confirm);
        assert!(server.state.overview.is_some());
        assert!(controller.owner.is_none());
        controller.command(&mut server.state, Command::Guide);
        assert!(controller.owner.is_some());
        server.state.close_overview();
        server.state.toggle_overview();
        controller.command(&mut server.state, Command::Confirm);
        assert!(server.state.overview.is_some());
        assert!(controller.owner.is_none());
        controller.command(&mut server.state, Command::Guide);
        controller.command(&mut server.state, Command::Cancel);
        assert!(server.state.overview.is_none());
        server.state.lock = crate::state::LockState::Locked;
        controller.command(&mut server.state, Command::Guide);
        assert!(server.state.overview.is_none());
        server.roundtrip(&mut client);
        assert_eq!(client.data.keyboard_keys.len(), initial_keys);
        assert_eq!(client.data.pointer_buttons.len(), initial_buttons);
    }

    #[test]
    fn blocked_poll_cannot_claim_overview_after_unlock_mid_frame() {
        use crate::controller::Event;
        use crate::test_support::TestServer;
        let mut server = TestServer::new();
        let mut client = server.connect();
        let _window = server.window(&mut client, 240, 160);
        let mut controller = ControllerSession::new(None);
        server.state.lock = crate::state::LockState::Locked;
        controller.sync(&server.state);
        let guide = Event { kind: 1, code: 0x13c, value: 1 };
        let report = Event { kind: 0, code: 0, value: 0 };
        assert_eq!(controller.navigation.event(guide, 1), ResultFrame::Pending);
        // Same boundary used by the reader after processing each poll.
        controller.finish_poll(&server.state, false);
        server.state.lock = crate::state::LockState::Unlocked;
        controller.sync(&server.state);
        assert_eq!(controller.navigation.event(report, 2), ResultFrame::Idle);
        assert!(server.state.overview.is_none());
        controller.navigation.event(Event { value: 0, ..guide }, 3);
        assert_eq!(controller.navigation.event(report, 3), ResultFrame::Idle);
        controller.navigation.event(guide, 4);
        assert_eq!(controller.navigation.event(report, 4), ResultFrame::Action(Command::Guide));
        controller.command(&mut server.state, Command::Guide);
        assert!(server.state.overview.is_some());
    }

    #[test]
    fn classification_is_exact_and_seat_scoped() {
        assert!(joystick_property("E:ID_INPUT_JOYSTICK=1\n", "seat0"));
        assert!(!joystick_property("E:ID_INPUT_JOYSTICK=10\n", "seat0"));
        assert!(!joystick_property("E:ID_INPUT_JOYSTICK=1\nE:ID_INPUT_KEYBOARD=1\n", "seat0"));
        assert!(!joystick_property("E:ID_INPUT_JOYSTICK=1\nE:ID_SEAT=seat1\n", "seat0"));
        assert!(joystick_property("E:ID_INPUT_JOYSTICK=1\nE:ID_SEAT=seat1\n", "seat1"));
    }
}
