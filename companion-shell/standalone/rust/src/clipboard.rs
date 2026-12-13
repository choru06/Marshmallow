// SPDX-License-Identifier: MIT
//! Opt-in clipboard history: `--clipboard-watch MINUTES` owns one `wl-paste
//! --watch`, which runs `--clipboard-event` for each copy. Both write one JSON
//! line to the shell's pipe. Clipboard text is never logged, stored or put on
//! a command line.
use crate::{auto_lock::boottime, capture::{wait_child, Waited}};
use serde_json::{json, Value};
use std::{
    env, ffi::OsString, fs::File, io::{self, Read},
    os::{fd::{AsFd, AsRawFd, FromRawFd, OwnedFd, RawFd}, unix::process::CommandExt},
    process::{Child, Command, Stdio}, time::{Duration, Instant},
};

const MAX_TEXT: usize = 32768;
const TRANSFER_TIMEOUT: Duration = Duration::from_secs(2);
/// Waiting without a pidfd or a boot-time timer.
const FALLBACK_POLL: libc::c_int = 500;
/// Names the pipe an event process waits on before it writes. The watching
/// process closes the other end once its ready record is out: the shell drops
/// any copy that reaches it earlier as not yet recording.
const GATE: &str = "MARSHMALLOW_CLIPBOARD_GATE";

fn check(result: libc::c_int) -> io::Result<libc::c_int> {
    if result < 0 { Err(io::Error::last_os_error()) } else { Ok(result) }
}

/// Sleep until a descriptor is readable; negative descriptors are ignored.
/// Returns one flag per descriptor.
fn poll<const N: usize>(fds: [RawFd; N], timeout: libc::c_int) -> io::Result<[bool; N]> {
    let mut polled = fds.map(|fd| libc::pollfd { fd, events: libc::POLLIN, revents: 0 });
    // SAFETY: a valid array of N pollfds for the duration of the call.
    match check(unsafe { libc::poll(polled.as_mut_ptr(), N as libc::nfds_t, timeout) }) {
        Err(error) if error.kind() != io::ErrorKind::Interrupted => return Err(error),
        Err(_) => return Ok([false; N]),
        Ok(_) => (),
    }
    if polled.iter().any(|entry| entry.revents & (libc::POLLERR | libc::POLLNVAL) != 0) {
        return Err(io::ErrorKind::InvalidInput.into());
    }
    Ok(polled.map(|entry| entry.revents != 0))
}

// ---- one copy ------------------------------------------------------------------

/// The whole transfer, or None if it is too large or stalls: the sender can
/// stop before EOF, and a prefix of the selection must never be published.
fn read_transfer(mut input: impl Read + AsRawFd, timeout: Duration) -> io::Result<Option<Vec<u8>>> {
    let deadline = boottime() + timeout;
    let (mut raw, mut chunk) = (Vec::new(), [0; 4096]);
    while raw.len() <= MAX_TEXT {
        let remaining = deadline.saturating_sub(boottime());
        if remaining.is_zero() {
            return Ok(None);
        }
        // poll may pause in suspend: recheck the boot-time deadline regularly.
        let millis = remaining.min(Duration::from_millis(249)).as_millis() as libc::c_int + 1;
        if !poll([input.as_raw_fd()], millis)?[0] {
            continue;
        }
        let room = chunk.len().min(MAX_TEXT + 1 - raw.len());
        let count = input.read(&mut chunk[..room])?;
        if boottime() >= deadline {
            return Ok(None);
        }
        if count == 0 {
            return Ok(Some(raw));
        }
        raw.extend_from_slice(&chunk[..count]);
    }
    Ok(None)
}

/// Text worth recording. Unknown, nil, clear and sensitive states fail closed,
/// without reading. Not every app marks passwords as sensitive: the shell
/// warns before recording.
fn copied_text(state: Option<OsString>, input: impl Read + AsRawFd, timeout: Duration) -> io::Result<Option<String>> {
    if state.as_deref() != Some("data".as_ref()) {
        return Ok(None);
    }
    let Some(raw) = read_transfer(input, timeout)? else { return Ok(None) };
    let Ok(text) = String::from_utf8(raw) else { return Ok(None) };
    let blank = text.chars().all(|c| c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c));
    Ok((!blank && !text.contains('\0')).then_some(text))
}

pub fn run_event(emit: fn(&Value) -> io::Result<()>) -> io::Result<u8> {
    // A private handle: std's stdin buffers ahead of poll.
    let input = File::from(io::stdin().as_fd().try_clone_to_owned()?);
    if let Some(text) = copied_text(env::var_os("CLIPBOARD_STATE"), input, TRANSFER_TIMEOUT)? {
        await_gate(env::var_os(GATE), TRANSFER_TIMEOUT);
        emit(&json!({ "text": text }))?;
    }
    Ok(0)
}

