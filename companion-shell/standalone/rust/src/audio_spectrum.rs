// SPDX-License-Identifier: MIT
//! Real-time monitor spectrum, independent of the window-system backend.
use std::f32::consts::PI;
use std::io::{self, Read, Write};
use std::os::unix::process::CommandExt;
use std::process::{Child, Command, Stdio};

const RATE: f32 = 24_000.0;
const FRAME: usize = 800;
const BANDS: usize = 6;
// Multiple logarithmically spaced probes per band cover the spectrum between
// the nominal centers, rather than responding only to six exact pitches.
const PROBES: usize = 5;
const EDGES: [f32; BANDS + 1] = [45.0, 110.0, 285.0, 710.0, 1700.0, 3900.0, 8500.0];

struct Spectrum {
    window: [f32; FRAME],
    coefficients: [[f32; PROBES]; BANDS],
    peak: f32,
    bars: [f32; BANDS],
}

impl Spectrum {
    fn new() -> Self {
        let mut window = [0.0; FRAME];
        for (i, value) in window.iter_mut().enumerate() {
            *value = 0.5 - 0.5 * (2.0 * PI * i as f32 / (FRAME - 1) as f32).cos();
        }
        let mut coefficients = [[0.0; PROBES]; BANDS];
        for band in 0..BANDS {
            for probe in 0..PROBES {
                let frequency = EDGES[band] * (EDGES[band + 1] / EDGES[band])
                    .powf((probe as f32 + 0.5) / PROBES as f32);
                coefficients[band][probe] = 2.0 * (2.0 * PI * frequency / RATE).cos();
            }
        }
        Self { window, coefficients, peak: 0.001, bars: [0.0; BANDS] }
    }

    fn process(&mut self, pcm: &[u8; FRAME * 2]) -> [f32; BANDS] {
        // Digital silence has exactly zero power at every probe. Keep peak
        // and bar decay identical to an ordinary frame, including the first
        // silent frame after loud playback.
        let levels = if pcm.iter().all(|&byte| byte == 0) {
            [0.0; BANDS]
        } else {
            self.levels(pcm)
        };
        let loudest = levels.iter().copied().fold(0.0_f32, f32::max);
        // A noise floor prevents silence and very low capture noise from being
        // amplified. The reference rises immediately and decays over seconds.
        self.peak = loudest.max(self.peak * 0.995).max(0.001);
        for (bar, level) in self.bars.iter_mut().zip(levels) {
            let target = ((level - 0.001).max(0.0) / self.peak).sqrt().clamp(0.0, 1.0);
            let smoothing = if target > *bar { 0.65 } else { 0.20 };
            *bar = (*bar + smoothing * (target - *bar)).clamp(0.0, 1.0);
        }
        self.bars
    }

    fn levels(&self, pcm: &[u8; FRAME * 2]) -> [f32; BANDS] {
        let mut samples = [0.0; FRAME];
        for (i, sample) in samples.iter_mut().enumerate() {
            *sample = i16::from_le_bytes([pcm[2 * i], pcm[2 * i + 1]]) as f32
                / 32768.0 * self.window[i];
        }
        let mut levels = [0.0_f32; BANDS];
        // Independent Goertzel recurrences for each probe share the same
        // input. Place the independent lanes inside the sample loop so an
        // optimized compiler can vectorize without reassociating any sum.
        for (band, level) in levels.iter_mut().enumerate() {
            let coefficients = &self.coefficients[band];
            let mut previous = [0.0_f32; PROBES];
            let mut previous2 = [0.0_f32; PROBES];
            for &sample in &samples {
                for probe in 0..PROBES {
                    let current = sample + coefficients[probe] * previous[probe] - previous2[probe];
                    previous2[probe] = previous[probe];
                    previous[probe] = current;
                }
            }
            for probe in 0..PROBES {
                let power = (previous[probe] * previous[probe] + previous2[probe] * previous2[probe]
                    - coefficients[probe] * previous[probe] * previous2[probe]).max(0.0);
                *level = level.max(power.sqrt() * (4.0 / FRAME as f32));
            }
        }
        levels
    }
}

// Compare the actual three-decimal wire representation rather than using
// another rounding rule. The shell already ignores identical frames and has
// no frame-count contract. Preserve the first and every changed record.
// Retain one liveness write per second of incoming PCM so a closed reader
// cannot keep the analyzer running indefinitely during stable silence.
const FRAME_KEEPALIVE: usize = 30;

