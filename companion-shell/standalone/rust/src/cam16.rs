// SPDX-License-Identifier: Apache-2.0
// Copyright 2021 Google LLC (CAM16 and color-space equations).
// Marshmallow contributors: Rust adaptation with bounded binary gamut solver.
// Based on material-foundation/material-color-utilities, Apache-2.0.
// See companion-shell/colorize/LICENSE.txt and THIRD_PARTY.md for attribution.
//! CAM16 hue/chroma and CIE L* tone with an sRGB-only gamut solver, as in
//! cam16_hct.py: default D65 viewing conditions, hue and tone are kept and
//! chroma is reduced rather than clipping channels.
use std::f64::consts::PI;

type Triple = [f64; 3];
type Matrix = [Triple; 3];
pub(super) type Rgb = [u8; 3];

const RGB_XYZ: Matrix = [[0.41233895, 0.35762064, 0.18051042], [0.2126, 0.7152, 0.0722], [0.01932141, 0.11916382, 0.95034478]];
const XYZ_RGB: Matrix = [
    [3.2413774792388685, -1.5376652402851851, -0.49885366846268053],
    [-0.9691452513005321, 1.8758853451067872, 0.04156585616912061],
    [0.05562093689691305, -0.20395524564742123, 1.0571799111220335],
];
const XYZ_CONE: Matrix = [[0.401288, 0.650173, -0.051461], [-0.250268, 1.204414, 0.045854], [-0.002079, 0.048952, 0.953127]];
const CONE_XYZ: Matrix = [[1.86206786, -1.01125463, 0.14918677], [0.38752654, 0.62144744, -0.00897398], [-0.01584150, -0.03412294, 1.04996444]];
const D65: Triple = [95.047, 100.0, 108.883];
const EPSILON: f64 = 216.0 / 24389.0;
const KAPPA: f64 = 24389.0 / 27.0;
const C: f64 = 0.69;

fn mat(matrix: &Matrix, [x, y, z]: Triple) -> Triple { matrix.map(|[a, b, c]| a * x + b * y + c * z) }

/// One sRGB byte as linear light, 0..=100.
fn linear(channel: u8) -> f64 {
    let c = f64::from(channel) / 255.0;
    100.0 * if c <= 0.04045 { c / 12.92 } else { ((c + 0.055) / 1.055).powf(2.4) }
}

fn delinear(channel: f64) -> u8 {
    let c = (channel / 100.0).clamp(0.0, 1.0);
    (255.0 * if c <= 0.0031308 { 12.92 * c } else { 1.055 * c.powf(1.0 / 2.4) - 0.055 }).round() as u8
}

/// Relative luminance, 0..=1.
pub(super) fn luminance(rgb: Rgb) -> f64 { mat(&RGB_XYZ, rgb.map(linear))[1] / 100.0 }

fn y_from_tone(tone: f64) -> f64 { 100.0 * if tone > 8.0 { ((tone + 16.0) / 116.0).powi(3) } else { tone / KAPPA } }

fn tone_from_y(y: f64) -> f64 {
    let y = (y / 100.0).max(0.0);
    if y > EPSILON { 116.0 * y.cbrt() - 16.0 } else { KAPPA * y }
}

/// The default viewing conditions: D65, L*=50, surround 2, adapted luminance.
pub(super) struct Cam { z: f64, nbb: f64, fl: f64, rgb_d: Triple, alpha_scale: f64, aw: f64 }

impl Cam {
    pub(super) fn new() -> Self {
        let n = y_from_tone(50.0) / 100.0;
        let la = 200.0 / PI * n;
        let k4 = (1.0 / (5.0 * la + 1.0)).powi(4);
        let d = (1.0 - ((-la - 42.0) / 92.0).exp() / 3.6).clamp(0.0, 1.0);
        let mut cam = Self {
            z: 1.48 + n.sqrt(),
            nbb: 0.725 / n.powf(0.2),
            fl: k4 * la + 0.1 * (1.0 - k4).powi(2) * (5.0 * la).cbrt(),
            rgb_d: mat(&XYZ_CONE, D65).map(|value| d * 100.0 / value + 1.0 - d),
            alpha_scale: (1.64 - 0.29f64.powf(n)).powf(0.73),
            aw: 0.0,
        };
        let [r, g, b] = cam.adapted(D65);
        cam.aw = (2.0 * r + g + 0.05 * b) * cam.nbb;
        cam
    }

    fn adapted(&self, xyz: Triple) -> Triple {
        let [r, g, b] = mat(&XYZ_CONE, xyz);
        let [dr, dg, db] = self.rgb_d;
        [r * dr, g * dg, b * db].map(|value| {
            let magnitude = (self.fl * value.abs() / 100.0).powf(0.42);
            (400.0 * magnitude / (magnitude + 27.13)).copysign(value)
        })
    }

    fn unadapt(&self, value: f64) -> f64 {
        let magnitude = value.abs().min(399.999999);
        (100.0 / self.fl * (27.13 * magnitude / (400.0 - magnitude)).powf(1.0 / 0.42)).copysign(value)
    }