/// Wait until the pipe named by `gate` is at end-of-file. Without a usable
/// descriptor, or after `limit`, the record is written anyway.
fn await_gate(gate: Option<OsString>, limit: Duration) {
    let Some(fd) = gate.and_then(|fd| fd.to_str()?.parse::<RawFd>().ok()).filter(|fd| *fd > 2) else { return };
    let deadline = boottime() + limit;
    loop {
        let remaining = deadline.saturating_sub(boottime());
        if remaining.is_zero() {
            return;
        }
        // As in read_transfer: recheck the boot-time deadline regularly.
        let millis = remaining.min(Duration::from_millis(249)).as_millis() as libc::c_int + 1;
        if !matches!(poll([fd], millis), Ok([false])) {
            return;
        }
    }
}

// ---- the watcher ---------------------------------------------------------------

/// SIGTERM and SIGINT as a readable descriptor instead of a default exit.
fn stop_signals() -> io::Result<OwnedFd> {
    // SAFETY: an initialized signal set; the new descriptor is owned here.
    unsafe {
        let mut set: libc::sigset_t = std::mem::zeroed();
        libc::sigemptyset(&mut set);
        libc::sigaddset(&mut set, libc::SIGTERM);
        libc::sigaddset(&mut set, libc::SIGINT);
        check(libc::sigprocmask(libc::SIG_BLOCK, &set, std::ptr::null_mut()))?;
        Ok(OwnedFd::from_raw_fd(check(libc::signalfd(-1, &set, libc::SFD_CLOEXEC))?))
    }
}

/// Turn the shell's death into SIGTERM. False if the shell is already gone.
pub(crate) fn guard_parent() -> io::Result<bool> {
    // SAFETY: plain process queries and a request with integer arguments.
    unsafe {
        let parent = libc::getppid();
        check(libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGTERM as libc::c_ulong))?;
        Ok(parent > 1 && libc::getppid() == parent)
    }
}

/// Readable once CLOCK_BOOTTIME, which includes suspend, reaches `deadline`.
fn alarm(deadline: Duration) -> io::Result<OwnedFd> {
    // SAFETY: a valid itimerspec; the new descriptor is owned here.
    unsafe {
        let timer = OwnedFd::from_raw_fd(check(libc::timerfd_create(libc::CLOCK_BOOTTIME, libc::TFD_CLOEXEC))?);
        let mut at: libc::itimerspec = std::mem::zeroed();
        at.it_value.tv_sec = deadline.as_secs() as libc::time_t;
        at.it_value.tv_nsec = libc::c_long::from(deadline.subsec_nanos() as i32);
        check(libc::timerfd_settime(timer.as_raw_fd(), libc::TFD_TIMER_ABSTIME, &at, std::ptr::null_mut()))?;
        Ok(timer)
    }
}

fn pidfd(pid: u32) -> io::Result<OwnedFd> {
    // SAFETY: pidfd_open has no memory arguments; the new descriptor is owned here.
    unsafe {
        let fd = libc::syscall(libc::SYS_pidfd_open, pid as libc::pid_t, 0);
        Ok(OwnedFd::from_raw_fd(check(fd as libc::c_int)?))
    }
}

/// A pipe whose read end is at end-of-file once the write end is closed.
fn gate_pipe() -> io::Result<(OwnedFd, OwnedFd)> {
    let mut ends = [0; 2];
    // SAFETY: a valid array for two descriptors, which are owned here.
    unsafe {
        check(libc::pipe2(ends.as_mut_ptr(), libc::O_CLOEXEC))?;
        Ok((OwnedFd::from_raw_fd(ends[0]), OwnedFd::from_raw_fd(ends[1])))
    }
}

/// `wl-paste` leading its own session, so each event process it started can be
/// stopped with it, including one still waiting for its input.
struct Watcher(Child);