struct Frames {
    last: Vec<u8>,
    next: Vec<u8>,
    skipped: usize,
}

impl Frames {
    fn new() -> Self { Self { last: Vec::with_capacity(64), next: Vec::with_capacity(64), skipped: 0 } }

    fn publish(&mut self, output: &mut impl Write, bars: [f32; BANDS]) -> io::Result<()> {
        self.next.clear();
        writeln!(self.next, "{{\"bars\":[{:.3},{:.3},{:.3},{:.3},{:.3},{:.3}]}}",
            bars[0], bars[1], bars[2], bars[3], bars[4], bars[5])?;
        if self.next == self.last && self.skipped < FRAME_KEEPALIVE - 1 {
            self.skipped += 1;
            return Ok(());
        }
        output.write_all(&self.next)?;
        output.flush()?;
        std::mem::swap(&mut self.last, &mut self.next);
        self.skipped = 0;
        Ok(())
    }
}

// Only these Linux syscalls run in the child between fork and exec. The
// expected parent check closes the race where it dies before prctl.
fn bind_parent(expected: libc::pid_t) -> io::Result<()> {
    // SAFETY: PR_SET_PDEATHSIG consumes a signal number, not a pointer.
    // getppid has no arguments and neither operation touches Rust state.
    if unsafe { libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGKILL as libc::c_ulong,
                            0 as libc::c_ulong, 0 as libc::c_ulong, 0 as libc::c_ulong) } != 0 {
        return Err(io::Error::last_os_error());
    }
    if unsafe { libc::getppid() } != expected {
        return Err(io::Error::from_raw_os_error(libc::ESRCH));
    }
    Ok(())
}

fn guard_parent() -> io::Result<()> {
    let parent = unsafe { libc::getppid() };
    if parent <= 1 { return Err(io::Error::from_raw_os_error(libc::ESRCH)); }
    bind_parent(parent)
}

fn guard_recorder(command: &mut Command) {
    let parent = std::process::id() as libc::pid_t;
    // SAFETY: the closure captures only a PID and calls prctl/getppid;
    // errors contain raw OS codes. No locks, allocation or I/O in pre_exec.
    unsafe { command.pre_exec(move || bind_parent(parent)); }
}

