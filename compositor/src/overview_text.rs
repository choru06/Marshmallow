// SPDX-License-Identifier: GPL-3.0-or-later
//! Bounded, cached compositor-owned text. NanumSquareRound is already shipped
//! by Marshmallow; its license is beside the original font in data/kwin/tabbox.
//! Simple codepoint layout: no IME, bidi shaping or complex-script shaping.

use std::{cell::RefCell, collections::{HashMap, VecDeque}, sync::OnceLock};

use fontdue::{Font, FontSettings, Metrics};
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

// One fixed bundled font: glyph coverage depends only on the character and
// integer raster scale, not the label, position or renderer. Keep a bounded
// FIFO rather than an unbounded title-dependent cache.
const MAX_GLYPHS: usize = 512;
const MAX_GLYPH_BYTES: usize = 2 * 1024 * 1024;

#[derive(Default)]
pub(crate) struct Glyphs {
    entries: HashMap<(char, i32), (Metrics, Vec<u8>)>,
    order: VecDeque<(char, i32)>,
    bytes: usize,
    #[cfg(test)]
    misses: usize,
}

impl Glyphs {
    fn with_glyph<T>(&mut self, font: &Font, ch: char, scale: i32,
                     f: impl FnOnce(&Metrics, &[u8]) -> T) -> T {
        let key = (ch, scale);
        if let Some((metrics, bitmap)) = self.entries.get(&key) {
            return f(metrics, bitmap);
        }
        #[cfg(test)]
        { self.misses += 1; }
        let (metrics, bitmap) = font.rasterize(ch, 15.0 * scale as f32);
        if bitmap.len() > MAX_GLYPH_BYTES {
            return f(&metrics, &bitmap);
        }
        while self.entries.len() >= MAX_GLYPHS || self.bytes + bitmap.len() > MAX_GLYPH_BYTES {
            let oldest = self.order.pop_front().expect("nonempty glyph cache");
            let (_, removed) = self.entries.remove(&oldest).expect("queued glyph");
            self.bytes -= removed.len();
        }
        let result = f(&metrics, &bitmap);
        self.bytes += bitmap.len();
        self.entries.insert(key, (metrics, bitmap));
        self.order.push_back(key);
        result
    }
}

// Clip a glyph once, then blend only intersecting row slices. The destination
// is initially transparent and every prior write has equal RGBA components.
// A coverage that does not exceed the existing alpha cannot change any byte.
fn blend_glyph(pixels: &mut [u8], w: i32, h: i32, left: i32, top: i32,
               glyph_width: usize, glyph_height: usize, bitmap: &[u8]) {
    // Fontdue metrics describe the bounded bitmap of our bundled font.
    // Widen coordinate arithmetic so offscreen bearings cannot wrap.
    let (left, top) = (i64::from(left), i64::from(top));
    let (gw, gh) = (glyph_width as i64, glyph_height as i64);
    let x0 = 0.max(-left);
    let y0 = 0.max(-top);
    let x1 = gw.min(i64::from(w) - left);
    let y1 = gh.min(i64::from(h) - top);
    if x0 >= x1 || y0 >= y1 { return; }
    let count = (x1 - x0) as usize;
    for y in y0..y1 {
        let source = y as usize * glyph_width + x0 as usize;
        let destination = ((top + y) as usize * w as usize + (left + x0) as usize) * 4;
        let coverage = &bitmap[source..source + count];
        let row = &mut pixels[destination..destination + count * 4];
        for (pixel, &alpha) in row.chunks_exact_mut(4).zip(coverage) {
            if alpha > pixel[3] { pixel.fill(alpha); }
        }
    }
}

fn raster_cached(text: &str, width: i32, scale: i32, cache: &mut Glyphs) -> Option<Vec<u8>> {
    raster_layout(text, width, scale, cache, false)
}

