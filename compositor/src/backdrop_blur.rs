// SPDX-License-Identifier: GPL-3.0-or-later
//! CPU backdrop filtering of a tightly packed, straight-alpha RGBA padded crop.

/// Blur radius is measured in source pixels; colour controls use neutral 1.0.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct BlurParams {
    /// Box radius in source pixels (rounded up after optional 2x downsampling).
    pub radius: u8,
    /// Number of horizontal/vertical box pairs; zero disables spatial filtering.
    pub passes: u8,
    /// Monochrome noise amplitude in normalized RGB, clamped to 0..=1.
    pub noise: f32,
    /// Rec.709 saturation multiplier; zero is grayscale, one is neutral.
    pub saturation: f32,
    /// RGB brightness multiplier; zero is black, one is neutral.
    pub brightness: f32,
}

impl Default for BlurParams {
    fn default() -> Self {
        Self {
            radius: 12,
            passes: 3,
            noise: 0.02,
            saturation: 1.12,
            brightness: 1.04,
        }
    }
}

/// Rectangle in crop-local source pixels.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ClipRect {
    /// Left edge relative to the padded crop.
    pub x: usize,
    /// Top edge relative to the padded crop.
    pub y: usize,
    /// Unclipped rectangle width.
    pub width: usize,
    /// Unclipped rectangle height.
    pub height: usize,
}

type Pixel = [f64; 4];

/// Filters the entire padded crop, returning equally sized straight-alpha RGBA.
///
/// Radii 1..=3 use full-resolution separable edge-clamped sliding boxes. Radii
/// at least 4 use 2x area downsampling, the same boxes, and bilinear reconstruction.
/// A zero radius or pass count disables spatial filtering. Colour adjustment
/// follows reconstruction: Rec.709 saturation, brightness, then deterministic
/// crop-local monochrome noise. The input is never modified. Nonfinite controls
/// use neutral defaults; negative controls clamp to zero.
///
/// Zero dimensions, size overflow, or a length other than width * height * 4
/// return an empty vector. Callers supply padding and crop/clip after filtering;
/// For radius >= 4 allow 2 * ceil(radius / 2) * passes + 2 source pixels of
/// padding for support; smaller radii require radius * passes pixels.
pub fn blur_region(rgba: &[u8], width: usize, height: usize, params: BlurParams) -> Vec<u8> {
    if !valid_image(rgba.len(), width, height) {
        return Vec::new();
    }
    let filtered = params.radius != 0 && params.passes != 0;
    let factor = if params.radius >= 4 { 2 } else { 1 };
    let small_width = width.div_ceil(factor);
    let small_height = height.div_ceil(factor);
    let pixels = if filtered {
        let mut pixels = downsample(rgba, width, height, small_width, small_height, factor);
        let radius = usize::from(params.radius).div_ceil(factor);
        let rows = small_height.min(2 * radius + 2) + 1;
        let mut scratch = vec![[0.0; 4]; rows * small_width];
        for _ in 0..params.passes {
            box_pass(&mut pixels, &mut scratch, small_width, radius);
        }
        pixels
    } else {
        Vec::new()
    };
    let saturation = finite_control(params.saturation, 1.0).max(0.0);
    let brightness = finite_control(params.brightness, 1.0).max(0.0);
    let noise = finite_control(params.noise, 0.0).clamp(0.0, 1.0);
    if !filtered && saturation == 1.0 && brightness == 1.0 && noise == 0.0 {
        return rgba.to_vec();
    }

    // Bound the lookup table even for extremely wide, shallow crops.
    let columns: Vec<_> = (0..width.min(8192))
        .take(if filtered && factor == 2 { width } else { 0 })
        .map(|x| sample_axis(x, small_width, width))
        .collect();
    let mut result = vec![0; rgba.len()];
    render_rows(&mut result, width, height, |y, row| {
        let (y0, y1, fy) = sample_axis(y, small_height, height);
        for (x, output) in row.chunks_exact_mut(4).enumerate() {
            let index = y * width + x;
            let pixel = if filtered {
                let mut pixel = if factor == 1 {
                    pixels[index]
                } else {
                    let (x0, x1, fx) = columns
                        .get(x)
                        .copied()
                        .unwrap_or_else(|| sample_axis(x, small_width, width));
                    let top = interpolate(
                        pixels[y0 * small_width + x0],
                        pixels[y0 * small_width + x1],
                        fx,
                    );
                    let bottom = interpolate(
                        pixels[y1 * small_width + x0],
                        pixels[y1 * small_width + x1],
                        fx,
                    );
                    interpolate(top, bottom, fy)
                };
                if pixel[3] > 0.0 {
                    let scale = 255.0 / pixel[3];
                    for channel in &mut pixel[..3] {
                        *channel *= scale;
                    }
                } else {
                    pixel = [0.0; 4];
                }
                pixel
            } else {
                let source = &rgba[index * 4..index * 4 + 4];
                [
                    f64::from(source[0]),
                    f64::from(source[1]),
                    f64::from(source[2]),
                    f64::from(source[3]),
                ]
            };
            let luma = 0.2126 * pixel[0] + 0.7152 * pixel[1] + 0.0722 * pixel[2];
            let grain = if noise == 0.0 {
                0.0
            } else {
                spatial_noise(x, y) * noise * 255.0
            };
            for (channel, output) in output[..3].iter_mut().enumerate() {
                *output = byte((luma + (pixel[channel] - luma) * saturation) * brightness + grain);
            }
            output[3] = byte(pixel[3]);
        }
    });
    result
}