impl Watcher {
    /// `gate` is the read end that the event processes inherit under GATE.
    fn spawn(mut command: Command, gate: &OwnedFd) -> io::Result<Self> {
        let gate = gate.as_raw_fd();
        command.stdin(Stdio::null()).stderr(Stdio::null()).env(GATE, gate.to_string());
        // SAFETY: only async-signal-safe calls between fork and exec.
        unsafe {
            command.pre_exec(move || {
                check(libc::fcntl(gate, libc::F_SETFD, 0))?;
                check(libc::setsid())?;
                // If this process is killed outright, recording must end too.
                check(libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGTERM as libc::c_ulong))?;
                let mut none: libc::sigset_t = std::mem::zeroed();
                libc::sigemptyset(&mut none);
                check(libc::sigprocmask(libc::SIG_SETMASK, &none, std::ptr::null_mut())).map(drop)
            });
        }
        command.spawn().map(Self)
    }

    /// The exit code, leaving the process unreaped so that its group id cannot
    /// be reused before `drop` signals it.
    fn exited(&self) -> io::Result<Option<u8>> {
        // SAFETY: a valid siginfo_t, zeroed so si_pid tells whether it was set.
        unsafe {
            let mut info: libc::siginfo_t = std::mem::zeroed();
            check(libc::waitid(libc::P_PID, self.0.id() as libc::id_t, &mut info,
                               libc::WEXITED | libc::WNOHANG | libc::WNOWAIT))?;
            if info.si_pid() == 0 {
                return Ok(None);
            }
            Ok(Some(if info.si_code == libc::CLD_EXITED { info.si_status() as u8 } else { 1 }))
        }
    }
}

impl Drop for Watcher {
    fn drop(&mut self) {
        let group = self.0.id() as libc::pid_t;
        // SAFETY: the unreaped child leads this group.
        unsafe { libc::killpg(group, libc::SIGTERM) };
        if !matches!(wait_child(&mut self.0, Instant::now() + Duration::from_secs(1), false), Ok(Waited::Exited(_))) {
            // SAFETY: as above.
            unsafe { libc::killpg(group, libc::SIGKILL) };
            let _ = self.0.wait();
        }
    }
}

/// Record until a stop signal, the limit or the watcher's own exit.
fn watch(command: Command, limit: Option<Duration>, stop: &OwnedFd, mut emit: impl FnMut(&Value) -> io::Result<()>) -> io::Result<u8> {
    let deadline = limit.map(|limit| boottime() + limit);
    let (gate, open) = gate_pipe()?;
    let watcher = Watcher::spawn(command, &gate)?;
    drop(gate);
    // The watcher may already be handing a copy to an event process. That one
    // waits until `open` closes, so ready reaches the shell first.
    emit(&json!({"ready": true}))?;
    drop(open);
    let child = pidfd(watcher.0.id()).ok();
    let timer = deadline.and_then(|deadline| alarm(deadline).ok());
    let raw = |fd: &Option<OwnedFd>| fd.as_ref().map_or(-1, AsRawFd::as_raw_fd);
    // Older kernels or a restricted syscall: look twice a second instead.
    let timeout = if child.is_none() || (deadline.is_some() && timer.is_none()) { FALLBACK_POLL } else { -1 };
    loop {
        if deadline.is_some_and(|deadline| boottime() >= deadline) {
            // Nothing may be recorded after the shell hears about the expiry.
            drop(watcher);
            emit(&json!({"expired": true}))?;
            return Ok(0);
        }
        if let Some(code) = watcher.exited()? {
            return Ok(code);
        }
        if poll([stop.as_raw_fd(), raw(&child), raw(&timer)], timeout)?[0] {
            return Ok(0);
        }
    }
}

fn limit(minutes: &str) -> Option<Option<Duration>> {
    match minutes {
        "0" => Some(None),
        "15" | "30" | "60" => minutes.parse().ok().map(|minutes: u64| Some(Duration::from_secs(minutes * 60))),
        _ => None,
    }
}

fn watch_command() -> io::Result<Command> {
    let mut command = Command::new("wl-paste");
    command.args(["--type", "text", "--watch"]).arg(env::current_exe()?).arg("--clipboard-event");
    Ok(command)
}