// Reap on normal return/error. The parent-death signal covers exits that
// cannot run Drop, including SIGTERM/SIGKILL and a crashed shell.
struct Recorder(Child);
impl Drop for Recorder {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

// The PulseAudio alias is not a PipeWire target. Request sink monitor
// ports explicitly; do not restore a recording target or move/reconnect
// the stream if its selected monitor disappears.
fn pipewire_monitor_command() -> Command {
    let mut command = Command::new("pw-record");
    command.args(["--raw", "--format=s16", "--rate=24000", "--channels=1",
        "--target=auto", "--properties",
        r#"{"stream.capture.sink":true,"node.dont-move":true,"node.dont-reconnect":true,"state.restore-target":false}"#, "-"]);
    command
}

fn recorder() -> io::Result<Option<Recorder>> {
    let mut pulse = Command::new("parec");
    pulse.args(["--format=s16le", "--rate=24000", "--channels=1", "--latency-msec=30", "--device=@DEFAULT_MONITOR@"]);
    let mut pipewire = pipewire_monitor_command();
    for command in [&mut pulse, &mut pipewire] {
        guard_recorder(command);
        match command.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn() {
            Ok(child) => return Ok(Some(Recorder(child))),
            Err(error) if error.kind() == io::ErrorKind::NotFound => continue,
            Err(error) => return Err(error),
        }
    }
    Ok(None)
}

pub fn run() -> io::Result<()> {
    guard_parent()?;
    let Some(mut child) = recorder()? else { return Ok(()); };
    let Some(mut input) = child.0.stdout.take() else { return Ok(()); };
    let stdout = io::stdout();
    let mut output = stdout.lock();
    let mut spectrum = Spectrum::new();
    let mut frames = Frames::new();
    let mut frame = [0_u8; FRAME * 2];
    loop {
        match input.read_exact(&mut frame) {
            Ok(()) => (),
            Err(error) if error.kind() == io::ErrorKind::UnexpectedEof => return Ok(()),
            Err(error) => return Err(error),
        }
        let bars = spectrum.process(&frame);
        match frames.publish(&mut output, bars) {
            Err(error) if error.kind() == io::ErrorKind::BrokenPipe => return Ok(()),
            result => result?,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn native_recorder_requests_output_monitor_and_raw_pcm() {
        let command = pipewire_monitor_command();
        assert_eq!(command.get_program(), "pw-record");
        let args: Vec<_> = command.get_args().map(|arg| arg.to_str().unwrap()).collect();
        assert!(!args.iter().any(|arg| arg.contains("@DEFAULT_MONITOR@")));
        assert_eq!(args.last(), Some(&"-"));
        for arg in ["--raw", "--format=s16", "--rate=24000", "--channels=1", "--target=auto"] {
            assert!(args.contains(&arg), "{arg}");
        }
        let index = args.iter().position(|&arg| arg == "--properties").unwrap();
        let properties: serde_json::Value = serde_json::from_str(args[index + 1]).unwrap();
        for key in ["stream.capture.sink", "node.dont-move", "node.dont-reconnect"] {
            assert_eq!(properties[key], true, "{key}");
        }
        assert_eq!(properties["state.restore-target"], false);
    }

    // Run in a separate process so the test runner's own parent-death
    // policy never changes. The synthetic recorder produces no PCM.
    #[test]
    fn recorder_lifetime_fixture() {
        if std::env::var_os("MARSHMALLOW_TEST_SPECTRUM_LIFETIME").is_none() { return; }
        guard_parent().unwrap();
        let mut command = Command::new("sleep");
        command.arg("10").stdin(Stdio::null());
        guard_recorder(&mut command);
        let mut recorder = Recorder(command.spawn().unwrap());
        println!("SPECTRUM_RECORDER_READY");
        io::stdout().flush().unwrap();
        recorder.0.wait().unwrap();
    }

    fn assert_lifetime(cascade: bool) {
        use std::{io::{BufRead, BufReader}, sync::mpsc, thread, time::{Duration, Instant}};
        let executable = std::env::current_exe().unwrap();
        let mut command = if cascade {
            let mut shell = Command::new("sh");
            shell.args(["-c", "\"$@\" & wait", "spectrum-test"]).arg(&executable);
            shell
        } else {
            Command::new(executable)
        };
        command.args(["--exact", "audio_spectrum::tests::recorder_lifetime_fixture", "--nocapture"])
            .env("MARSHMALLOW_TEST_SPECTRUM_LIFETIME", "1")
            .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null());
        let mut worker = Recorder(command.spawn().unwrap());
        let stdout = worker.0.stdout.take().unwrap();
        let (tx, rx) = mpsc::channel();
        let reader = thread::spawn(move || {
            for line in BufReader::new(stdout).lines() {
                if tx.send(line).is_err() { break; }
            }
        });
        let deadline = Instant::now() + Duration::from_secs(3);
        loop {
            let line = rx.recv_timeout(deadline.saturating_duration_since(Instant::now())).unwrap().unwrap();
            // libtest may prefix the marker with its running-test label.
            if line.ends_with("SPECTRUM_RECORDER_READY") { break; }
        }
        worker.0.kill().unwrap();
        worker.0.wait().unwrap();
        // The recorder inherits the pipe. EOF requires all writers to close,
        // not merely the analyzer (or shell wrapper) to have exited.
        let deadline = Instant::now() + Duration::from_secs(3);
        loop {
            match rx.recv_timeout(deadline.saturating_duration_since(Instant::now())) {
                Err(mpsc::RecvTimeoutError::Disconnected) => break,
                Ok(Ok(_)) => continue,
                other => panic!("recorder pipe survived parent exit: {other:?}"),
            }
        }
        reader.join().unwrap();
    }

    #[test]
    fn forced_analyzer_exit_closes_recorder_pipe() {
        assert_lifetime(false);
    }

    #[test]
    fn shell_exit_terminates_analyzer_and_recorder() {
        assert_lifetime(true);
    }

    fn tone(frequency: f32, amplitude: f32) -> [u8; FRAME * 2] {
        let mut frame = [0; FRAME * 2];
        for i in 0..FRAME {
            let sample = (amplitude * 32767.0 * (2.0 * PI * frequency * i as f32 / RATE).sin()) as i16;
            frame[2 * i..2 * i + 2].copy_from_slice(&sample.to_le_bytes());
        }
        frame
    }


    fn baseline_process(analyzer: &mut Spectrum, pcm: &[u8; FRAME * 2]) -> [f32; BANDS] {
        let mut samples = [0.0; FRAME];
        for (i, sample) in samples.iter_mut().enumerate() {
            *sample = i16::from_le_bytes([pcm[2 * i], pcm[2 * i + 1]]) as f32
                / 32768.0 * analyzer.window[i];
        }
        let mut levels = [0.0_f32; BANDS];
        for (band, level) in levels.iter_mut().enumerate() {
            for &coefficient in &analyzer.coefficients[band] {
                let (mut previous, mut previous2) = (0.0_f32, 0.0_f32);
                for &sample in &samples {
                    let current = sample + coefficient * previous - previous2;
                    previous2 = previous;
                    previous = current;
                }
                let power = (previous * previous + previous2 * previous2
                    - coefficient * previous * previous2).max(0.0);
                *level = level.max(power.sqrt() * (4.0 / FRAME as f32));
            }
        }
        let loudest = levels.iter().copied().fold(0.0_f32, f32::max);
        // A noise floor prevents silence and very low capture noise from being
        // amplified. The reference rises immediately and decays over seconds.
        analyzer.peak = loudest.max(analyzer.peak * 0.995).max(0.001);
        for (bar, level) in analyzer.bars.iter_mut().zip(levels) {
            let target = ((level - 0.001).max(0.0) / analyzer.peak).sqrt().clamp(0.0, 1.0);
            let smoothing = if target > *bar { 0.65 } else { 0.20 };
            *bar = (*bar + smoothing * (target - *bar)).clamp(0.0, 1.0);
        }
        analyzer.bars
    }

    fn varied_frames() -> Vec<[u8; FRAME * 2]> {
        let mut frames = vec![[0; FRAME * 2]; 4];
        for frequency in [45.0, 90.0, 180.0, 450.0, 710.0, 2600.0, 7000.0, 8500.0] {
            for amplitude in [0.0001, 0.01, 0.5, 0.95] {
                frames.push(tone(frequency, amplitude));
            }
        }
        let mut seed = 271828u32;
        for _ in 0..32 {
            let mut frame = [0; FRAME * 2];
            for sample in frame.chunks_exact_mut(2) {
                seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
                sample.copy_from_slice(&((seed >> 16) as i16).to_le_bytes());
            }
            frames.push(frame);
        }
        // Exact silence, tiny nonzero PCM, and full-scale extrema.
        frames.extend(vec![[0; FRAME * 2]; 80]);
        let mut tiny = [0; FRAME * 2]; tiny[FRAME] = 1; frames.push(tiny);
        frames.push([255; FRAME * 2]);
        frames
    }

    #[test]
    fn spectrum_exactly_preserves_baseline_and_silent_decay() {
        let mut before = Spectrum::new();
        let mut after = Spectrum::new();
        for (i, pcm) in varied_frames().iter().enumerate() {
            let a = baseline_process(&mut before, pcm);
            let b = after.process(pcm);
            assert_eq!(a.map(f32::to_bits), b.map(f32::to_bits), "frame {i}");
            assert_eq!(before.peak.to_bits(), after.peak.to_bits(), "frame {i}");
        }
    }

    #[test]
    fn wire_suppresses_only_identical_quantized_frames_with_liveness_bound() {
        #[derive(Default)]
        struct Output { bytes: Vec<u8>, writes: usize, flushes: usize }
        impl Write for Output {
            fn write(&mut self, b: &[u8]) -> io::Result<usize> {
                self.writes += 1; self.bytes.extend_from_slice(b); Ok(b.len())
            }
            fn flush(&mut self) -> io::Result<()> { self.flushes += 1; Ok(()) }
        }
        let mut output = Output::default();
        let mut frames = Frames::new();
        let mut expected = Vec::new();
        let mut last = Vec::new();
        let mut count = 0;
        let mut last_sent = 0;
        let mut analyzer = Spectrum::new();
        let mut inputs = varied_frames();
        inputs.extend(vec![[0; FRAME * 2]; 240]);
        for (index, pcm) in inputs.iter().enumerate() {
            let bars = analyzer.process(pcm);
            let baseline = format!("{{\"bars\":[{:.3},{:.3},{:.3},{:.3},{:.3},{:.3}]}}\n",
                bars[0],bars[1],bars[2],bars[3],bars[4],bars[5]).into_bytes();
            if baseline != last || index - last_sent >= FRAME_KEEPALIVE {
                expected.extend_from_slice(&baseline); last = baseline; count += 1;
                last_sent = index;
            }
            frames.publish(&mut output, bars).unwrap();
        }
        assert_eq!(output.bytes, expected);
        assert_eq!(output.writes, count);
        assert_eq!(output.flushes, count);
        assert!(count < inputs.len());
        let mut silence = Output::default();
        let mut publisher = Frames::new();
        for _ in 0..300 { publisher.publish(&mut silence, [0.0; BANDS]).unwrap(); }
        assert_eq!((silence.writes,silence.flushes), (10,10));
        assert_eq!(silence.bytes,b"{\"bars\":[0.000,0.000,0.000,0.000,0.000,0.000]}\n".repeat(10));

        struct Closed;
        impl Write for Closed {
            fn write(&mut self, _: &[u8]) -> io::Result<usize> { Err(io::ErrorKind::BrokenPipe.into()) }
            fn flush(&mut self) -> io::Result<()> { Ok(()) }
        }
        // Last write succeeded; the reader then vanished. The next liveness
        // record detects the broken pipe even if the input stays silent.
        let mut publisher = Frames::new();
        publisher.publish(&mut io::sink(), [0.0; BANDS]).unwrap();
        for _ in 0..FRAME_KEEPALIVE - 1 { publisher.publish(&mut Closed, [0.0; BANDS]).unwrap(); }
        assert_eq!(publisher.publish(&mut Closed, [0.0; BANDS]).unwrap_err().kind(),io::ErrorKind::BrokenPipe);
    }

    #[test]
    #[ignore = "optimized comparative timing; explicitly run by standalone CI"]
    fn compare_spectrum_cost() {
        use std::{hint::black_box, time::Instant};
        let silent = vec![[0; FRAME * 2]; 120];
        let mixed = varied_frames();
        let active: Vec<_> = mixed.iter().filter(|frame| frame.iter().any(|&b| b != 0)).copied().collect();
        for (label, inputs) in [("silence", &silent), ("mixed", &mixed), ("active", &active)] {
            let mut times = [Vec::new(),Vec::new()];
            for round in 0..8 {
                for index in if round%2==0 {[0,1]} else {[1,0]} {
                    let mut analyzer=Spectrum::new();
                    let start=Instant::now();
                    for _ in 0..20 {
                        for pcm in inputs {
                            black_box(if index==0 {baseline_process(&mut analyzer,black_box(pcm))}
                                else {analyzer.process(black_box(pcm))});
                        }
                    }
                    if round>0 { times[index].push(start.elapsed().as_secs_f64()*1000.0); }
                }
            }
            let mut sorted=times.clone();
            for sample in &mut sorted { sample.sort_by(f64::total_cmp); }
            println!("{label}: frames={}, baseline_ms={:?}, candidate_ms={:?}, median_ms={:.3}->{:.3}",
                inputs.len()*20,times[0],times[1],sorted[0][3],sorted[1][3]);
        }
    }
    #[test]
    fn separates_low_and_high_tones() {
        for (frequency, expected) in [(180.0, 1), (2600.0, 4)] {
            let mut analyzer = Spectrum::new();
            let frame = tone(frequency, 0.5);
            let mut bars = [0.0; BANDS];
            for _ in 0..12 { bars = analyzer.process(&frame); }
            let strongest = bars.iter().enumerate().max_by(|a, b| a.1.total_cmp(b.1)).unwrap().0;
            assert_eq!(strongest, expected, "frequency {frequency}: {bars:?}");
            assert!(bars[expected] > 0.8, "{bars:?}");
            assert!(bars.iter().all(|&v| (0.0..=1.0).contains(&v)));
        }
    }

    #[test]
    fn silence_decays_and_stays_bounded() {
        let mut analyzer = Spectrum::new();
        let silence = [0; FRAME * 2];
        assert_eq!(analyzer.process(&silence), [0.0; BANDS]);
        for _ in 0..10 { analyzer.process(&tone(180.0, 0.5)); }
        for _ in 0..80 {
            let bars = analyzer.process(&silence);
            assert!(bars.iter().all(|&v| (0.0..=1.0).contains(&v)));
        }
        assert!(analyzer.bars.iter().all(|&v| v < 0.001));
    }

    #[test]
    fn quiet_and_loud_tones_remain_visible() {
        for amplitude in [0.01, 0.95] {
            let mut analyzer = Spectrum::new();
            for _ in 0..30 { analyzer.process(&tone(450.0, amplitude)); }
            assert!(analyzer.bars[2] > 0.7, "amplitude {amplitude}: {:?}", analyzer.bars);
            assert!(analyzer.bars.iter().all(|&v| (0.0..=1.0).contains(&v)));
        }
    }
}
