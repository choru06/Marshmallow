// SPDX-License-Identifier: GPL-3.0-or-later
//! Opt-in local request channel; the compositor's keyboard binding is the
//! only approval path. No client can supply a filename or start by IPC alone.
use std::{
    ffi::OsStr,
    fs,
    io::{self, Read, Write},
    os::unix::{fs::{FileTypeExt, MetadataExt, PermissionsExt}, net::{UnixListener, UnixStream}},
    path::PathBuf,
    time::{Duration, Instant},
};

use crate::{recording::MAX_SECONDS, recording_lease::RecordingLease, render::capture_id, state::State};
use smithay::reexports::calloop::{
    generic::Generic, timer::{TimeoutAction, Timer}, Interest, Mode, PostAction, RegistrationToken,
};

const REQUEST_TIMEOUT: Duration = Duration::from_secs(2);
const CONSENT_TIMEOUT: Duration = Duration::from_secs(20);

fn invalid(message: &str) -> io::Error {
    io::Error::other(message)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Phase {
    Request,
    Consent,
    Connecting,
    Recording,
    Stopping,
}

struct Lease {
    stream: UnixStream,
    recording_lease: Option<RecordingLease>,
    phase: Phase,
    deadline: Instant,
}

impl Lease {
    fn new(stream: UnixStream) -> io::Result<Self> {
        stream.set_nonblocking(true)?;
        Ok(Self {
            stream, recording_lease: None, phase: Phase::Request,
            deadline: Instant::now() + REQUEST_TIMEOUT,
        })
    }

    // Bounded reads and replies; a slow or malformed peer loses its lease.
    // No input buffer or arbitrary path crosses this boundary.
    fn command(&mut self) -> io::Result<Option<u8>> {
        let mut bytes = [0; 2];
        match self.stream.read(&mut bytes) {
            Ok(1) if matches!(bytes[0], b'R' | b'S' | b'A') => Ok(Some(bytes[0])),
            Err(err) if err.kind() == io::ErrorKind::WouldBlock => Ok(None),
            _ => Err(invalid("recording client disconnected or invalid command")),
        }
    }

    fn reply(&mut self, line: &str) -> bool {
        let bytes = format!("{line}\n");
        bytes.len() <= 8192 && self.stream.write(bytes.as_bytes()).is_ok_and(|n| n == bytes.len())
    }

    fn awaiting_confirmation(&self, now: Instant) -> bool {
        self.phase == Phase::Consent && now < self.deadline
    }
}

pub struct Control {
    listener: UnixListener,
    path: PathBuf,
    identity: (u64, u64),
    lease: Option<Lease>,
    source: Option<(Watch, RegistrationToken)>,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Watch {
    Listener,
    Client,
    Capture,
}

fn dispatch(state: &mut State) {
    if let Some(mut control) = state.recording_control.take() {
        control.poll(state);
        state.recording_control = Some(control);
    }
}

/// Reconcile after dispatch, including lock revocation and keyboard approval.
/// While a lease exists the listening socket must not wake the loop for a
/// queued second client. Only an active or draining encoder needs ticks.
pub fn sync_source(state: &mut State) -> io::Result<()> {
    let Some(control) = state.recording_control.as_mut() else { return Ok(()) };
    let watch = if state.recording.is_some() {
        Watch::Capture
    } else if control.lease.is_some() {
        Watch::Client
    } else {
        Watch::Listener
    };
    if control.source.as_ref().is_some_and(|(active, _)| *active == watch) {
        return Ok(());
    }
    let handle = &state.loop_handle;
    if let Some((_, token)) = control.source.take() {
        handle.remove(token);
    }
    let token = match watch {
        Watch::Listener => handle.insert_source(
            Generic::new(control.listener.try_clone()?, Interest::READ, Mode::Level),
            |_, _, state| {
                dispatch(state);
                Ok(PostAction::Continue)
            },
        ).map_err(|err| invalid(&err.to_string()))?,
        Watch::Client => {
            let peer = control.lease.as_ref().ok_or_else(|| invalid("missing recording client"))?;
            handle.insert_source(
                Generic::new(peer.stream.try_clone()?, Interest::READ, Mode::Level),
                |_, _, state| {
                    // A lock or timeout can revoke the lease earlier in this
                    // same dispatch. Do not accept a new peer on the old fd.
                    if state.recording_control.as_ref().is_some_and(|c| c.lease.is_some()) {
                        dispatch(state);
                    }
                    Ok(PostAction::Continue)
                },
            ).map_err(|err| invalid(&err.to_string()))?
        }
        Watch::Capture => handle.insert_source(Timer::immediate(), |_, _, state| {
            dispatch(state);
            TimeoutAction::ToDuration(Duration::from_millis(20))
        }).map_err(|err| invalid(&err.to_string()))?,
    };
    control.source = Some((watch, token));
    Ok(())
}

impl Control {
    pub fn bind(socket: &OsStr) -> io::Result<Self> {
        let runtime = std::env::var_os("XDG_RUNTIME_DIR").map(PathBuf::from)
            .filter(|path| path.is_absolute()).ok_or_else(|| invalid("private runtime directory required"))?;
        let info = fs::symlink_metadata(&runtime)?;
        if !info.is_dir() || info.mode() & 0o077 != 0 || info.uid() != fs::metadata("/proc/self")?.uid() {
            return Err(invalid("private runtime directory required"));
        }
        let name = socket.to_str().filter(|name| !name.is_empty() && name.len() <= 64
            && !name.starts_with('.') && name.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.')))
            .ok_or_else(|| invalid("invalid display socket"))?;
        let path = runtime.join(format!("marshmallow-record-{name}.sock"));
        // Never unlink an existing path to take over another session's socket.
        let listener = UnixListener::bind(&path)?;
        let info = fs::symlink_metadata(&path)?;
        let control = Self { listener, path, identity: (info.dev(), info.ino()), lease: None, source: None };
        fs::set_permissions(&control.path, fs::Permissions::from_mode(0o600))?;
        control.listener.set_nonblocking(true)?;
        Ok(control)
    }

    pub fn awaiting_confirmation(&self) -> bool {
        self.lease.as_ref().is_some_and(|lease| lease.awaiting_confirmation(Instant::now()))
    }

    /// The existing maintenance heartbeat releases silent peers. Command
    /// handling and keyboard confirmation still check the exact deadline.
    pub fn expire_request(&mut self) {
        if self.lease.as_ref().is_some_and(|lease| {
            matches!(lease.phase, Phase::Request | Phase::Consent) && Instant::now() >= lease.deadline
        }) {
            self.revoke();
        }
    }

    pub fn revoke(&mut self) {
        if let Some(mut lease) = self.lease.take() {
            lease.reply("cancelled");
        }
    }

    fn destination() -> io::Result<PathBuf> {
        let home = std::env::var_os("HOME").map(PathBuf::from)
            .filter(|path| path.is_absolute()).ok_or_else(|| invalid("home directory unavailable"))?;
        let directory = home.join("Videos/Recordings");
        fs::create_dir_all(&directory)?;
        let directory = directory.canonicalize()?;
        if directory.file_name() != Some(OsStr::new("Recordings")) {
            return Err(invalid("recording folder changed"));
        }
        let path = directory.join(format!("marshmallow-native-{}.webm", capture_id()));
        if !path.to_str().is_some_and(|path| path.len() <= 4096 && !path.chars().any(char::is_control)) {
            return Err(invalid("invalid recording path"));
        }
        Ok(path)
    }

    /// Called only by the compositor input binding, never by an IPC command.
    pub fn confirm(&mut self, state: &mut State) {
        let Some(mut lease) = self.lease.take() else { return; };
        if !lease.awaiting_confirmation(Instant::now()) || state.lock.is_locked()
            || !matches!(lease.command(), Ok(None)) {
            lease.reply("cancelled");
            return;
        }
        let Some(recording_lease) = lease.recording_lease.take() else {
            lease.reply("error");
            return;
        };
        if !lease.reply("connecting") {
            return;
        }
        let result = Self::destination().and_then(|path| state.begin_recording(&path, MAX_SECONDS, recording_lease));
        if result.is_err() {
            lease.reply("error");
            return;
        }
        lease.phase = Phase::Connecting;
        self.lease = Some(lease);
    }

    fn abort(state: &mut State) {
        if let Some(recording) = state.recording.as_mut() {
            recording.abort();
        }
    }

    /// One nonblocking step per readiness event or capture tick.
    /// At most one client and one recording; queued connections cannot
    /// approve each other. A missing client always revokes an active capture.
    pub fn poll(&mut self, state: &mut State) {
        if self.lease.is_none() {
            if state.recording.is_some() {
                Self::abort(state);
                let _ = state.tick_recording(|| false);
                return;
            }
            if let Ok((stream, _)) = self.listener.accept() {
                if let Ok(lease) = Lease::new(stream) {
                    self.lease = Some(lease);
                }
            }
        }
        let Some(mut lease) = self.lease.take() else { return; };
        if state.lock.is_locked() {
            Self::abort(state);
            lease.reply("cancelled");
            return;
        }
        let now = Instant::now();
        let command = match lease.command() {
            Ok(command) => command,
            Err(_) => { Self::abort(state); return; }
        };
        match (lease.phase, command) {
            (Phase::Request, Some(b'R')) if now < lease.deadline => {
                match RecordingLease::acquire() {
                    Ok(recording_lease) => lease.recording_lease = Some(recording_lease),
                    Err(err) => {
                        tracing::warn!(%err, "recording lease unavailable");
                        lease.reply("error");
                        return;
                    }
                }
                lease.phase = Phase::Consent;
                lease.deadline = now + CONSENT_TIMEOUT;
                if !lease.reply("selecting") { return; }
            }
            (Phase::Request | Phase::Consent, Some(b'S' | b'A')) => {
                lease.reply("cancelled");
                return;
            }
            (Phase::Request | Phase::Consent, None) if now >= lease.deadline => {
                lease.reply("cancelled");
                return;
            }
            (Phase::Connecting | Phase::Recording, Some(b'S')) => {
                if let Some(recording) = state.recording.as_mut() {
                    recording.stop(now);
                }
                lease.phase = Phase::Stopping;
                if !lease.reply("stopping") { Self::abort(state); return; }
            }
            (Phase::Stopping, Some(b'S')) | (_, None) => {}
            (_, Some(b'A')) => {
                Self::abort(state);
                lease.reply("cancelled");
                return;
            }
            _ => {
                Self::abort(state);
                lease.reply("error");
                return;
            }
        }
        if matches!(lease.phase, Phase::Request | Phase::Consent) {
            self.lease = Some(lease);
            return;
        }
        if let Some(result) = state.tick_recording(|| matches!(lease.command(), Ok(None | Some(b'S')))) {
            if lease.phase != Phase::Stopping && !lease.reply("stopping") { return; }
            match result {
                Ok(path) => {
                    if let Some(path) = path.to_str() {
                        lease.reply(&format!("saved\t{path}"));
                    } else {
                        lease.reply("error");
                    }
                }
                Err(_) => { lease.reply("error"); }
            }
            return;
        }
        if let Some(recording) = state.recording.as_ref() {
            if recording.stopping() && lease.phase != Phase::Stopping {
                lease.phase = Phase::Stopping;
                if !lease.reply("stopping") { Self::abort(state); return; }
            } else if recording.active() && recording.captured > 0 && lease.phase == Phase::Connecting {
                lease.phase = Phase::Recording;
                if !lease.reply("recording") { Self::abort(state); return; }
            }
            self.lease = Some(lease);
        } else {
            lease.reply("error");
        }
    }
}

impl Drop for Control {
    fn drop(&mut self) {
        if fs::symlink_metadata(&self.path).is_ok_and(|info| info.file_type().is_socket()
            && (info.dev(), info.ino()) == self.identity) {
            let _ = fs::remove_file(&self.path);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_single_known_commands_are_accepted() {
        let (server, mut client) = UnixStream::pair().unwrap();
        let mut lease = Lease::new(server).unwrap();
        assert_eq!(lease.command().unwrap(), None);
        client.write_all(b"R").unwrap();
        assert_eq!(lease.command().unwrap(), Some(b'R'));
        client.write_all(b"RS").unwrap();
        assert!(lease.command().is_err());
        drop(client);
        assert!(lease.command().is_err());
    }

    #[test]
    fn approval_requires_consent_phase_and_unexpired_deadline() {
        let (server, _client) = UnixStream::pair().unwrap();
        let mut lease = Lease::new(server).unwrap();
        assert!(!lease.awaiting_confirmation(Instant::now()));
        lease.phase = Phase::Consent;
        assert!(lease.awaiting_confirmation(Instant::now()));
        assert!(!lease.awaiting_confirmation(lease.deadline));
        lease.phase = Phase::Recording;
        assert!(!lease.awaiting_confirmation(Instant::now()));
    }
}