// Only reconstruction is independent across bands. Box sums must retain their
// exact accumulation order, including across the band boundaries.
fn render_rows(
    result: &mut [u8],
    width: usize,
    height: usize,
    render: impl Fn(usize, &mut [u8]) + Sync,
) {
    let row_bytes = width * 4;
    let bands = (width * height / (128 * 1024)).clamp(1, 4).min(height);
    let workers = if bands > 1 {
        std::thread::available_parallelism().map_or(1, |n| n.get().min(bands))
    } else {
        1
    };
    let rows = height.div_ceil(workers);
    let render_band = |first: usize, band: &mut [u8]| {
        for (dy, row) in band.chunks_exact_mut(row_bytes).enumerate() {
            render(first + dy, row);
        }
    };
    if workers == 1 {
        return render_band(0, result);
    }
    let completed = std::thread::scope(|scope| {
        let mut offset = 0;
        let mut remaining = &mut result[..];
        while remaining.len() > rows * row_bytes {
            let (band, tail) = remaining.split_at_mut(rows * row_bytes);
            remaining = tail;
            if std::thread::Builder::new()
                .spawn_scoped(scope, move || render_band(offset, band))
                .is_err()
            {
                return offset;
            }
            offset += rows;
        }
        render_band(offset, remaining);
        height
    });
    if completed < height {
        render_band(completed, &mut result[completed * row_bytes..]);
    }
}

fn valid_image(len: usize, width: usize, height: usize) -> bool {
    width != 0
        && height != 0
        && width.checked_mul(height).and_then(|n| n.checked_mul(4)) == Some(len)
}

fn finite_control(value: f32, fallback: f64) -> f64 {
    if value.is_finite() {
        f64::from(value)
    } else {
        fallback
    }
}

fn byte(value: f64) -> u8 {
    value.round().clamp(0.0, 255.0) as u8
}

fn downsample(
    rgba: &[u8],
    width: usize,
    height: usize,
    small_width: usize,
    small_height: usize,
    factor: usize,
) -> Vec<Pixel> {
    let mut result = vec![[0.0; 4]; small_width * small_height];
    for y in 0..small_height {
        for x in 0..small_width {
            let x0 = x * factor;
            let y0 = y * factor;
            let x1 = (x0 + factor).min(width);
            let y1 = (y0 + factor).min(height);
            let mut sum = [0.0; 4];
            for sy in y0..y1 {
                for sx in x0..x1 {
                    let pixel = &rgba[(sy * width + sx) * 4..][..4];
                    let alpha = f64::from(pixel[3]);
                    for channel in 0..3 {
                        sum[channel] += f64::from(pixel[channel]) * alpha / 255.0;
                    }
                    sum[3] += alpha;
                }
            }
            let count = ((x1 - x0) * (y1 - y0)) as f64;
            result[y * small_width + x] = sum.map(|value| value / count);
        }
    }
    result
}