/// The existing premultiplied white coverage raster, centered for SSD titles.
/// The caller supplies the text-only clip width, excluding window controls.
pub(crate) fn centered_text_rgba(text: &str, width: i32, scale: i32, cache: &mut Glyphs) -> Option<Vec<u8>> {
    if width <= 0 || !(1..=MAX_SCALE).contains(&scale) { return None; }
    let bytes = i64::from(width) * i64::from(HEIGHT) * i64::from(scale).pow(2) * 4;
    if bytes > 8 * 1024 * 1024 { return None; }
    raster_layout(text, width, scale, cache, true)
}


/// Logical advance width of `text` at the compositor HUD text size, using the
/// same codepoint fallback and 192-character bound as the rasterizer.
pub(crate) fn measure_text(text: &str) -> Option<f32> {
    let font = font()?;
    Some(text.chars().take(192).map(|ch| {
        let ch = if font.lookup_glyph_index(ch) == 0 { '?' } else { ch };
        font.metrics(ch, 15.0).advance_width
    }).sum())
}
/// One glyph rasterized at `px` pixels and centered in a `size`x`size` square
/// of premultiplied white coverage (all four channels carry the coverage).
pub(crate) fn monogram_rgba(ch: char, px: f32, size: i32) -> Option<Vec<u8>> {
    if !(1..=512).contains(&size) || !(4.0..=256.0).contains(&px) { return None; }
    let font = font()?;
    let ch = if font.lookup_glyph_index(ch) == 0 { '?' } else { ch };
    let (metrics, bitmap) = font.rasterize(ch, px);
    let mut pixels = vec![0u8; (size * size * 4) as usize];
    let left = ((size as f32 - metrics.width as f32) * 0.5).round() as i32;
    // Center the glyph's ink box vertically in the square.
    let top = ((size as f32 - metrics.height as f32) * 0.5).round() as i32;
    blend_glyph(&mut pixels, size, size, left, top, metrics.width, metrics.height, &bitmap);
    Some(pixels)
}

fn raster_layout(text: &str, width: i32, scale: i32, cache: &mut Glyphs, centered: bool) -> Option<Vec<u8>> {
    let font = font()?;
    let (w, h) = (width * scale, HEIGHT * scale);
    let mut pixels = vec![0u8; (w * h * 4) as usize];
    let px = 15.0 * scale as f32;
    let baseline = 16 * scale;
    let mut pen = 3.0 * scale as f32;
    let end = (w - 3 * scale) as f32;
    // Measure advances once, reserving room for an ellipsis on overflow.
    let mut characters = text.chars();
    let chars: Vec<_> = characters.by_ref().take(192).map(|ch| {
        let ch = if font.lookup_glyph_index(ch) == 0 { '?' } else { ch };
        (ch, font.metrics(ch, px).advance_width)
    }).collect();
    let dots = if font.lookup_glyph_index('…') != 0 { '…' } else { '.' };
    let dots_width = font.metrics(dots, px).advance_width;
    let truncate = pen + chars.iter().map(|(_, width)| *width).sum::<f32>() > end
        || (centered && characters.next().is_some());
    let mut glyphs = Vec::new();
    for (ch, advance) in chars {
        if pen + advance > end - if truncate { dots_width } else { 0.0 } { break; }
        glyphs.push((ch, pen));
        pen += advance;
    }
    if truncate && pen + dots_width <= end {
        glyphs.push((dots, pen));
        pen += dots_width;
    }
    let shift = if centered { ((end - pen) * 0.5).max(0.0) } else { 0.0 };
    for (ch, x) in glyphs {
        cache.with_glyph(font, ch, scale, |metrics, bitmap| {
            let left = (x + shift).round() as i32 + metrics.xmin;
            let top = baseline - metrics.ymin - metrics.height as i32;
            blend_glyph(&mut pixels, w, h, left, top, metrics.width, metrics.height, bitmap);
        });
    }
    Some(pixels)
}

// Keep the original per-slot RGBA ceiling even when two outputs share a title.
const MAX_SLOT_BYTES: usize = (MAX_WIDTH * HEIGHT * MAX_SCALE * MAX_SCALE * 4) as usize;

struct LabelRaster {
    width: i32,
    scale: i32,
    buffer: MemoryRenderBuffer,
}

