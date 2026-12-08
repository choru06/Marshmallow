// SPDX-License-Identifier: GPL-3.0-or-later
//! Bounded, cached compositor-owned text. NanumSquareRound is already shipped
//! by Marshmallow; its license is beside the original font in data/kwin/tabbox.
//! Simple codepoint layout: no IME, bidi shaping or complex-script shaping.

use std::{cell::RefCell, sync::OnceLock};

use fontdue::{Font, FontSettings};
use smithay::{
    backend::{allocator::Fourcc, renderer::element::memory::MemoryRenderBuffer},
    utils::Transform,
};

const FONT: &[u8] = include_bytes!("../../data/kwin/tabbox/org.marshmallow.switcher/contents/fonts/NanumSquareRoundR.ttf");
const MAX_WIDTH: i32 = 960;
const HEIGHT: i32 = 22;
const MAX_SCALE: i32 = 4;

fn font() -> Option<&'static Font> {
    static FONT_CACHE: OnceLock<Option<Font>> = OnceLock::new();
    FONT_CACHE.get_or_init(|| Font::from_bytes(FONT, FontSettings::default()).ok()).as_ref()
}

fn raster(text: &str, width: i32, scale: i32) -> Option<Vec<u8>> {
    let font = font()?;
    let (w, h) = (width * scale, HEIGHT * scale);
    let mut pixels = vec![0u8; (w * h * 4) as usize];
    let px = 15.0 * scale as f32;
    let baseline = 16 * scale;
    let mut pen = 3.0 * scale as f32;
    let end = (w - 3 * scale) as f32;
    // Measure advances once, reserving room for an ellipsis on overflow.
    let chars: Vec<_> = text.chars().take(192).map(|ch| {
        let ch = if font.lookup_glyph_index(ch) == 0 { '?' } else { ch };
        (ch, font.metrics(ch, px).advance_width)
    }).collect();
    let dots = if font.lookup_glyph_index('…') != 0 { '…' } else { '.' };
    let dots_width = font.metrics(dots, px).advance_width;
    let truncate = pen + chars.iter().map(|(_, width)| *width).sum::<f32>() > end;
    let mut glyphs = Vec::new();
    for (ch, advance) in chars {
        if pen + advance > end - if truncate { dots_width } else { 0.0 } { break; }
        glyphs.push((ch, pen));
        pen += advance;
    }
    if truncate && pen + dots_width <= end { glyphs.push((dots, pen)); }
    for (ch, x) in glyphs {
        let (metrics, bitmap) = font.rasterize(ch, px);
        let left = x.round() as i32 + metrics.xmin;
        let top = baseline - metrics.ymin - metrics.height as i32;
        for y in 0..metrics.height {
            for x in 0..metrics.width {
                let (dx, dy) = (left + x as i32, top + y as i32);
                if dx < 0 || dy < 0 || dx >= w || dy >= h { continue; }
                let a = bitmap[y * metrics.width + x];
                let i = ((dy * w + dx) * 4) as usize;
                // Premultiplied white RGBA; union overlapping glyph coverage.
                let a = pixels[i + 3].max(a);
                pixels[i..i + 4].fill(a);
            }
        }
    }
    Some(pixels)
}

struct Label {
    text: String,
    width: i32,
    scale: i32,
    buffer: MemoryRenderBuffer,
}

/// Six card labels plus query, result count, empty message and clear button.
#[derive(Default)]
pub struct Labels {
    slots: RefCell<[Option<Label>; 11]>,
}

impl Labels {
    pub fn with_buffer<T>(&self, slot: usize, text: &str, width: i32, scale: i32,
        f: impl FnOnce(&MemoryRenderBuffer) -> T) -> Option<T> {
        let width = width.min(MAX_WIDTH);
        let scale = scale.clamp(1, MAX_SCALE);
        if width < 16 { return None; }
        let mut slots = self.slots.borrow_mut();
        let entry = slots.get_mut(slot)?;
        if !entry.as_ref().is_some_and(|label| label.text == text && label.width == width && label.scale == scale) {
            let pixels = raster(text, width, scale)?;
            let buffer = MemoryRenderBuffer::from_slice(&pixels, Fourcc::Abgr8888,
                (width * scale, HEIGHT * scale), scale, Transform::Normal, None);
            *entry = Some(Label { text: text.to_owned(), width, scale, buffer });
        }
        entry.as_ref().map(|label| f(&label.buffer))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bundled_font_rasterizes_hangul_and_latin_at_hidpi() {
        let font = font().unwrap();
        assert_ne!(font.lookup_glyph_index('가'), 0);
        assert_ne!(font.lookup_glyph_index('A'), 0);
        for scale in [1, 2, 4] {
            let pixels = raster("Blender 캐릭터", 160, scale).unwrap();
            assert_eq!(pixels.len(), (160 * HEIGHT * scale * scale * 4) as usize);
            assert!(pixels.chunks_exact(4).any(|p| p[3] > 0));
            assert!(pixels.chunks_exact(4).all(|p| p[0] == p[3] && p[1] == p[3] && p[2] == p[3]));
        }
    }

    #[test]
    fn long_title_clips_to_buffer_and_cache_is_bounded() {
        let pixels = raster(&"가A".repeat(160), 16, 4).unwrap();
        assert_eq!(pixels.len(), (16 * HEIGHT * 16 * 4) as usize);
        let labels = Labels::default();
        assert!(labels.with_buffer(0, "A", 160, 1, |_| ()).is_some());
        assert!(labels.with_buffer(11, "A", 160, 1, |_| ()).is_none());
        assert!(labels.with_buffer(0, "B", 160, 1, |_| ()).is_some());
        assert!(labels.with_buffer(0, "B", 8, 1, |_| ()).is_none());
    }
}
