// SPDX-License-Identifier: MIT
//! Real-time monitor spectrum, independent of the window-system backend.
use std::f32::consts::PI;
use std::io::{self, Read, Write};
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
        let mut samples = [0.0; FRAME];
        for (i, sample) in samples.iter_mut().enumerate() {
            *sample = i16::from_le_bytes([pcm[2 * i], pcm[2 * i + 1]]) as f32
                / 32768.0 * self.window[i];
        }
        let mut levels = [0.0_f32; BANDS];
        for (band, level) in levels.iter_mut().enumerate() {
            for &coefficient in &self.coefficients[band] {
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
        self.peak = loudest.max(self.peak * 0.995).max(0.001);
        for (bar, level) in self.bars.iter_mut().zip(levels) {
            let target = ((level - 0.001).max(0.0) / self.peak).sqrt().clamp(0.0, 1.0);
            let smoothing = if target > *bar { 0.65 } else { 0.20 };
            *bar = (*bar + smoothing * (target - *bar)).clamp(0.0, 1.0);
        }
        self.bars
    }
}

// Always reap the recorder, including on output errors and partial frames.
struct Recorder(Child);
impl Drop for Recorder {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

fn recorder() -> io::Result<Option<Recorder>> {
    let mut pulse = Command::new("parec");
    pulse.args(["--format=s16le", "--rate=24000", "--channels=1", "--latency-msec=30", "--device=@DEFAULT_MONITOR@"]);
    let mut pipewire = Command::new("pw-record");
    pipewire.args(["--format=s16", "--rate=24000", "--channels=1", "--target=@DEFAULT_MONITOR@", "-"]);
    for command in [&mut pulse, &mut pipewire] {
        match command.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn() {
            Ok(child) => return Ok(Some(Recorder(child))),
            Err(error) if error.kind() == io::ErrorKind::NotFound => continue,
            Err(error) => return Err(error),
        }
    }
    Ok(None)
}

pub fn run() -> io::Result<()> {
    let Some(mut child) = recorder()? else { return Ok(()); };
    let Some(mut input) = child.0.stdout.take() else { return Ok(()); };
    let stdout = io::stdout();
    let mut output = stdout.lock();
    let mut spectrum = Spectrum::new();
    let mut frame = [0_u8; FRAME * 2];
    loop {
        match input.read_exact(&mut frame) {
            Ok(()) => (),
            Err(error) if error.kind() == io::ErrorKind::UnexpectedEof => return Ok(()),
            Err(error) => return Err(error),
        }
        let bars = spectrum.process(&frame);
        // Formatting writes directly to the locked stdout without a heap buffer.
        match writeln!(output, "{{\"bars\":[{:.3},{:.3},{:.3},{:.3},{:.3},{:.3}]}}",
            bars[0], bars[1], bars[2], bars[3], bars[4], bars[5]).and_then(|()| output.flush()) {
            Err(error) if error.kind() == io::ErrorKind::BrokenPipe => return Ok(()),
            result => result?,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tone(frequency: f32, amplitude: f32) -> [u8; FRAME * 2] {
        let mut frame = [0; FRAME * 2];
        for i in 0..FRAME {
            let sample = (amplitude * 32767.0 * (2.0 * PI * frequency * i as f32 / RATE).sin()) as i16;
            frame[2 * i..2 * i + 2].copy_from_slice(&sample.to_le_bytes());
        }
        frame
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