fn horizontal_row(source: &[Pixel], row: &mut [Pixel], radius: usize) {
    let width = source.len();
    let diameter = radius * 2 + 1;
    let mut sum = [0.0; 4];
    for offset in 0..diameter {
        let pixel = source[offset.saturating_sub(radius).min(width - 1)];
        for channel in 0..4 {
            sum[channel] += pixel[channel];
        }
    }
    for (x, pixel) in row.iter_mut().enumerate() {
        *pixel = sum.map(|value| value / diameter as f64);
        let leaving = source[x.saturating_sub(radius)];
        let entering = source[(x + radius + 1).min(width - 1)];
        for channel in 0..4 {
            sum[channel] += entering[channel] - leaving[channel];
        }
    }
}

// Filter each source row before overwriting it. The ring holds the current
// vertical window plus its next incoming row, so both edges remain available
// when updating the sum. Reuse the same allocation for every blur pass.
fn box_pass(pixels: &mut [Pixel], scratch: &mut [Pixel], width: usize, radius: usize) {
    let height = pixels.len() / width;
    let diameter = radius * 2 + 1;
    let (sums, ring) = scratch.split_at_mut(width);
    let slots = ring.len() / width;
    let range = |row: usize| {
        let start = (row % slots) * width;
        start..start + width
    };
    for (row, source) in pixels.chunks_exact(width).take(radius + 1).enumerate() {
        horizontal_row(source, &mut ring[range(row)], radius);
    }
    sums.fill([0.0; 4]);
    for offset in 0..diameter {
        let row = offset.saturating_sub(radius).min(height - 1);
        for (sum, sample) in sums.iter_mut().zip(&ring[range(row)]) {
            for channel in 0..4 {
                sum[channel] += sample[channel];
            }
        }
    }
    for y in 0..height {
        let next = y + radius + 1;
        if next < height {
            let start = next * width;
            horizontal_row(&pixels[start..start + width], &mut ring[range(next)], radius);
        }
        let leaving = &ring[range(y.saturating_sub(radius))];
        let entering = &ring[range(next.min(height - 1))];
        let dest = &mut pixels[y * width..][..width];
        for i in 0..width {
            dest[i] = sums[i].map(|value| value / diameter as f64);
            for channel in 0..4 {
                sums[i][channel] += entering[i][channel] - leaving[i][channel];
            }
        }
    }
}

fn sample_axis(pos: usize, small: usize, full: usize) -> (usize, usize, f64) {
    let coord = ((pos as f64 + 0.5) * small as f64 / full as f64 - 0.5).max(0.0);
    let low = (coord as usize).min(small - 1);
    (low, (low + 1).min(small - 1), coord - low as f64)
}

fn interpolate(a: Pixel, b: Pixel, fraction: f64) -> Pixel {
    std::array::from_fn(|i| a[i] * (1.0 - fraction) + b[i] * fraction)
}