impl LabelRaster {
    fn byte_len(&self) -> usize {
        (self.width * HEIGHT * self.scale * self.scale * 4) as usize
    }
}

struct Label {
    text: Box<str>,
    current: LabelRaster,
    previous: Option<Box<LabelRaster>>,
}

/// Six card labels plus query, result count, empty message, clear button and page number.
#[derive(Default)]
pub struct Labels {
    slots: RefCell<[Option<Label>; 11]>,
    glyphs: RefCell<Glyphs>,
}

impl Labels {
    pub fn with_buffer<T>(&self, slot: usize, text: &str, width: i32, scale: i32,
        f: impl FnOnce(&MemoryRenderBuffer) -> T) -> Option<T> {
        let width = width.min(MAX_WIDTH);
        let scale = scale.clamp(1, MAX_SCALE);
        if width < 16 { return None; }
        let mut slots = self.slots.borrow_mut();
        let entry = slots.get_mut(slot)?;
        if let Some(label) = entry.as_mut().filter(|label| label.text.as_ref() == text) {
            let matches = |raster: &LabelRaster| raster.width == width && raster.scale == scale;
            if matches(&label.current) {
                return Some(f(&label.current.buffer));
            }
            if let Some(previous) = label.previous.as_deref_mut() {
                if matches(previous) {
                    std::mem::swap(&mut label.current, previous);
                    return Some(f(&label.current.buffer));
                }
            }
        }
        let pixels = raster_cached(text, width, scale, &mut self.glyphs.borrow_mut())?;
        // Drop stale variants before copying the new raster into Smithay.
        let (text, previous) = match entry.take() {
            Some(label) if label.text.as_ref() == text => {
                let fits = label.current.byte_len() + pixels.len() <= MAX_SLOT_BYTES;
                (label.text, fits.then(|| Box::new(label.current)))
            }
            _ => (Box::<str>::from(text), None),
        };
        let buffer = MemoryRenderBuffer::from_slice(&pixels, Fourcc::Abgr8888,
            (width * scale, HEIGHT * scale), scale, Transform::Normal, None);
        let label = entry.insert(Label { text, current: LabelRaster { width, scale, buffer }, previous });
        Some(f(&label.current.buffer))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use super::blend_glyph as blit_coverage;
    use smithay::backend::renderer::{
        element::{memory::MemoryRenderBufferRenderElement, Element, Id, Kind},
        pixman::PixmanRenderer,
    };

    fn label_id(renderer: &mut PixmanRenderer, labels: &Labels, slot: usize,
                text: &str, width: i32, scale: i32) -> Id {
        labels.with_buffer(slot, text, width, scale, |buffer| {
            MemoryRenderBufferRenderElement::from_buffer(renderer, (0.0, 0.0), buffer,
                None, None, None, Kind::Unspecified).unwrap().id().clone()
        }).unwrap()
    }

    #[test]
    fn alternating_outputs_reuse_label_ids_without_aliasing_slots_or_text() {
        let mut renderer = PixmanRenderer::new().unwrap();
        let labels = Labels::default();
        let mut id = |slot, text: &str, width, scale| label_id(&mut renderer, &labels, slot, text, width, scale);
        let first = id(0, "제목", 180, 2);
        let second = id(0, "제목", 240, 2);
        assert_ne!(first, second);
        assert_eq!(first, id(0, "제목", 180, 2));
        assert_ne!(first, id(1, "제목", 180, 2));
        let low_dpi = id(0, "제목", 180, 1);
        assert_ne!(low_dpi, first);
        assert_eq!(first, id(0, "제목", 180, 2));
        assert_ne!(second, id(0, "제목", 240, 2), "only the two most recent variants fit");
        assert_ne!(first, id(0, "다른 제목", 180, 2));
    }

    #[test]
    fn label_variants_share_the_original_one_raster_byte_limit() {
        let mut renderer = PixmanRenderer::new().unwrap();
        let labels = Labels::default();
        let mut id = |width, scale| label_id(&mut renderer, &labels, 10, "A", width, scale);
        // At 4x, 479 + 481 logical pixels exactly fill the former 960px slot.
        let first = id(479, 4);
        id(481, 4);
        assert_eq!(first, id(479, 4));
        id(482, 4);
        assert_ne!(first, id(479, 4), "one extra column must evict the previous raster");
        let mixed = id(900, 4);
        id(240, 2);
        assert_eq!(mixed, id(900, 4), "a 240px label at 2x costs 60 columns at 4x");
        id(241, 2);
        assert_ne!(mixed, id(900, 4));
        let full = id(960, 4);
        assert_eq!(full, id(i32::MAX, i32::MAX));
        id(16, 1);
        assert_ne!(full, id(960, 4), "even a 1x label cannot coexist with a full slot");
    }

    #[test]
    fn centered_title_uses_shared_glyphs_and_reserves_ellipsis_for_overflow() {
        let mut glyphs = Glyphs::default();
        let pixels = centered_text_rgba("Marshmallow", 256, 1, &mut glyphs).unwrap();
        let xs: Vec<_> = pixels.chunks_exact(4).enumerate()
            .filter_map(|(i, p)| (p[3] > 0).then_some((i % 256) as i32)).collect();
        assert!(!xs.is_empty());
        assert!((xs.iter().min().unwrap() + xs.iter().max().unwrap() - 255).abs() <= 5);
        let misses = glyphs.misses;
        centered_text_rgba("Marshmallow", 300, 1, &mut glyphs).unwrap();
        assert_eq!(glyphs.misses, misses, "SSD shares coverage when its width changes");
        let short = centered_text_rgba(&"A".repeat(192), 3200, 1, &mut glyphs).unwrap();
        let long = centered_text_rgba(&"A".repeat(193), 3200, 1, &mut glyphs).unwrap();
        assert_ne!(short, long, "bounded titles still mark omitted characters with ellipsis");
    }

    #[test]
    fn centered_text_supports_wide_ssd_buffers_but_bounds_physical_allocation() {
        let pixels = centered_text_rgba("Wide display", 20_000, 1, &mut Glyphs::default()).unwrap();
        assert!(pixels.chunks_exact(4).any(|pixel| pixel[3] > 0));
        assert!(centered_text_rgba("Too large", i32::MAX, 4, &mut Glyphs::default()).is_none());
        assert!(centered_text_rgba("Too large", 65_536, 4, &mut Glyphs::default()).is_none());
    }

    // Pre-change implementation, retained as an independent pixel reference.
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

    #[test]
    fn shared_glyph_cache_is_pixel_exact_across_titles_widths_and_scales() {
        let mut cache = Glyphs::default();
        let titles = ["Blender 캐릭터", "Blender 배경", "Blender 캐릭터 002",
                      "A\u{301}AA 가각간", "제목 없는 창", "😀 missing glyph", "",
                      "검색", "검색어", "검색어가 길어질 때"];
        for scale in 1..=4 {
            for width in [16, 32, 160, 960] {
                for title in titles {
                    assert_eq!(raster_cached(title,width,scale,&mut cache),raster(title,width,scale),
                               "{title} {width} {scale}");
                }
            }
        }
        let mut cache=Glyphs::default();
        let labels=Labels::default();
        let title="Blender 캐릭터";
        let _=raster_cached(title,320,2,&mut cache).unwrap();
        let misses=cache.misses;
        assert!(misses>0);
        assert_eq!(raster_cached(title,640,2,&mut cache),raster(title,640,2));
        assert_eq!(cache.misses,misses,"width changes must not rerasterize glyphs");
        labels.with_buffer(0,title,320,2,|_|()).unwrap();
        let before=labels.glyphs.borrow().misses;
        labels.with_buffer(1,title,320,2,|_|()).unwrap();
        assert_eq!(labels.glyphs.borrow().misses,before,"slots share glyphs");
        labels.with_buffer(1,title,320,3,|_|()).unwrap();
        assert!(labels.glyphs.borrow().misses>before,"different scale must be distinct");
    }

    #[test]
    fn glyph_eviction_is_bounded_and_preserves_raster() {
        let font=font().unwrap();
        let mut cache=Glyphs::default();
        // Force churn across supported and unsupported characters, at all
        // scales. Cache bytes count actual coverage buffers, not label pixels.
        for scale in 1..=4 {
            for n in 0xac00..0xaf00 {
                let ch=char::from_u32(n).unwrap();
                cache.with_glyph(font,ch,scale,|metrics,bitmap| {
                    assert_eq!(metrics.width*metrics.height,bitmap.len());
                });
                assert!(cache.bytes<=MAX_GLYPH_BYTES && cache.entries.len()<=MAX_GLYPHS);
                assert_eq!(cache.entries.len(),cache.order.len());
            }
        }
        assert!(cache.misses>MAX_GLYPHS);
        assert_eq!(cache.bytes,cache.entries.values().map(|(_,b)|b.len()).sum::<usize>());
        assert_eq!(raster_cached("Blender 한글",160,4,&mut cache),raster("Blender 한글",160,4));
    }

    #[test]
    #[ignore = "comparative CPU timing; cargo test --release compare_overview_glyph_cost -- --ignored --nocapture"]
    fn compare_overview_glyph_cost() {
        use std::{hint::black_box,time::Instant};
        let titles:Vec<_>=(0..120).map(|i|format!("Blender 캐릭터 장면 {i:03}")).collect();
        let mut times=[Vec::new(),Vec::new()];
        for round in 0..8 {
            for index in if round%2==0 {[0,1]} else {[1,0]} {
                let mut cache=Glyphs::default();
                let start=Instant::now();
                for title in &titles {
                    black_box(if index==0 {raster(title,320,2)}
                        else {raster_cached(title,320,2,&mut cache)});
                }
                if round>0 {times[index].push(start.elapsed().as_secs_f64()*1000.0);}
                if index==1 {println!("candidate distinct rasterizations={}",cache.misses);}
            }
        }
        let mut sorted=times.clone();
        for sample in &mut sorted {sample.sort_by(f64::total_cmp);}
        println!("120 changed labels: baseline_ms={:?}, candidate_ms={:?}, median_ms={:.3}->{:.3}",
                 times[0],times[1],sorted[0][3],sorted[1][3]);
    }

    #[test]
    fn bundled_font_rasterizes_hangul_and_latin_at_hidpi() {
        let font = font().unwrap();
        assert_ne!(font.lookup_glyph_index('가'), 0);
        assert_ne!(font.lookup_glyph_index('A'), 0);
        for scale in [1, 2, 4] {
            let pixels = raster_cached("Blender 캐릭터", 160, scale, &mut Glyphs::default()).unwrap();
            assert_eq!(pixels.len(), (160 * HEIGHT * scale * scale * 4) as usize);
            assert!(pixels.chunks_exact(4).any(|p| p[3] > 0));
            assert!(pixels.chunks_exact(4).all(|p| p[0] == p[3] && p[1] == p[3] && p[2] == p[3]));
        }
    }

    #[test]
    fn long_title_clips_to_buffer_and_cache_is_bounded() {
        let pixels = raster_cached(&"가A".repeat(160), 16, 4, &mut Glyphs::default()).unwrap();
        assert_eq!(pixels.len(), (16 * HEIGHT * 16 * 4) as usize);
        let labels = Labels::default();
        assert!(labels.with_buffer(0, "A", 160, 1, |_| ()).is_some());
        assert!(labels.with_buffer(11, "A", 160, 1, |_| ()).is_none());
        assert!(labels.with_buffer(0, "B", 160, 1, |_| ()).is_some());
        assert!(labels.with_buffer(0, "B", 8, 1, |_| ()).is_none());
    }

    #[test]
    fn clipped_row_blend_matches_reference_for_overlapping_and_offscreen_glyphs() {
        let mut seed=0x6d2b79f5u32;
        let mut next=|| {seed=seed.wrapping_mul(1664525).wrapping_add(1013904223);seed};
        for (w,h) in [(1,1),(7,5),(32,22),(64,88)] {
            let mut old=vec![0u8;(w*h*4) as usize];
            let mut new=old.clone();
            for _ in 0..2048 {
                let gw=(next()%35) as usize;let gh=(next()%31) as usize;
                let left=(next()%100) as i32-40;let top=(next()%130) as i32-40;
                let bitmap:Vec<_>=(0..gw*gh).map(|_|(next()>>24) as u8).collect();
                for y in 0..gh {
                    for x in 0..gw {
                        let (dx,dy)=(left+x as i32,top+y as i32);
                        if dx<0||dy<0||dx>=w||dy>=h {continue;}
                        let i=((dy*w+dx)*4) as usize;
                        let a=old[i+3].max(bitmap[y*gw+x]);
                        old[i..i+4].fill(a);
                    }
                }
                blend_glyph(&mut new,w,h,left,top,gw,gh,&bitmap);
                assert_eq!(old,new,"{w}x{h} glyph {gw}x{gh} at {left},{top}");
            }
        }
        let mut pixel=[0;4];
        blend_glyph(&mut pixel,1,1,i32::MIN,i32::MAX,1,1,&[255]);
        assert_eq!(pixel,[0;4]);
    }

    fn reference_cached_blit(text: &str, width: i32, scale: i32, cache: &mut Glyphs) -> Option<Vec<u8>> {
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
            cache.with_glyph(font, ch, scale, |metrics, bitmap| {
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
            });
        }
        Some(pixels)
    }