pub fn run_watch(minutes: &str, emit: fn(&Value) -> io::Result<()>) -> io::Result<u8> {
    let Some(limit) = limit(minutes) else { return Ok(2) };
    let result = stop_signals().and_then(|stop| {
        if !guard_parent()? {
            return Ok(0);
        }
        watch(watch_command()?, limit, &stop, emit)
    });
    result.or_else(|_| {
        emit(&json!({"ok": false, "error": "unavailable"}))?;
        Ok(1)
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{io::Write, os::unix::net::UnixStream, thread};

    fn text_of(payload: &[u8]) -> Option<String> {
        let (mut writer, reader) = UnixStream::pair().unwrap();
        let payload = payload.to_vec();
        let sender = thread::spawn(move || drop(writer.write_all(&payload)));
        let text = copied_text(Some("data".into()), reader, TRANSFER_TIMEOUT).unwrap();
        sender.join().unwrap();
        text
    }

    #[test]
    fn complete_transfers_keep_the_text_and_the_limits() {
        let full = "x".repeat(MAX_TEXT);
        for text in ["hello\n", "한글 😀", " a ", full.as_str()] {
            assert_eq!(text_of(text.as_bytes()).as_deref(), Some(text));
        }
        let long = vec![b'x'; MAX_TEXT + 1];
        for payload in [&long[..], b"", b"\xff", b"a\0b", b" \t\n", b"\x1c\x1f"] {
            assert_eq!(text_of(payload), None, "{} bytes", payload.len());
        }
    }

    #[test]
    fn a_stalled_transfer_discards_its_prefix() {
        let (mut writer, reader) = UnixStream::pair().unwrap();
        writer.write_all(b"partial").unwrap();
        let started = Instant::now();
        assert_eq!(copied_text(Some("data".into()), reader, Duration::from_millis(50)).unwrap(), None);
        assert!(started.elapsed() < Duration::from_secs(2));
    }

    #[test]
    fn other_states_never_read() {
        struct Untouchable;
        impl Read for Untouchable {
            fn read(&mut self, _: &mut [u8]) -> io::Result<usize> { panic!("read") }
        }
        impl AsRawFd for Untouchable {
            fn as_raw_fd(&self) -> RawFd { panic!("polled") }
        }
        for state in [Some("sensitive"), Some("nil"), Some("clear"), Some("unknown"), Some(""), None] {
            assert_eq!(copied_text(state.map(Into::into), Untouchable, TRANSFER_TIMEOUT).unwrap(), None);
        }
    }

    #[test]
    fn only_offered_durations_are_accepted() {
        assert_eq!(limit("0"), Some(None));
        assert_eq!(limit("15"), Some(Some(Duration::from_secs(900))));
        assert_eq!(limit("60"), Some(Some(Duration::from_secs(3600))));
        for bad in ["", "-1", "1", "030", "15 ", "999"] {
            assert_eq!(limit(bad), None, "{bad}");
        }
    }

    fn shell(script: &str) -> Command {
        let mut command = Command::new("sh");
        command.args(["-c", script]);
        command
    }

    /// The result and the emitted records; nothing ever signals `stop`.
    fn record(script: &str, limit: Option<Duration>) -> (u8, Vec<Value>) {
        let (stop, _quiet) = UnixStream::pair().unwrap();
        let stop = OwnedFd::from(stop);
        let mut records = Vec::new();
        let code = watch(shell(script), limit, &stop, |value| { records.push(value.clone()); Ok(()) }).unwrap();
        (code, records)
    }

    #[test]
    fn the_watchers_own_exit_ends_recording() {
        assert_eq!(record("sleep .1; exit 7", None), (7, vec![json!({"ready": true})]));
        assert_eq!(record("kill -KILL $$", None), (1, vec![json!({"ready": true})]));
    }

    #[test]
    fn the_limit_expires_and_stops_the_whole_group() {
        let started = Instant::now();
        let (code, records) = record("sleep 30 & wait", Some(Duration::from_millis(150)));
        assert_eq!((code, records), (0, vec![json!({"ready": true}), json!({"expired": true})]));
        assert!(started.elapsed() < Duration::from_secs(5));
    }

    #[test]
    fn ready_is_emitted_before_the_gate_opens() {
        let root = env::temp_dir().join(format!("mm-clipboard-gate-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(&root).unwrap();
        let mark = root.join("mark");
        // The watcher stands in for an event process: it reads the gate to its
        // end, then leaves a mark. Emitting is slow here, so a gate that opened
        // before ready was written would let the mark appear first.
        let script = format!("cat \"/proc/self/fd/${GATE}\" && : > '{}'; sleep .2", mark.display());
        let (stop, _quiet) = UnixStream::pair().unwrap();
        let stop = OwnedFd::from(stop);
        let mut records = Vec::new();
        let code = watch(shell(&script), None, &stop, |value| {
            thread::sleep(Duration::from_millis(300));
            records.push((value.clone(), mark.exists()));
            Ok(())
        }).unwrap();
        assert_eq!((code, records), (0, vec![(json!({"ready": true}), false)]));
        assert!(mark.exists(), "the gate never opened");
        let _ = std::fs::remove_dir_all(&root);
    }

    #[test]
    fn a_closed_shell_pipe_stops_the_watcher() {
        let (stop, _quiet) = UnixStream::pair().unwrap();
        let stop = OwnedFd::from(stop);
        let started = Instant::now();
        let result = watch(shell("sleep 30"), None, &stop, |_| Err(io::ErrorKind::BrokenPipe.into()));
        assert_eq!(result.unwrap_err().kind(), io::ErrorKind::BrokenPipe);
        assert!(started.elapsed() < Duration::from_secs(5));
    }
}