    /// Hue degrees, CAM16 chroma and L* tone.
    pub(super) fn hct(&self, rgb: Rgb) -> Triple {
        let xyz = mat(&RGB_XYZ, rgb.map(linear));
        let [r, g, b] = self.adapted(xyz);
        let opponent_a = (11.0 * r - 12.0 * g + b) / 11.0;
        let opponent_b = (r + g - 2.0 * b) / 9.0;
        let hue = opponent_b.atan2(opponent_a).to_degrees().rem_euclid(360.0);
        let achromatic = (2.0 * r + g + 0.05 * b) * self.nbb;
        let j = 100.0 * (achromatic / self.aw).max(0.0).powf(C * self.z);
        let eccentricity = 0.25 * ((hue.to_radians() + 2.0).cos() + 3.8);
        let p1 = 50000.0 / 13.0 * eccentricity * self.nbb;
        let t = (p1 * opponent_a.hypot(opponent_b) / (r + g + 1.05 * b + 0.305).max(0.000001)).max(0.0);
        [hue, t.powf(0.9) * self.alpha_scale * (j / 100.0).sqrt(), tone_from_y(xyz[1])]
    }

    /// Inverse CAM16; not finite for a degenerate response.
    fn xyz(&self, j: f64, chroma: f64, hue: f64) -> Triple {
        let radians = hue.to_radians();
        let (sine, cosine) = radians.sin_cos();
        let p1 = 0.25 * ((radians + 2.0).cos() + 3.8) * 50000.0 / 13.0 * self.nbb;
        let t = (chroma / (j / 100.0).sqrt() / self.alpha_scale).powf(1.0 / 0.9);
        let p2 = self.aw * (j / 100.0).powf(1.0 / (C * self.z)) / self.nbb;
        let gamma = 23.0 * (p2 + 0.305) * t / (23.0 * p1 + t * (11.0 * cosine + 108.0 * sine));
        let (a, b) = (gamma * cosine, gamma * sine);
        let responses = [460.0 * p2 + 451.0 * a + 288.0 * b, 460.0 * p2 - 891.0 * a - 261.0 * b, 460.0 * p2 - 220.0 * a - 6300.0 * b];
        let [r, g, b] = responses.map(|response| self.unadapt(response / 1403.0));
        let [dr, dg, db] = self.rgb_d;
        mat(&CONE_XYZ, [r / dr, g / dg, b / db])
    }

    /// Newton's method for a fixed target Y, then a residual and gamut check.
    fn rgb(&self, hue: f64, chroma: f64, target: f64) -> Option<Rgb> {
        let mut j = (target.sqrt() * 11.0).clamp(0.001, 100.0);
        let mut xyz = self.xyz(j, chroma, hue);
        for _ in 0..12 {
            let current = xyz[1];
            if !current.is_finite() || current <= 0.0 { return None; }
            if (current - target).abs() < 0.0005 { break; }
            j -= (current - target) * j / (2.0 * current);
            if !(j > 0.0 && j <= 100.1) { return None; }
            xyz = self.xyz(j, chroma, hue);
        }
        let rgb = mat(&XYZ_RGB, xyz);
        let inside = (xyz[1] - target).abs() <= 0.005 && rgb.iter().all(|value| (-0.001..=100.001).contains(value));
        inside.then(|| rgb.map(delinear))
    }

    /// The requested colour, or one of lower chroma inside sRGB.
    pub(super) fn solve(&self, hue: f64, chroma: f64, tone: f64) -> Rgb {
        let (hue, chroma, tone) = (hue.rem_euclid(360.0), chroma.clamp(0.0, 150.0), tone.clamp(0.0, 100.0));
        let target = y_from_tone(tone);
        let mut best = [delinear(target); 3];
        if chroma < 0.001 || !(0.001..=99.999).contains(&tone) { return best; }
        if let Some(exact) = self.rgb(hue, chroma, target) { return exact; }
        let (mut low, mut high) = (0.0, chroma);
        for _ in 0..17 {
            let candidate = (low + high) / 2.0;
            match self.rgb(hue, candidate, target) {
                Some(rgb) => (low, best) = (candidate, rgb),
                None => high = candidate,
            }
        }
        best
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn primaries_match_the_published_values() {
        let cam = Cam::new();
        for (rgb, expected) in [([255, 0, 0], [27.408, 113.357, 53.241]), ([0, 255, 0], [142.139, 108.410, 87.735]),
                                ([0, 0, 255], [282.788, 87.230, 32.297]), ([255, 255, 255], [209.492, 2.869, 100.0])] {
            for (value, expected) in cam.hct(rgb).into_iter().zip(expected) { assert!((value - expected).abs() < 0.02, "{rgb:?} {value}"); }
        }
    }

    #[test]
    fn colours_round_trip_and_are_reduced_into_gamut() {
        let cam = Cam::new();
        for rgb in [[166, 67, 104], [20, 90, 200], [240, 220, 60], [90, 200, 120]] {
            let [hue, chroma, tone] = cam.hct(rgb);
            for (value, expected) in cam.solve(hue, chroma, tone).into_iter().zip(rgb) { assert!(value.abs_diff(expected) <= 1, "{rgb:?}"); }
        }
        // No such light blue exists: hue and tone survive.
        let [hue, chroma, tone] = cam.hct(cam.solve(282.0, 150.0, 90.0));
        assert!((hue - 282.0).abs() < 4.0 && chroma < 40.0 && (tone - 90.0).abs() < 1.0, "{hue} {chroma} {tone}");
        assert_eq!(cam.solve(0.0, 0.0, 50.0), [119; 3]);
    }
}