    #[test]
    fn clipped_coverage_matches_per_pixel_reference_with_overlap() {
        let mut seed=0x92a5d77fu32;
        let mut next=|| {seed=seed.wrapping_mul(1664525).wrapping_add(1013904223);seed};
        for _ in 0..10000 {
            let (w,h)=((next()%32+1) as i32,(next()%24+1) as i32);
            let (gw,gh)=((next()%40) as usize,(next()%40) as usize);
            let (left,top)=((next()%80) as i32-40,(next()%80) as i32-40);
            let mut actual=vec![0; (w*h*4) as usize];
            for pixel in actual.chunks_exact_mut(4) {pixel.fill((next()>>24) as u8);}
            let bitmap:Vec<_>=(0..gw*gh).map(|_|(next()>>24) as u8).collect();
            let mut expected=actual.clone();
            for y in 0..gh {
                for x in 0..gw {
                    let (dx,dy)=(left+x as i32,top+y as i32);
                    if dx<0||dy<0||dx>=w||dy>=h {continue;}
                    let i=((dy*w+dx)*4) as usize;
                    let a=expected[i+3].max(bitmap[y*gw+x]);
                    expected[i..i+4].fill(a);
                }
            }
            blit_coverage(&mut actual,w,h,left,top,gw,gh,&bitmap);
            assert_eq!(actual,expected);
        }
    }