fn spatial_noise(x: usize, y: usize) -> f64 {
    let mut hash = (x as u64).wrapping_mul(0x9e37_79b9_7f4a_7c15)
        ^ (y as u64).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    hash = (hash ^ (hash >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    hash = (hash ^ (hash >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
    hash ^= hash >> 31;
    (hash >> 32) as f64 / f64::from(u32::MAX) * 2.0 - 1.0
}

/// Multiplies straight-alpha coverage by a crop-local rectangle/rounded mask.
///
/// RGB is preserved, including outside the region. Zero radius gives a hard
/// rectangle; positive radii have a one-pixel antialiased boundary and clamp to
/// half the shorter rectangle side. Nonfinite/negative radii become zero.
/// Offscreen portions are intersected with the image without moving corners.
/// Invalid image dimensions/length return false without modifying the buffer.
pub fn clip_region_alpha(
    rgba: &mut [u8],
    width: usize,
    height: usize,
    region: ClipRect,
    corner_radius: f32,
) -> bool {
    if !valid_image(rgba.len(), width, height) {
        return false;
    }
    let right = region.x.saturating_add(region.width);
    let bottom = region.y.saturating_add(region.height);
    let radius = finite_control(corner_radius, 0.0)
        .max(0.0)
        .min(region.width.min(region.height) as f64 / 2.0);
    if radius == 0.0 {
        let left = region.x.min(width);
        let right = right.min(width);
        for (y, row) in rgba.chunks_exact_mut(width * 4).enumerate() {
            let clear = |slice: &mut [u8]| {
                slice.chunks_exact_mut(4).for_each(|pixel| pixel[3] = 0);
            };
            if y < region.y || y >= bottom {
                clear(row);
            } else {
                clear(&mut row[..left * 4]);
                clear(&mut row[right * 4..]);
            }
        }
        return true;
    }
    for (index, pixel) in rgba.chunks_exact_mut(4).enumerate() {
        let x = index % width;
        let y = index / width;
        let coverage = if x < region.x || x >= right || y < region.y || y >= bottom {
            0.0
        } else {
            let local_x = (x - region.x) as f64 + 0.5;
            let local_y = (y - region.y) as f64 + 0.5;
            let dx = (radius - local_x)
                .max(local_x - (region.width as f64 - radius))
                .max(0.0);
            let dy = (radius - local_y)
                .max(local_y - (region.height as f64 - radius))
                .max(0.0);
            (radius + 0.5 - (dx * dx + dy * dy).sqrt()).clamp(0.0, 1.0)
        };
        pixel[3] = byte(f64::from(pixel[3]) * coverage);
    }
    true
}

#[cfg(test)]
mod tests {
    use super::*;

    // Keep the scalar 1781e5c0 implementation as a byte-exact oracle and timing baseline.
    fn reference_blur(rgba: &[u8], width: usize, height: usize, params: BlurParams) -> Vec<u8> {
        if !valid_image(rgba.len(), width, height) {
            return Vec::new();
        }
        let filtered = params.radius != 0 && params.passes != 0;
        let factor = if params.radius >= 4 { 2 } else { 1 };
        let small_width = width.div_ceil(factor);
        let small_height = height.div_ceil(factor);
        let pixels = if filtered {
            let mut pixels = downsample(rgba, width, height, small_width, small_height, factor);
            let mut scratch = vec![[0.0; 4]; pixels.len()];
            let radius = usize::from(params.radius).div_ceil(factor);
            for _ in 0..params.passes {
                box_axis(
                    &pixels,
                    &mut scratch,
                    small_width,
                    small_height,
                    radius,
                    true,
                );
                box_axis(
                    &scratch,
                    &mut pixels,
                    small_width,
                    small_height,
                    radius,
                    false,
                );
            }
            pixels
        } else {
            Vec::new()
        };
        let saturation = finite_control(params.saturation, 1.0).max(0.0);
        let brightness = finite_control(params.brightness, 1.0).max(0.0);
        let noise = finite_control(params.noise, 0.0).clamp(0.0, 1.0);
        let mut result = vec![0; rgba.len()];
        for (index, output) in result.chunks_exact_mut(4).enumerate() {
            let x = index % width;
            let y = index / width;
            let pixel = if filtered {
                let mut pixel = bilinear(&pixels, small_width, small_height, width, height, x, y);
                if pixel[3] > 0.0 {
                    let scale = 255.0 / pixel[3];
                    for channel in &mut pixel[..3] {
                        *channel *= scale;
                    }
                } else {
                    pixel = [0.0; 4];
                }
                pixel
            } else {
                let source = &rgba[index * 4..index * 4 + 4];
                [
                    f64::from(source[0]),
                    f64::from(source[1]),
                    f64::from(source[2]),
                    f64::from(source[3]),
                ]
            };
            let luma = 0.2126 * pixel[0] + 0.7152 * pixel[1] + 0.0722 * pixel[2];
            let grain = if noise == 0.0 {
                0.0
            } else {
                spatial_noise(x, y) * noise * 255.0
            };
            for (channel, output) in output[..3].iter_mut().enumerate() {
                *output = byte((luma + (pixel[channel] - luma) * saturation) * brightness + grain);
            }
            output[3] = byte(pixel[3]);
        }
        result
    }

    fn box_axis(
        input: &[Pixel],
        output: &mut [Pixel],
        width: usize,
        height: usize,
        radius: usize,
        horizontal: bool,
    ) {
        let (lines, length, stride) = if horizontal {
            (height, width, 1)
        } else {
            (width, height, width)
        };
        let diameter = radius * 2 + 1;
        for line in 0..lines {
            let base = if horizontal { line * width } else { line };
            let mut sum = [0.0; 4];
            for offset in 0..diameter {
                let position = offset.saturating_sub(radius).min(length - 1);
                for (sum, value) in sum.iter_mut().zip(input[base + position * stride]) {
                    *sum += value;
                }
            }
            for position in 0..length {
                output[base + position * stride] = sum.map(|value| value / diameter as f64);
                let leaving = input[base + position.saturating_sub(radius) * stride];
                let entering = input[base + (position + radius + 1).min(length - 1) * stride];
                for channel in 0..4 {
                    sum[channel] += entering[channel] - leaving[channel];
                }
            }
        }
    }

    fn bilinear(
        pixels: &[Pixel],
        small_width: usize,
        small_height: usize,
        width: usize,
        height: usize,
        x: usize,
        y: usize,
    ) -> Pixel {
        let sx = ((x as f64 + 0.5) * small_width as f64 / width as f64 - 0.5).max(0.0);
        let sy = ((y as f64 + 0.5) * small_height as f64 / height as f64 - 0.5).max(0.0);
        let x0 = (sx as usize).min(small_width - 1);
        let y0 = (sy as usize).min(small_height - 1);
        let x1 = (x0 + 1).min(small_width - 1);
        let y1 = (y0 + 1).min(small_height - 1);
        let fx = sx - x0 as f64;
        let fy = sy - y0 as f64;
        let mut result = [0.0; 4];
        for (channel, value) in result.iter_mut().enumerate() {
            let top = pixels[y0 * small_width + x0][channel] * (1.0 - fx)
                + pixels[y0 * small_width + x1][channel] * fx;
            let bottom = pixels[y1 * small_width + x0][channel] * (1.0 - fx)
                + pixels[y1 * small_width + x1][channel] * fx;
            *value = top * (1.0 - fy) + bottom * fy;
        }
        result
    }

    fn patterned(width: usize, height: usize) -> Vec<u8> {
        let mut seed = 17_u32;
        (0..width * height * 4)
            .map(|_| {
                seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
                (seed >> 24) as u8
            })
            .collect()
    }

    #[test]
    fn blur_matches_reference_across_edges_passes_and_alpha() {
        for (width, height) in [(1, 1), (1, 15), (8, 1), (7, 10), (32, 21), (67, 49)] {
            let input = patterned(width, height);
            for (radius, passes) in [(0, 3), (12, 0), (1, 1), (3, 3), (4, 2), (13, 3), (255, 1)] {
                for base in [neutral(), BlurParams::default()] {
                    let params = BlurParams {
                        radius,
                        passes,
                        ..base
                    };
                    let expected = reference_blur(&input, width, height, params);
                    let actual = blur_region(&input, width, height, params);
                    assert!(actual == expected, "{width}x{height} {params:?}");
                }
            }
        }
    }

    #[test]
    fn narrow_filter_matches_reference_while_the_row_buffer_wraps() {
        for (width, height) in [(1, 400), (79, 2), (640, 97), (173, 241)] {
            let input = patterned(width, height);
            for radius in [1, 2, 3, 4, 7, 16, 32] {
                let params = BlurParams { radius, passes: 4, ..BlurParams::default() };
                assert!(blur_region(&input, width, height, params)
                    == reference_blur(&input, width, height, params), "{width}x{height}, radius {radius}");
            }
        }
    }

    #[test]
    #[ignore = "measure peak RSS in a separate process"]
    fn measure_full_resolution_blur_memory() {
        let (width, height) = (1920, 1200);
        let input = patterned(width, height);
        let pixels = blur_region(&input, width, height, BlurParams { radius: 3, ..BlurParams::default() });
        let checksum = pixels.iter().fold(0_u64, |acc, &v| acc.wrapping_mul(31).wrapping_add(v.into()));
        assert_eq!(pixels.len(), input.len());
        eprintln!("1920x1200 radius 3 checksum={checksum:016x}");
    }

    #[test]
    fn large_odd_crop_matches_reference_at_every_pixel() {
        let (width, height) = (1025, 769);
        let input = patterned(width, height);
        let params = BlurParams::default();
        let expected = reference_blur(&input, width, height, params);
        let actual = blur_region(&input, width, height, params);
        assert!(actual == expected);
    }

    #[test]
    #[ignore = "release CPU blur benchmark"]
    fn bench_blur_region() {
        use std::hint::black_box;
        use std::time::Instant;

        for (width, height, radius) in [(480, 160, 12), (960, 540, 3), (1920, 1200, 12)] {
            let input = patterned(width, height);
            let params = BlurParams {
                radius,
                ..BlurParams::default()
            };
            let expected = reference_blur(&input, width, height, params);
            assert!(blur_region(&input, width, height, params) == expected);
            let mut samples = [[0.0; 7]; 2];
            for i in 0..7 {
                let filters = [
                    reference_blur as fn(&[u8], usize, usize, BlurParams) -> Vec<u8>,
                    blur_region,
                ];
                for index in [i % 2, 1 - i % 2] {
                    let start = Instant::now();
                    let result = filters[index](black_box(&input), width, height, params);
                    samples[index][i] = start.elapsed().as_secs_f64() * 1000.0;
                    assert!(result == expected);
                }
            }
            let [old, new] = samples.map(|mut times| {
                times.sort_unstable_by(f64::total_cmp);
                times[3]
            });
            eprintln!(
                "{width}x{height} radius={radius}: {old:.3} -> {new:.3} ms ({:.2}x)",
                old / new
            );
        }
    }

    fn neutral() -> BlurParams {
        BlurParams {
            radius: 0,
            passes: 3,
            noise: 0.0,
            saturation: 1.0,
            brightness: 1.0,
        }
    }

    #[test]
    fn default_params_match_requested_backdrop_material() {
        assert_eq!(
            BlurParams::default(),
            BlurParams {
                radius: 12,
                passes: 3,
                noise: 0.02,
                saturation: 1.12,
                brightness: 1.04
            }
        );
    }

    #[test]
    fn small_radii_filter_at_full_resolution() {
        let mut input = solid(9, 1, [0, 0, 0, 255]);
        input[4 * 4..][..4].copy_from_slice(&[255; 4]);
        for (radius, expected) in [
            (1, [0, 0, 0, 85, 85, 85, 0, 0, 0]),
            (2, [0, 0, 51, 51, 51, 51, 51, 0, 0]),
            (3, [0, 36, 36, 36, 36, 36, 36, 36, 0]),
        ] {
            let result = blur_region(
                &input,
                9,
                1,
                BlurParams {
                    radius,
                    passes: 1,
                    ..neutral()
                },
            );
            assert_eq!(
                result.chunks_exact(4).map(|p| p[0]).collect::<Vec<_>>(),
                expected,
                "radius {radius}"
            );
        }
    }

    fn solid(width: usize, height: usize, pixel: [u8; 4]) -> Vec<u8> {
        pixel.repeat(width * height)
    }

    #[test]
    fn disabled_blur_preserves_pixels_and_does_not_modify_input() {
        let input = vec![250, 13, 81, 17, 7, 93, 220, 255];
        assert_eq!(blur_region(&input, 2, 1, neutral()), input);
        assert_eq!(input[0], 250);
        assert_eq!(
            blur_region(
                &input,
                2,
                1,
                BlurParams {
                    radius: 12,
                    passes: 0,
                    ..neutral()
                }
            ),
            input
        );
    }

    #[test]
    fn rejects_inconsistent_empty_and_overflowing_dimensions() {
        for (input, width, height) in [
            (&[1, 2, 3][..], 1, 1),
            (&[0; 8][..], 1, 1),
            (&[0; 4][..], 0, 1),
            (&[][..], usize::MAX, 2),
            (&[][..], 0, 0),
        ] {
            assert!(blur_region(input, width, height, neutral()).is_empty());
        }
    }

    #[test]
    fn constant_colour_survives_all_edges_and_maximum_radius() {
        for (width, height) in [(1, 1), (1, 9), (11, 1), (7, 13)] {
            let input = solid(width, height, [35, 81, 210, 97]);
            assert_eq!(
                blur_region(
                    &input,
                    width,
                    height,
                    BlurParams {
                        radius: 255,
                        ..neutral()
                    }
                ),
                input
            );
        }
    }

    #[test]
    fn downsample_averages_every_pixel_in_two_by_two_blocks() {
        let mut input = solid(2, 2, [0, 0, 0, 255]);
        input[..4].copy_from_slice(&[255, 255, 255, 255]);
        assert_eq!(
            blur_region(
                &input,
                2,
                2,
                BlurParams {
                    radius: 12,
                    ..neutral()
                }
            ),
            solid(2, 2, [64, 64, 64, 255])
        );
    }

    #[test]
    fn sliding_box_edges_and_bilinear_reconstruction_have_expected_values() {
        let input: Vec<u8> = (0..4)
            .flat_map(|_| {
                [
                    solid(4, 1, [0, 0, 0, 255]),
                    solid(4, 1, [255, 255, 255, 255]),
                ]
                .concat()
            })
            .collect();
        let result = blur_region(
            &input,
            8,
            4,
            BlurParams {
                radius: 4,
                passes: 1,
                ..neutral()
            },
        );
        let row: Vec<u8> = result.chunks_exact(4).take(8).map(|p| p[0]).collect();
        assert_eq!(row, [51, 64, 89, 115, 140, 166, 191, 204]);
    }

    #[test]
    fn horizontal_and_vertical_boxes_filter_all_four_channels() {
        let mut input = solid(8, 8, [0, 0, 0, 128]);
        for y in 0..4 {
            for x in 0..4 {
                input[(y * 8 + x) * 4..][..4].copy_from_slice(&[255, 255, 255, 128]);
            }
        }
        let result = blur_region(
            &input,
            8,
            8,
            BlurParams {
                radius: 4,
                passes: 1,
                ..neutral()
            },
        );
        assert_eq!(&result[..4], &[163, 163, 163, 128]);
        assert_eq!(&result[7 * 4..][..4], &[41, 41, 41, 128]);
        assert_eq!(&result[56 * 4..][..4], &[41, 41, 41, 128]);
        assert_eq!(&result[63 * 4..][..4], &[10, 10, 10, 128]);
        let transparent = solid(3, 7, [255, 20, 180, 0]);
        assert_eq!(
            blur_region(
                &transparent,
                3,
                7,
                BlurParams {
                    radius: 12,
                    ..neutral()
                }
            ),
            vec![0; transparent.len()]
        );
    }

    #[test]
    fn radius_larger_than_image_repeats_boundary_pixels() {
        let input: Vec<u8> = (0..4)
            .flat_map(|_| {
                [
                    solid(4, 1, [0, 0, 0, 255]),
                    solid(4, 1, [255, 255, 255, 255]),
                ]
                .concat()
            })
            .collect();
        let result = blur_region(
            &input,
            8,
            4,
            BlurParams {
                radius: 255,
                passes: 1,
                ..neutral()
            },
        );
        assert_eq!(&result[..4], &[126, 126, 126, 255]);
        assert_eq!(&result[7 * 4..][..4], &[129, 129, 129, 255]);
    }

    #[test]
    fn repeated_passes_spread_an_impulse_further() {
        let mut input = solid(36, 4, [0, 0, 0, 255]);
        for y in 0..4 {
            for x in 16..20 {
                input[(y * 36 + x) * 4..(y * 36 + x) * 4 + 4].copy_from_slice(&[255; 4]);
            }
        }
        let once = blur_region(
            &input,
            36,
            4,
            BlurParams {
                radius: 4,
                passes: 1,
                ..neutral()
            },
        );
        let thrice = blur_region(
            &input,
            36,
            4,
            BlurParams {
                radius: 4,
                passes: 3,
                ..neutral()
            },
        );
        assert_eq!(once[4 * 4], 0);
        assert!(thrice[4 * 4] > 0);
        assert!(thrice[18 * 4] < once[18 * 4]);
    }

    #[test]
    fn two_dimensional_blur_is_symmetric_and_includes_partial_tiles() {
        let mut input = solid(9, 9, [0, 0, 0, 255]);
        input[(8 * 9 + 8) * 4] = 255;
        let result = blur_region(
            &input,
            9,
            9,
            BlurParams {
                radius: 4,
                passes: 2,
                ..neutral()
            },
        );
        assert_eq!(result.len(), input.len());
        assert!(result[(8 * 9 + 8) * 4] > 0);
        for y in 0..9 {
            for x in 0..9 {
                assert_eq!(result[(y * 9 + x) * 4], result[(x * 9 + y) * 4]);
            }
        }
    }

    #[test]
    fn alpha_weighting_prevents_transparent_colour_bleeding() {
        let mut input = solid(2, 2, [255, 0, 0, 0]);
        input[..4].copy_from_slice(&[0, 0, 255, 255]);
        assert_eq!(
            blur_region(
                &input,
                2,
                2,
                BlurParams {
                    radius: 12,
                    ..neutral()
                }
            ),
            solid(2, 2, [0, 0, 255, 64])
        );
    }

    #[test]
    fn saturation_uses_rec709_and_brightness_is_multiplicative() {
        let input = [255, 0, 0, 99, 0, 255, 0, 128, 0, 0, 255, 255];
        assert_eq!(
            blur_region(
                &input,
                3,
                1,
                BlurParams {
                    saturation: 0.0,
                    ..neutral()
                }
            ),
            [54, 54, 54, 99, 182, 182, 182, 128, 18, 18, 18, 255]
        );
        assert_eq!(
            blur_region(
                &[100, 200, 250, 81],
                1,
                1,
                BlurParams {
                    brightness: 1.5,
                    ..neutral()
                }
            ),
            [150, 255, 255, 81]
        );
    }

    #[test]
    fn nonfinite_and_negative_controls_have_safe_neutral_defaults() {
        let input = solid(2, 2, [40, 80, 120, 160]);
        assert_eq!(
            blur_region(
                &input,
                2,
                2,
                BlurParams {
                    noise: f32::NAN,
                    saturation: f32::INFINITY,
                    brightness: f32::NAN,
                    ..neutral()
                }
            ),
            input
        );
        assert_eq!(
            blur_region(
                &[40, 80, 120, 160],
                1,
                1,
                BlurParams {
                    noise: -1.0,
                    saturation: -2.0,
                    brightness: -1.0,
                    ..neutral()
                }
            ),
            [0, 0, 0, 160]
        );
    }

    #[test]
    fn noise_is_spatial_deterministic_bounded_and_preserves_alpha() {
        let input = solid(17, 9, [128, 128, 128, 173]);
        let params = BlurParams {
            noise: 0.05,
            ..neutral()
        };
        let first = blur_region(&input, 17, 9, params);
        assert_eq!(first, blur_region(&input, 17, 9, params));
        assert_ne!(first, input);
        assert!(first
            .chunks_exact(4)
            .all(|p| (115..=141).contains(&p[0]) && p[0] == p[1] && p[1] == p[2] && p[3] == 173));
        assert!(first.chunks_exact(4).any(|p| p[0] < 128));
        assert!(first.chunks_exact(4).any(|p| p[0] > 128));
    }

    #[test]
    fn rectangular_clip_preserves_rgb_and_interior_alpha() {
        let mut input = solid(4, 3, [10, 20, 30, 128]);
        assert!(clip_region_alpha(
            &mut input,
            4,
            3,
            ClipRect {
                x: 1,
                y: 1,
                width: 2,
                height: 1
            },
            0.0
        ));
        let alpha: Vec<u8> = input.chunks_exact(4).map(|p| p[3]).collect();
        assert_eq!(alpha, [0, 0, 0, 0, 0, 128, 128, 0, 0, 0, 0, 0]);
        assert!(input.chunks_exact(4).all(|p| p[..3] == [10, 20, 30]));
    }

    #[test]
    fn rounded_clip_has_transparent_corners_and_antialiased_edges() {
        let mut input = solid(8, 8, [60, 90, 120, 200]);
        assert!(clip_region_alpha(
            &mut input,
            8,
            8,
            ClipRect {
                x: 0,
                y: 0,
                width: 8,
                height: 8
            },
            4.0
        ));
        assert_eq!(input[3], 0);
        assert!(input[4 + 3] > 0 && input[4 + 3] < 200);
        assert_eq!(input[(4 * 8 + 4) * 4 + 3], 200);
        for y in 0..8 {
            for x in 0..8 {
                assert_eq!(
                    input[(y * 8 + x) * 4 + 3],
                    input[((7 - y) * 8 + 7 - x) * 4 + 3]
                );
            }
        }
    }

    #[test]
    fn clipping_handles_offscreen_empty_and_overflowing_rectangles() {
        for region in [
            ClipRect {
                x: usize::MAX,
                y: 0,
                width: usize::MAX,
                height: 1,
            },
            ClipRect {
                x: 0,
                y: 0,
                width: 0,
                height: 4,
            },
        ] {
            let mut input = solid(2, 2, [1, 2, 3, 255]);
            assert!(clip_region_alpha(&mut input, 2, 2, region, f32::NAN));
            assert!(input.chunks_exact(4).all(|p| p[3] == 0));
        }
        let mut input = vec![1, 2, 3];
        assert!(!clip_region_alpha(
            &mut input,
            1,
            1,
            ClipRect {
                x: 0,
                y: 0,
                width: 1,
                height: 1
            },
            0.0
        ));
        assert_eq!(input, [1, 2, 3]);
    }
}
