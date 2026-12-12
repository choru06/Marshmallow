// SPDX-License-Identifier: GPL-3.0-or-later
//! Experimental, explicitly requested single-output recording. No Wayland
//! capture global is exposed. The compositor owns consent and publication.
use std::{
    ffi::OsString,
    fs::{self, File},
    io::{self, Write},
    os::{fd::AsRawFd, unix::fs::{FileExt, MetadataExt}},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{
        atomic::{AtomicBool, AtomicU32, Ordering},
        mpsc::{self, SyncSender, Receiver},
        Arc, Mutex,
    },
    thread::{self, JoinHandle},
    time::{Duration, Instant},
};

use rustix::fs::{linkat, open, openat, statat, unlinkat, AtFlags, Mode, OFlags, CWD};
use crate::{recording_lease::RecordingLease, render::{capture_id, CapturedFrame}};

pub const FPS: u32 = 15;
pub const MAX_SECONDS: u32 = 60;
const MAX_PIXELS: u64 = 1920 * 1080;
const MAX_BYTES: u64 = 256 * 1024 * 1024;
const FINALIZE_TIMEOUT: Duration = Duration::from_secs(20);
const ENCODER_STALL: Duration = Duration::from_secs(5);

fn error(message: &str) -> io::Error {
    io::Error::other(message)
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Geometry {
    pub width: i32,
    pub height: i32,
    pub scale: f64,
}

impl Geometry {
    fn valid(self) -> bool {
        self.width >= 2 && self.height >= 2
            && self.width % 2 == 0 && self.height % 2 == 0
            && self.width <= 3840 && self.height <= 3840
            && self.width as u64 * self.height as u64 <= MAX_PIXELS
            && self.scale.is_finite() && self.scale > 0.0
    }

    fn matches(self, frame: &CapturedFrame) -> bool {
        frame.size.w == self.width && frame.size.h == self.height
            && frame.rgba.len() == self.width as usize * self.height as usize * 4
    }
}

// Each timestamp slot is attempted once. A late timer skips obsolete slots
// rather than requesting a burst of readbacks from the compositor.
struct Schedule {
    started: Instant,
    slots: u32,
    next: u32,
}

impl Schedule {
    fn new(now: Instant, seconds: u32) -> Self {
        Self { started: now, slots: seconds * FPS, next: 0 }
    }

    fn elapsed_slots(&self, now: Instant) -> u32 {
        ((now.saturating_duration_since(self.started).as_nanos() * FPS as u128)
            / 1_000_000_000).min(self.slots as u128) as u32
    }

    fn due(&mut self, now: Instant) -> Option<u32> {
        let slot = self.elapsed_slots(now);
        if slot >= self.slots || slot < self.next {
            return None;
        }
        self.next = slot + 1;
        Some(slot)
    }
}

struct Stage {
    file: File,
    directory: File,
    parent: PathBuf,
    temporary: OsString,
    destination: PathBuf,
    name: OsString,
}

impl Stage {
    fn new(path: &Path) -> io::Result<Self> {
        let name = path.file_name().ok_or_else(|| error("invalid recording path"))?.to_owned();
        if path.extension().and_then(|s| s.to_str()) != Some("webm") {
            return Err(error("recording path must end in .webm"));
        }
        let parent = path.parent().filter(|p| !p.as_os_str().is_empty()).unwrap_or(Path::new("."));
        let parent = parent.canonicalize()?;
        let directory = File::from(open(&parent, OFlags::RDONLY | OFlags::DIRECTORY
            | OFlags::NOFOLLOW | OFlags::CLOEXEC, Mode::empty())?);
        let destination = parent.join(&name);
        match statat(&directory, &name, AtFlags::SYMLINK_NOFOLLOW) {
            Err(err) if err == rustix::io::Errno::NOENT => {}
            Err(err) => return Err(err.into()),
            Ok(_) => return Err(error("recording destination already exists")),
        }
        let temporary = OsString::from(format!(".marshmallow-record-{}.tmp", capture_id()));
        let file = File::from(openat(&directory, &temporary, OFlags::RDWR | OFlags::CREATE
            | OFlags::EXCL | OFlags::NOFOLLOW | OFlags::CLOEXEC, Mode::RUSR | Mode::WUSR)?);
        let stage = Self { file, directory, parent, temporary, destination, name };
        if !stage.parent_current() {
            return Err(error("recording folder changed"));
        }
        Ok(stage)
    }

    fn parent_current(&self) -> bool {
        let (Ok(opened), Ok(current)) = (self.directory.metadata(), fs::symlink_metadata(&self.parent)) else {
            return false;
        };
        current.is_dir() && opened.dev() == current.dev() && opened.ino() == current.ino()
    }

    fn same_inode(&self) -> bool {
        let (Ok(opened), Ok(current)) = (self.file.metadata(),
            statat(&self.directory, &self.temporary, AtFlags::SYMLINK_NOFOLLOW)) else {
            return false;
        };
        opened.is_file() && opened.dev() == current.st_dev as u64 && opened.ino() == current.st_ino as u64
    }

    fn verify(&self) -> io::Result<()> {
        let size = self.file.metadata()?.len();
        let mut magic = [0; 4];
        self.file.read_exact_at(&mut magic, 0)?;
        if size <= 4 || size > MAX_BYTES || magic != [0x1a, 0x45, 0xdf, 0xa3]
            || !self.same_inode() || !self.parent_current() {
            return Err(error("invalid recording output"));
        }
        self.file.sync_all()
    }

    // Link the verified open file, not a pathname that can be replaced
    // between same_inode() and the publication syscall. Linux supports
    // this procfs form without CAP_DAC_READ_SEARCH (unlike AT_EMPTY_PATH).
    // Both ends are descriptor-bound and linkat never overwrites.
    fn link_verified(&self) -> io::Result<()> {
        let source = format!("/proc/self/fd/{}", self.file.as_raw_fd());
        linkat(CWD, source.as_str(), &self.directory, &self.name, AtFlags::SYMLINK_FOLLOW)?;
        Ok(())
    }

    // Only called on the compositor thread after a successful worker exit,
    // with the original session still valid. Never overwrite a destination.
    fn publish(self) -> io::Result<PathBuf> {
        if !self.same_inode() || !self.parent_current() {
            return Err(error("recording stage or folder changed"));
        }
        self.link_verified()?;
        // A concurrent parent rename cannot redirect the publication, but
        // it can invalidate the path we would otherwise report as saved.
        if !self.parent_current() {
            return Err(error("recording folder changed during publication"));
        }
        Ok(self.destination.clone())
    }
}

impl Drop for Stage {
    fn drop(&mut self) {
        if self.same_inode() {
            let _ = unlinkat(&self.directory, &self.temporary, AtFlags::empty());
        }
    }
}

type SharedChild = Arc<Mutex<Child>>;
// None means the retained frame is unchanged; no pixel buffer is queued.
type Sample = (u32, Option<CapturedFrame>);

fn kill(child: &SharedChild) {
    if let Ok(mut child) = child.lock() {
        let _ = child.kill();
    }
}

fn reap(child: &SharedChild, cancelled: &AtomicBool) -> io::Result<()> {
    let deadline = Instant::now() + FINALIZE_TIMEOUT;
    loop {
        if cancelled.load(Ordering::Acquire) || Instant::now() >= deadline {
            kill(child);
        }
        let status = child.lock().map_err(|_| error("encoder lock poisoned"))?.try_wait()?;
        if let Some(status) = status {
            return if status.success() && !cancelled.load(Ordering::Acquire) {
                Ok(())
            } else {
                Err(error("encoder failed or recording cancelled"))
            };
        }
        thread::sleep(Duration::from_millis(20));
    }
}

fn encoder_args(geometry: Geometry) -> Vec<String> {
    [
        "-hide_banner", "-loglevel", "error", "-nostdin", "-f", "rawvideo",
        "-pixel_format", "rgba", "-video_size",
        &format!("{}x{}", geometry.width, geometry.height),
        "-framerate", &FPS.to_string(), "-i", "pipe:0", "-an", "-pix_fmt", "yuv420p",
        "-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "6", "-b:v", "4M",
        "-f", "webm", "-y", "/proc/self/fd/1",
    ].into_iter().map(str::to_owned).collect()
}

// Repeat the last frame for elapsed slots the encoder could not accept.
// The first accepted frame covers any initial gap; never shorten the timeline
// or render many old frames on the compositor thread.
fn write_samples(
    output: &mut impl Write,
    samples: Receiver<Sample>,
    total: &AtomicU32,
    ready: &AtomicBool,
    cancelled: &AtomicBool,
    finished: &AtomicBool,
) -> io::Result<()> {
    let mut previous: Option<CapturedFrame> = None;
    let mut written = 0;
    let mut write = |frame: &CapturedFrame| {
        let mut remaining = frame.rgba.as_slice();
        // Recheck cancellation before retrying a short or interrupted pipe write.
        while !remaining.is_empty() {
            if cancelled.load(Ordering::Acquire) {
                return Err(error("recording cancelled"));
            }
            match output.write(remaining) {
                Ok(0) => return Err(io::ErrorKind::WriteZero.into()),
                Ok(n) => remaining = &remaining[n..],
                Err(err) if err.kind() == io::ErrorKind::Interrupted => continue,
                Err(err) => return Err(err),
            }
        }
        Ok(())
    };
    for (slot, frame) in samples {
        if slot >= total.load(Ordering::Acquire) || slot < written {
            return Err(error("invalid frame order"));
        }
        let current = frame.or_else(|| previous.take())
            .ok_or_else(|| error("unchanged sample before first frame"))?;
        while written < slot {
            write(previous.as_ref().unwrap_or(&current))?;
            written += 1;
        }
        // Release the old pixels before the new frame can block on the pipe.
        write(previous.insert(current))?;
        written += 1;
        ready.store(true, Ordering::Release);
    }
    if !finished.load(Ordering::Acquire) || cancelled.load(Ordering::Acquire) {
        return Err(error("recording interrupted"));
    }
    let last = previous.ok_or_else(|| error("no captured frames"))?;
    while written < total.load(Ordering::Acquire) {
        write(&last)?;
        written += 1;
    }
    Ok(())
}

fn encoder_stalled(since: Option<Instant>, now: Instant) -> bool {
    since.is_some_and(|since| now.saturating_duration_since(since) >= ENCODER_STALL)
}

pub struct Recording {
    _lease: Arc<RecordingLease>,
    geometry: Geometry,
    schedule: Schedule,
    sender: Option<SyncSender<Sample>>,
    child: SharedChild,
    worker: Option<JoinHandle<io::Result<Stage>>>,
    ready: Arc<AtomicBool>,
    cancelled: Arc<AtomicBool>,
    finished: Arc<AtomicBool>,
    total: Arc<AtomicU32>,
    finalizing: Option<Instant>,
    in_flight_since: Option<Instant>,
    pub captured: u32,
    pub unchanged: u32,
}

impl Recording {
    pub fn start(path: &Path, geometry: Geometry, seconds: u32, lease: RecordingLease) -> io::Result<Self> {
        if !geometry.valid() || !(1..=MAX_SECONDS).contains(&seconds) {
            return Err(error("recording requires even dimensions, at most 1920x1080 pixels and 1–60 seconds"));
        }
        let lease = Arc::new(lease);
        let worker_lease = lease.clone();
        let stage = Stage::new(path)?;
        let mut process = Command::new("ffmpeg").args(encoder_args(geometry))
            .stdin(Stdio::piped()).stdout(Stdio::from(stage.file.try_clone()?))
            .stderr(Stdio::inherit()).spawn()?;
        let Some(mut input) = process.stdin.take() else {
            let _ = process.kill();
            let _ = process.wait();
            return Err(error("encoder stdin unavailable"));
        };
        let child = Arc::new(Mutex::new(process));
        let (sender, samples) = mpsc::sync_channel(1);
        let ready = Arc::new(AtomicBool::new(true));
        let cancelled = Arc::new(AtomicBool::new(false));
        let finished = Arc::new(AtomicBool::new(false));
        let total = Arc::new(AtomicU32::new(seconds * FPS));
        let worker_total = total.clone();
        let (worker_child, worker_ready, worker_cancelled, worker_finished) =
            (child.clone(), ready.clone(), cancelled.clone(), finished.clone());
        let worker = thread::Builder::new().name("recording-encoder".into()).spawn(move || {
            // Keep the lock even if bounded shutdown detaches this worker.
            let _lease = worker_lease;
            let result = write_samples(&mut input, samples, &worker_total,
                &worker_ready, &worker_cancelled, &worker_finished);
            drop(input);
            if result.is_err() {
                worker_cancelled.store(true, Ordering::Release);
                kill(&worker_child);
            }
            let exit = reap(&worker_child, &worker_cancelled);
            result?;
            exit?;
            stage.verify()?;
            Ok(stage)
        });
        let worker = match worker {
            Ok(worker) => worker,
            Err(err) => {
                kill(&child);
                if let Ok(mut process) = child.lock() {
                    let _ = process.wait();
                }
                return Err(err);
            }
        };
        Ok(Self {
            _lease: lease, geometry, schedule: Schedule::new(Instant::now(), seconds), sender: Some(sender),
            child, worker: Some(worker), ready, cancelled, finished, total, finalizing: None, in_flight_since: None, captured: 0, unchanged: 0,
        })
    }

    pub fn abort(&mut self) {
        let first = !self.cancelled.swap(true, Ordering::AcqRel);
        drop(self.sender.take());
        if first {
            kill(&self.child);
        }
    }

    /// Normal compositor shutdown must not publish or wait indefinitely
    /// for a stuck filesystem. Killing the encoder releases its pipe writer.
    pub fn discard(&mut self) {
        self.abort();
        if let Some(worker) = self.worker.take() {
            let deadline = Instant::now() + Duration::from_secs(2);
            while !worker.is_finished() && Instant::now() < deadline {
                thread::sleep(Duration::from_millis(20));
            }
            if worker.is_finished() {
                let _ = worker.join();
            }
        }
    }

    pub fn active(&self) -> bool {
        !self.cancelled.load(Ordering::Acquire)
    }

    pub fn stopping(&self) -> bool {
        self.finalizing.is_some()
    }

    fn finish_at(&mut self, now: Instant, total: u32) {
        self.total.store(total, Ordering::Release);
        self.finished.store(true, Ordering::Release);
        drop(self.sender.take());
        self.finalizing = Some(now + FINALIZE_TIMEOUT);
    }

    pub fn stop(&mut self, now: Instant) {
        if !self.active() || self.stopping() {
            return;
        }
        if self.captured == 0 {
            self.abort();
            return;
        }
        // Never truncate a slot already submitted to the worker.
        let total = self.schedule.elapsed_slots(now).saturating_add(1)
            .max(self.schedule.next).min(self.schedule.slots);
        self.finish_at(now, total);
    }

    pub fn next_slot(&mut self, now: Instant, geometry: Option<Geometry>) -> Option<u32> {
        if !self.active() {
            return None;
        }
        if geometry != Some(self.geometry) {
            self.abort();
            return None;
        }
        if let Some(deadline) = self.finalizing {
            if now >= deadline {
                self.abort();
            }
            return None;
        }
        let ready = self.ready.load(Ordering::Acquire);
        if ready {
            self.in_flight_since = None;
        } else if encoder_stalled(self.in_flight_since, now) {
            self.abort();
            return None;
        }
        if self.schedule.elapsed_slots(now) >= self.schedule.slots {
            self.finish_at(now, self.schedule.slots);
            return None;
        }
        let slot = self.schedule.due(now)?;
        // No readback is attempted while the encoder owns a frame.
        self.ready.compare_exchange(true, false, Ordering::AcqRel, Ordering::Acquire).ok()?;
        self.in_flight_since = Some(now);
        Some(slot)
    }

    pub fn submit(&mut self, slot: u32, frame: CapturedFrame) {
        if !self.active() || !self.geometry.matches(&frame) {
            self.abort();
            return;
        }
        if self.sender.as_ref().is_some_and(|sender| sender.try_send((slot, Some(frame))).is_ok()) {
            self.captured += 1;
        } else {
            self.abort();
        }
    }

    pub fn submit_unchanged(&mut self, slot: u32) {
        if !self.active() || self.captured == 0 {
            self.abort();
            return;
        }
        if self.sender.as_ref().is_some_and(|sender| sender.try_send((slot, None)).is_ok()) {
            self.unchanged += 1;
        } else {
            self.abort();
        }
    }

    pub fn completion_ready(&self) -> bool {
        self.worker.as_ref().is_some_and(|worker| worker.is_finished())
    }

    pub fn complete(&mut self) -> Option<io::Result<PathBuf>> {
        if !self.completion_ready() {
            return None;
        }
        let worker = self.worker.take()?;
        let result = match worker.join() {
            Ok(result) => result,
            Err(_) => {
                self.abort();
                Err(error("encoder worker panicked"))
            }
        };
        Some(result.and_then(|stage| {
                if self.active() && self.finished.load(Ordering::Acquire) {
                    stage.publish()
                } else {
                    Err(error("recording cancelled"))
                }
            }))
    }
}

impl Drop for Recording {
    fn drop(&mut self) {
        if self.worker.is_some() {
            self.abort();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn schedule_skips_missed_slots_and_stops_at_deadline() {
        let start = Instant::now();
        let mut schedule = Schedule::new(start, 1);
        assert_eq!(schedule.due(start), Some(0));
        assert_eq!(schedule.due(start + Duration::from_millis(20)), None);
        assert_eq!(schedule.due(start + Duration::from_millis(300)), Some(4));
        assert_eq!(schedule.due(start + Duration::from_millis(301)), None);
        assert_eq!(schedule.due(start + Duration::from_millis(999)), Some(14));
        assert_eq!(schedule.due(start + Duration::from_secs(1)), None);
    }

    #[test]
    fn geometry_limits_before_readback() {
        assert!(Geometry { width: 1920, height: 1080, scale: 1.0 }.valid());
        assert!(Geometry { width: 1080, height: 1920, scale: 1.25 }.valid());
        assert!(!Geometry { width: 1921, height: 1080, scale: 1.0 }.valid());
        assert!(!Geometry { width: 3840, height: 2160, scale: 1.0 }.valid());
        assert!(!Geometry { width: 0, height: 1080, scale: 1.0 }.valid());
    }

    #[test]
    fn encoder_repeats_missing_frames_without_shortening_timeline() {
        let (tx, rx) = mpsc::channel();
        let frame = |value| CapturedFrame { size: (2, 2).into(), rgba: vec![value; 16] };
        tx.send((1, Some(frame(1)))).unwrap();
        tx.send((4, Some(frame(2)))).unwrap();
        drop(tx);
        let mut output = Vec::new();
        write_samples(&mut output, rx, &AtomicU32::new(6), &AtomicBool::new(false),
            &AtomicBool::new(false), &AtomicBool::new(true)).unwrap();
        assert_eq!(output, [vec![1; 64], vec![2; 32]].concat());
    }

    #[test]
    fn stage_refuses_collision_and_removes_only_its_own_file() {
        let folder = std::env::temp_dir().join(format!("mm-record-stage-{}", capture_id()));
        fs::create_dir(&folder).unwrap();
        let destination = folder.join("test.webm");
        let stage = Stage::new(&destination).unwrap();
        assert!(stage.verify().is_err(), "empty output must fail verification");
        stage.file.write_all_at(b"\x1a\x45\xdf\xa3test", 0).unwrap();
        stage.verify().unwrap();
        fs::write(&destination, b"existing").unwrap();
        assert!(stage.publish().is_err());
        assert_eq!(fs::read(&destination).unwrap(), b"existing");
        assert_eq!(fs::read_dir(&folder).unwrap().count(), 1);
        assert!(Stage::new(&destination).is_err());
        fs::remove_dir_all(folder).unwrap();
    }

    #[test]
    fn unchanged_samples_repeat_without_waiting_for_finalization() {
        let (tx, rx) = mpsc::channel();
        let frame = |value| CapturedFrame { size: (2, 2).into(), rgba: vec![value; 16] };
        tx.send((0, Some(frame(1)))).unwrap();
        tx.send((1, None)).unwrap();
        tx.send((3, Some(frame(2)))).unwrap();
        tx.send((4, None)).unwrap();
        drop(tx);
        let mut output = Vec::new();
        write_samples(&mut output, rx, &AtomicU32::new(5), &AtomicBool::new(false),
            &AtomicBool::new(false), &AtomicBool::new(true)).unwrap();
        assert_eq!(output, [vec![1; 48], vec![2; 32]].concat());
        let (tx, rx) = mpsc::channel();
        tx.send((0, None)).unwrap();
        drop(tx);
        let mut output = Vec::new();
        assert!(write_samples(&mut output, rx, &AtomicU32::new(1), &AtomicBool::new(false),
            &AtomicBool::new(false), &AtomicBool::new(true)).is_err());
        assert!(output.is_empty());
    }

    #[test]
    fn encoder_stall_timeout_is_monotonic_and_bounded() {
        let now = Instant::now();
        assert!(!encoder_stalled(None, now + Duration::from_secs(60)));
        assert!(!encoder_stalled(Some(now), now + Duration::from_millis(4999)));
        assert!(encoder_stalled(Some(now), now + Duration::from_secs(5)));
    }

    #[test]
    fn shortened_recording_does_not_pad_to_original_duration() {
        let (tx, rx) = mpsc::channel();
        tx.send((0, Some(CapturedFrame { size: (2, 2).into(), rgba: vec![7; 16] }))).unwrap();
        drop(tx);
        let total = AtomicU32::new(900);
        total.store(3, Ordering::Release);
        let mut output = Vec::new();
        write_samples(&mut output, rx, &total, &AtomicBool::new(false),
            &AtomicBool::new(false), &AtomicBool::new(true)).unwrap();
        assert_eq!(output, vec![7; 48]);
    }

    #[test]
    fn cancelled_session_never_pads_or_publishes() {
        let (tx, rx) = mpsc::channel();
        tx.send((0, Some(CapturedFrame { size: (2, 2).into(), rgba: vec![1; 16] }))).unwrap();
        drop(tx);
        let mut output = Vec::new();
        assert!(write_samples(&mut output, rx, &AtomicU32::new(15), &AtomicBool::new(false),
            &AtomicBool::new(true), &AtomicBool::new(false)).is_err());
        assert!(output.is_empty());
    }

    #[derive(Default)]
    struct ShortWriter<'a> {
        bytes: Vec<u8>,
        cancel_after_write: Option<&'a AtomicBool>,
        interrupted: bool,
    }

    impl Write for ShortWriter<'_> {
        fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
            if !self.interrupted {
                self.interrupted = true;
                return Err(io::ErrorKind::Interrupted.into());
            }
            let count = buf.len().min(4);
            self.bytes.extend_from_slice(&buf[..count]);
            if let Some(cancelled) = self.cancel_after_write {
                cancelled.store(true, Ordering::Release);
            }
            Ok(count)
        }

        fn flush(&mut self) -> io::Result<()> {
            Ok(())
        }
    }

    #[test]
    fn cancellation_after_partial_write_stops_frame_without_signalling_ready() {
        let (tx, rx) = mpsc::channel();
        tx.send((0, Some(CapturedFrame { size: (2, 2).into(), rgba: vec![7; 16] }))).unwrap();
        drop(tx);
        let cancelled = AtomicBool::new(false);
        let ready = AtomicBool::new(false);
        let mut output = ShortWriter { cancel_after_write: Some(&cancelled), ..Default::default() };
        assert!(write_samples(&mut output, rx, &AtomicU32::new(1), &ready,
            &cancelled, &AtomicBool::new(true)).is_err());
        assert_eq!(output.bytes, [7; 4]);
        assert!(!ready.load(Ordering::Acquire));
    }

    #[test]
    fn interrupted_and_short_writes_preserve_frame_alignment() {
        let (tx, rx) = mpsc::channel();
        tx.send((0, Some(CapturedFrame { size: (2, 2).into(), rgba: (0..16).collect() }))).unwrap();
        tx.send((1, None)).unwrap();
        drop(tx);
        let mut output = ShortWriter::default();
        write_samples(&mut output, rx, &AtomicU32::new(2), &AtomicBool::new(false),
            &AtomicBool::new(false), &AtomicBool::new(true)).unwrap();
        assert_eq!(output.bytes, (0..16).cycle().take(32).collect::<Vec<u8>>());
    }

    #[test]
    fn stage_publication_links_the_open_inode_not_a_replaced_source_name() {
        let folder = std::env::temp_dir().join(format!("mm-record-fd-{}", capture_id()));
        fs::create_dir(&folder).unwrap();
        let destination = folder.join("test.webm");
        let stage = Stage::new(&destination).unwrap();
        stage.file.write_all_at(b"\x1a\x45\xdf\xa3verified",0).unwrap();
        stage.verify().unwrap();
        let temporary = folder.join(&stage.temporary);
        fs::rename(&temporary, folder.join("retired")).unwrap();
        fs::write(&temporary,b"replacement").unwrap();
        assert!(!stage.same_inode());
        // Simulate the replacement after the normal preflight check.
        stage.link_verified().unwrap();
        assert_eq!(fs::read(&destination).unwrap(), b"\x1a\x45\xdf\xa3verified");
        assert_eq!(fs::metadata(&destination).unwrap().ino(),stage.file.metadata().unwrap().ino());
        assert!(stage.link_verified().is_err(),"never overwrite");
        drop(stage);
        assert_eq!(fs::read(&temporary).unwrap(),b"replacement");
        fs::remove_dir_all(folder).unwrap();
    }

    #[test]
    fn stage_parent_replacement_neither_redirects_nor_deletes_new_files() {
        let root = std::env::temp_dir().join(format!("mm-record-dir-{}", capture_id()));
        let folder = root.join("recordings");
        fs::create_dir_all(&folder).unwrap();
        let stage = Stage::new(&folder.join("test.webm")).unwrap();
        stage.file.write_all_at(b"\x1a\x45\xdf\xa3verified",0).unwrap();
        stage.verify().unwrap();
        let temporary = stage.temporary.clone();
        let retired = root.join("retired");
        fs::rename(&folder,&retired).unwrap();
        fs::create_dir(&folder).unwrap();
        fs::write(folder.join(&temporary),b"replacement").unwrap();
        assert!(!stage.parent_current());
        assert!(stage.publish().is_err());
        assert!(!folder.join("test.webm").exists());
        assert!(!retired.join("test.webm").exists());
        assert!(!retired.join(&temporary).exists());
        assert_eq!(fs::read(folder.join(&temporary)).unwrap(),b"replacement");
        fs::remove_dir_all(root).unwrap();
    }
}