    #[test]
    #[ignore = "manual release-mode comparison with original full raster"]
    fn compare_clipped_glyph_blit_cost() {
        use std::{hint::black_box,time::Instant};
        let titles:Vec<_>=(0..120).map(|i|format!("Blender 캐릭터 장면 {i:03}")).collect();
        // Reference and candidate use the same cached coverage, isolating
        // blitting from font rasterization and cache-miss behavior.
        let run=|old:bool| {
            let mut cache=Glyphs::default();
            for title in &titles {let _=raster_cached(title,320,4,&mut cache);}
            let start=Instant::now();
            for title in &titles {
                let _=black_box(if old {reference_cached_blit(title,320,4,&mut cache)}
                    else {raster_cached(title,320,4,&mut cache)});
            }
            start.elapsed()
        };
        for _ in 0..3 {black_box(run(true));black_box(run(false));}
        let mut a=Vec::new();let mut b=Vec::new();
        for i in 0..15 {if i%2==0 {a.push(run(true));b.push(run(false));}
            else {b.push(run(false));a.push(run(true));}}
        a.sort_unstable();b.sort_unstable();
        eprintln!("120 warm-cache labels: p50 {:?}->{:?}, p95 {:?}->{:?}",a[7],b[7],a[14],b[14]);
    }
}
