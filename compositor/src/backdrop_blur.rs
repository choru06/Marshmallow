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
    for (index, pixel) in rgba.chunks_exact_mut(4).enumerate() {
        let x = index % width;
        let y = index / width;
        let coverage = if x < region.x || x >= right || y < region.y || y >= bottom {
            0.0
        } else if radius == 0.0 {
            1.0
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
