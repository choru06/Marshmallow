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
struct Glyphs {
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

// Clip once per glyph, then traverse contiguous source/destination rows.
// The target is initially zero and every write maintains white premultiplied
// RGBA, so a sample that cannot increase alpha cannot change any channel.
fn blend_coverage(pixels: &mut [u8], (w, h): (i32, i32), (left, top): (i32, i32),
                  (bw, bh): (usize, usize), bitmap: &[u8]) {
    let x0 = (-i64::from(left)).max(0) as usize;
    let x1 = bw.min((i64::from(w) - i64::from(left)).max(0) as usize);
    let y0 = (-i64::from(top)).max(0) as usize;
    let y1 = bh.min((i64::from(h) - i64::from(top)).max(0) as usize);
    if x0 >= x1 || y0 >= y1 { return; }
    let dx = (i64::from(left) + x0 as i64) as usize;
    let count = x1 - x0;
    for y in y0..y1 {
        let dy = (i64::from(top) + y as i64) as usize;
        let src = y * bw + x0;
        let dst = (dy * w as usize + dx) * 4;
        let row = &mut pixels[dst..dst + count * 4];
        for (&alpha, rgba) in bitmap[src..src + count].iter().zip(row.chunks_exact_mut(4)) {
            if alpha > rgba[3] {
                rgba.fill(alpha);
            }
        }
    }
}

fn raster_cached(text: &str, width: i32, scale: i32, cache: &mut Glyphs) -> Option<Vec<u8>> {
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
            blend_coverage(&mut pixels, (w, h), (left, top),
                (metrics.width, metrics.height), bitmap);
        });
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
        if !entry.as_ref().is_some_and(|label| label.text == text && label.width == width && label.scale == scale) {
            let pixels = raster_cached(text, width, scale, &mut self.glyphs.borrow_mut())?;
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

    fn reference_coverage(pixels: &mut [u8], (w,h):(i32,i32), (left,top):(i32,i32),
                          (bw,bh):(usize,usize), bitmap:&[u8]) {
        for y in 0..bh {
            for x in 0..bw {
                let (dx,dy)=(i64::from(left)+x as i64,i64::from(top)+y as i64);
                if dx<0 || dy<0 || dx>=i64::from(w) || dy>=i64::from(h) {continue;}
                let i=(dy as usize*w as usize+dx as usize)*4;
                let a=pixels[i+3].max(bitmap[y*bw+x]);
                pixels[i..i+4].fill(a);
            }
        }
    }

    #[test]
    fn clipped_glyph_rows_preserve_union_coverage_at_every_boundary() {
        let mut seed=278192u32;
        let mut next=||{seed=seed.wrapping_mul(1664525).wrapping_add(1013904223);seed};
        for _ in 0..1200 {
            let w=1+(next()%160) as i32;
            let h=1+(next()%88) as i32;
            let mut expected=vec![0;(w*h*4) as usize];
            let mut actual=expected.clone();
            for _ in 0..8 {
                let bw=(next()%65) as usize;
                let bh=(next()%65) as usize;
                let left=(next()%(w as u32+97)) as i32-64;
                let top=(next()%(h as u32+97)) as i32-64;
                let bitmap=(0..bw*bh).map(|_| {
                    let value=next();
                    if value%5<2 {0} else {(value>>16) as u8}
                }).collect::<Vec<_>>();
                reference_coverage(&mut expected,(w,h),(left,top),(bw,bh),&bitmap);
                blend_coverage(&mut actual,(w,h),(left,top),(bw,bh),&bitmap);
                assert_eq!(actual,expected);
            }
            for origin in [(i32::MIN,0),(i32::MAX,0),(0,i32::MIN),(0,i32::MAX)] {
                blend_coverage(&mut actual,(w,h),origin,(2,2),&[255;4]);
                assert_eq!(actual,expected);
            }
        }
    }

    #[test]
    #[ignore = "manual release-mode glyph blending benchmark"]
    fn benchmark_clipped_glyph_rows() {
        use std::{hint::black_box,time::Instant};
        let bitmap:Vec<u8>=(0..60*72).map(|i|if i%5<2 {0} else {(i*17) as u8}).collect();
        let run=|reference:bool| {
            let begin=Instant::now();
            let mut pixels=vec![0;320*4*22*4*4];
            for _ in 0..30 {
                pixels.fill(0);
                for index in 0..32 {
                    let origin=(index*40-12,8);
                    if reference {
                        reference_coverage(&mut pixels,(1280,88),origin,(60,72),&bitmap);
                    } else {
                        blend_coverage(&mut pixels,(1280,88),origin,(60,72),&bitmap);
                    }
                }
                black_box(&pixels);
            }
            begin.elapsed()
        };
        for _ in 0..3 {black_box(run(true));black_box(run(false));}
        let mut old=Vec::new();let mut new=Vec::new();
        for i in 0..15 {
            if i%2==0 {old.push(run(true));new.push(run(false));}
            else {new.push(run(false));old.push(run(true));}
        }
        old.sort_unstable();new.sort_unstable();
        eprintln!("960 glyph blends/sample: old p50={:?} p95={:?}, new p50={:?} p95={:?}",old[7],old[14],new[7],new[14]);
    }
}
