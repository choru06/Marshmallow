// SPDX-License-Identifier: GPL-3.0-or-later
//! Bounded PNG backdrop loading and damage-stable, per-output raster caches.
//! Files are sampled on first use and config reload, never on steady frames.

use std::{cell::RefCell, fs::File, io::Read, path::{Path, PathBuf}, time::SystemTime};

use rustix::fs::{open, Mode, OFlags};
use smithay::{
    backend::{allocator::Fourcc, renderer::element::memory::MemoryRenderBuffer},
    utils::{Logical, Rectangle, Size, Transform},
};

use crate::focus_ring::AppearanceConfig;

const MAX_FILE_BYTES: u64 = 32 * 1024 * 1024;
const MAX_DIMENSION: u32 = 8192;
const MAX_PIXEL_BYTES: usize = MAX_DIMENSION as usize * MAX_DIMENSION as usize * 4;

#[derive(Debug, Default, Clone, Copy, PartialEq, Eq)]
pub enum WallpaperMode {
    #[default]
    Fill,
    Fit,
    Center,
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct FileStamp {
    len: u64,
    modified: SystemTime,
}

struct Image {
    width: u32,
    height: u32,
    /// Premultiplied BGRA, as required by little-endian ARGB8888.
    pixels: Vec<u8>,
}

fn zeroed(len: usize) -> Result<Vec<u8>, &'static str> {
    let mut bytes = Vec::new();
    bytes.try_reserve_exact(len).map_err(|_| "wallpaper allocation failed")?;
    bytes.resize(len, 0);
    Ok(bytes)
}

fn load(path: &Path) -> Result<(FileStamp, Image), &'static str> {
    // Opening first and checking that descriptor avoids TOCTOU with replacement
    // files. NONBLOCK prevents a FIFO from hanging the compositor before fstat.
    let fd = open(path, OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::NONBLOCK | OFlags::CLOEXEC,
        Mode::empty()).map_err(|_| "cannot open PNG wallpaper")?;
    let file = File::from(fd);
    let metadata = file.metadata().map_err(|_| "cannot stat PNG wallpaper")?;
    if !metadata.is_file() || metadata.len() > MAX_FILE_BYTES {
        return Err("wallpaper must be a regular file of at most 32 MiB");
    }
    let stamp = FileStamp { len: metadata.len(), modified: metadata.modified().map_err(|_| "cannot read wallpaper mtime")? };
    // Bound reads even if another process grows the file after metadata().
    let mut bytes = Vec::new();
    file.take(MAX_FILE_BYTES + 1).read_to_end(&mut bytes).map_err(|_| "cannot read PNG wallpaper")?;
    if bytes.len() as u64 > MAX_FILE_BYTES { return Err("wallpaper exceeds 32 MiB"); }
    let mut decoder = png::Decoder::new(bytes.as_slice());
    decoder.set_limits(png::Limits { bytes: MAX_PIXEL_BYTES + 1024 * 1024 });
    decoder.set_transformations(png::Transformations::EXPAND | png::Transformations::STRIP_16);
    let mut reader = decoder.read_info().map_err(|_| "invalid PNG wallpaper header")?;
    let info = reader.info();
    if info.width == 0 || info.height == 0 || info.width > MAX_DIMENSION || info.height > MAX_DIMENSION {
        return Err("wallpaper dimensions must be 1..=8192");
    }
    if reader.output_buffer_size() > MAX_PIXEL_BYTES { return Err("decoded wallpaper is too large"); }
    let mut decoded = zeroed(reader.output_buffer_size())?;
    let frame = reader.next_frame(&mut decoded).map_err(|_| "invalid PNG wallpaper pixels")?;
    let channels = match frame.color_type {
        png::ColorType::Rgba => 4,
        png::ColorType::Rgb => 3,
        png::ColorType::GrayscaleAlpha => 2,
        png::ColorType::Grayscale => 1,
        png::ColorType::Indexed => return Err("PNG palette was not expanded"),
    };
    let mut pixels = zeroed(frame.width as usize * frame.height as usize * 4)?;
    for (src, dst) in decoded[..frame.buffer_size()].chunks_exact(channels).zip(pixels.chunks_exact_mut(4)) {
        let (r, g, b, a) = match channels {
            4 => (src[0], src[1], src[2], src[3]),
            3 => (src[0], src[1], src[2], 255),
            2 => (src[0], src[0], src[0], src[1]),
            _ => (src[0], src[0], src[0], 255),
        };
        let premultiply = |c| ((u16::from(c) * u16::from(a) + 127) / 255) as u8;
        dst.copy_from_slice(&[premultiply(b), premultiply(g), premultiply(r), a]);
    }
    Ok((stamp, Image { width: frame.width, height: frame.height, pixels }))
}

#[cfg(test)]
fn raster(image: &Image, size: Size<i32, Logical>, mode: WallpaperMode, background: [f32; 4])
    -> Result<Vec<u8>, &'static str>
{
    raster_with_border(image, size, mode, background, 0)
}

fn raster_with_border(image: &Image, size: Size<i32, Logical>, mode: WallpaperMode, background: [f32; 4], border: usize)
    -> Result<Vec<u8>, &'static str>
{
    if size.w <= 0 || size.h <= 0 || size.w > MAX_DIMENSION as i32 || size.h > MAX_DIMENSION as i32 {
        return Err("wallpaper output dimensions must be 1..=8192");
    }
    let stride = size.w as usize + border * 2;
    let mut pixels = zeroed(stride * (size.h as usize + border * 2) * 4)?;
    let bg = [background[2], background[1], background[0]].map(|c| (c.clamp(0.0, 1.0) * 255.0).round() as u8);
    let sx = f64::from(size.w) / f64::from(image.width);
    let sy = f64::from(size.h) / f64::from(image.height);
    let scale = match mode { WallpaperMode::Fill => sx.max(sy), WallpaperMode::Fit => sx.min(sy), WallpaperMode::Center => 1.0 };
    let mut dx = (f64::from(size.w) - f64::from(image.width) * scale) / 2.0;
    let mut dy = (f64::from(size.h) - f64::from(image.height) * scale) / 2.0;
    if mode == WallpaperMode::Center { dx = dx.floor(); dy = dy.floor(); }
    // Nearest-neighbour samples at pixel centres, without a temporary scaled
    // image. Cover cropping and contain padding use the same inverse mapping.
    for (index, dst) in pixels.chunks_exact_mut(4).enumerate() {
        let x = (index % stride).saturating_sub(border).min(size.w as usize - 1) as f64;
        let y = (index / stride).saturating_sub(border).min(size.h as usize - 1) as f64;
        let src_x = ((x + 0.5 - dx) / scale).floor();
        let src_y = ((y + 0.5 - dy) / scale).floor();
        dst.copy_from_slice(&[bg[0], bg[1], bg[2], 255]);
        if src_x >= 0.0 && src_y >= 0.0 && src_x < f64::from(image.width) && src_y < f64::from(image.height) {
            let offset = (src_y as usize * image.width as usize + src_x as usize) * 4;
            let src = &image.pixels[offset..offset + 4];
            for channel in 0..3 {
                dst[channel] = (u16::from(src[channel]) + (u16::from(bg[channel]) * (255 - u16::from(src[3])) + 127) / 255).min(255) as u8;
            }
        }
    }
    Ok(pixels)
}

#[derive(PartialEq, Eq)]
struct Key {
    path: PathBuf,
    stamp: FileStamp,
    size: Size<i32, Logical>,
    mode: WallpaperMode,
    background: [u32; 4],
}

struct Cached {
    key: Key,
    buffer: MemoryRenderBuffer,
}

#[derive(Default)]
struct Cache {
    source: Option<(PathBuf, Option<(FileStamp, Image)>)>,
    outputs: Vec<Cached>,
}

#[derive(Default)]
pub struct WallpaperPaint {
    cache: RefCell<Cache>,
}

impl WallpaperPaint {
    /// Recheck file metadata/content on reload, including when its path did
    /// not change. Render buffers survive when the complete key is unchanged.
    pub fn reload(&self) { self.cache.borrow_mut().source = None; }

    pub fn with_buffer<T>(&self, config: &AppearanceConfig, size: Size<i32, Logical>,
        f: impl FnOnce(&MemoryRenderBuffer) -> T) -> Option<T>
    {
        let path = config.wallpaper.as_ref()?;
        let mut cache = self.cache.borrow_mut();
        if cache.source.as_ref().map(|(previous, _)| previous) != Some(path) {
            let source = match load(path) {
                Ok(source) => Some(source),
                Err(reason) => {
                    // Static, bounded diagnostic, once per path/reload attempt.
                    tracing::warn!("{reason}; using solid background");
                    None
                }
            };
            cache.outputs.retain(|entry| source.as_ref().is_some_and(|(stamp, _)|
                entry.key.path == *path && entry.key.stamp == *stamp
                    && entry.key.mode == config.wallpaper_mode
                    && entry.key.background == config.background_color.map(f32::to_bits)));
            cache.source = Some((path.clone(), source));
        }
        let (_, source) = cache.source.as_ref()?;
        let (stamp, image) = source.as_ref()?;
        let key = Key { path: path.clone(), stamp: stamp.clone(), size, mode: config.wallpaper_mode,
            background: config.background_color.map(f32::to_bits) };
        let index = if let Some(index) = cache.outputs.iter().position(|entry| entry.key == key) {
            index
        } else {
            // Replicate one texel beyond the source crop. Pixman/GLES linear
            // filtering at fractional scales must never sample transparent
            // pixels outside this opaque desktop texture.
            let pixels = raster_with_border(image, size, key.mode, config.background_color, 1).ok()?;
            let buffer = MemoryRenderBuffer::from_slice(&pixels, Fourcc::Argb8888,
                (size.w + 2, size.h + 2), 1, Transform::Normal,
                Some(vec![Rectangle::from_size((size.w + 2, size.h + 2).into())]));
            cache.outputs.push(Cached { key, buffer });
            cache.outputs.len() - 1
        };
        Some(f(&cache.outputs[index].buffer))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicU32, Ordering};
    use smithay::backend::renderer::element::{memory::MemoryRenderBufferRenderElement, Element, Kind};

    static NEXT: AtomicU32 = AtomicU32::new(0);

    struct Fixture(PathBuf);
    impl Fixture {
        fn new() -> Self {
            let path = std::env::temp_dir().join(format!("mm-wallpaper-unit-{}-{}", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed)));
            std::fs::create_dir(&path).unwrap();
            Self(path)
        }

        fn png(&self, color: png::ColorType, depth: png::BitDepth, size: (u32, u32), pixels: &[u8]) -> PathBuf {
            let path = self.0.join("wallpaper.png");
            let mut encoder = png::Encoder::new(File::create(&path).unwrap(), size.0, size.1);
            encoder.set_color(color);
            encoder.set_depth(depth);
            encoder.write_header().unwrap().write_image_data(pixels).unwrap();
            path
        }
    }
    impl Drop for Fixture { fn drop(&mut self) { let _ = std::fs::remove_dir_all(&self.0); } }

    #[test]
    fn real_png_converts_rgb_rgba_gray_and_sixteen_bit_to_premultiplied_bgra() {
        let fixture = Fixture::new();
        for (color, depth, bytes, expected) in [
            (png::ColorType::Rgb, png::BitDepth::Eight, vec![16, 185, 129], [129, 185, 16, 255]),
            (png::ColorType::Rgba, png::BitDepth::Eight, vec![100, 200, 40, 128], [20, 100, 50, 128]),
            (png::ColorType::Grayscale, png::BitDepth::Eight, vec![42], [42, 42, 42, 255]),
            (png::ColorType::GrayscaleAlpha, png::BitDepth::Eight, vec![100, 128], [50, 50, 50, 128]),
            (png::ColorType::Grayscale, png::BitDepth::Sixteen, vec![0x42, 0x99], [0x42, 0x42, 0x42, 255]),
        ] {
            let path = fixture.png(color, depth, (1, 1), &bytes);
            assert_eq!(load(&path).unwrap().1.pixels, expected);
        }
    }

    #[test]
    fn indexed_png_expands_palette_and_transparency() {
        let fixture = Fixture::new();
        let path = fixture.0.join("palette.png");
        let mut encoder = png::Encoder::new(File::create(&path).unwrap(), 2, 1);
        encoder.set_color(png::ColorType::Indexed);
        encoder.set_depth(png::BitDepth::One);
        encoder.set_palette(vec![255, 0, 0, 0, 255, 0]);
        encoder.set_trns(vec![255, 128]);
        encoder.write_header().unwrap().write_image_data(&[0b0100_0000]).unwrap();
        assert_eq!(load(&path).unwrap().1.pixels, [0, 0, 255, 255, 0, 128, 0, 128]);
    }

    #[test]
    fn fill_crops_fit_pads_and_center_preserves_one_to_one_pixels() {
        let fixture = Fixture::new();
        let path = fixture.png(png::ColorType::Rgb, png::BitDepth::Eight, (4, 2),
            &[255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 255].repeat(2));
        let image = load(&path).unwrap().1;
        let bg = [0.0, 0.0, 0.0, 1.0];
        let green = [0, 255, 0, 255];
        let blue = [255, 0, 0, 255];
        let fill = raster(&image, (2, 2).into(), WallpaperMode::Fill, bg).unwrap();
        assert_eq!(fill, [green, blue, green, blue].concat());
        let fit = raster(&image, (4, 4).into(), WallpaperMode::Fit, bg).unwrap();
        assert_eq!(&fit[..16], &[0, 0, 0, 255].repeat(4));
        assert_eq!(&fit[16..32], &image.pixels[..16]);
        assert_eq!(&fit[48..], &[0, 0, 0, 255].repeat(4));
        let center = raster(&image, (6, 4).into(), WallpaperMode::Center, bg).unwrap();
        assert_eq!(&center[28..44], &image.pixels[..16]);
        assert_eq!(raster(&image, (2, 2).into(), WallpaperMode::Center, bg).unwrap(), fill);
        let scaled = raster(&image, (8, 4).into(), WallpaperMode::Fill, bg).unwrap();
        assert_eq!(&scaled[..8], &[0, 0, 255, 255].repeat(2));
    }

    #[test]
    fn alpha_composites_over_background_and_invalid_output_is_rejected() {
        let image = Image { width: 1, height: 1, pixels: vec![0, 0, 128, 128] };
        assert_eq!(raster(&image, (1, 1).into(), WallpaperMode::Fill, [0.0, 0.0, 1.0, 1.0]).unwrap(), [127, 0, 128, 255]);
        assert!(raster(&image, (0, 1).into(), WallpaperMode::Fill, [0.0; 4]).is_err());
        assert!(raster(&image, (8193, 1).into(), WallpaperMode::Fill, [0.0; 4]).is_err());
    }

    #[test]
    fn missing_invalid_oversized_and_nonregular_files_fall_back() {
        let fixture = Fixture::new();
        let paint = WallpaperPaint::default();
        let mut config = AppearanceConfig { wallpaper: Some(fixture.0.join("missing.png")), ..Default::default() };
        assert!(paint.with_buffer(&config, (16, 16).into(), |_| ()).is_none());
        let path = fixture.0.join("invalid.png");
        std::fs::write(&path, b"not a PNG").unwrap();
        config.wallpaper = Some(path.clone());
        assert!(paint.with_buffer(&config, (16, 16).into(), |_| ()).is_none());
        File::create(&path).unwrap().set_len(MAX_FILE_BYTES + 1).unwrap();
        assert!(load(&path).is_err());
        let mut encoder = png::Encoder::new(File::create(&path).unwrap(), 8193, 1);
        encoder.set_color(png::ColorType::Rgb);
        encoder.write_header().unwrap().finish().unwrap();
        assert!(load(&path).is_err());
        assert!(load(&fixture.0).is_err());
        let target = fixture.png(png::ColorType::Rgb, png::BitDepth::Eight, (1, 1), &[1, 2, 3]);
        let link = fixture.0.join("symlink.png");
        std::os::unix::fs::symlink(target, &link).unwrap();
        assert!(load(&link).is_err());
        let fifo = fixture.0.join("fifo.png");
        rustix::fs::mkfifoat(rustix::fs::CWD, &fifo, Mode::RUSR | Mode::WUSR).unwrap();
        assert!(load(&fifo).is_err());
    }

    #[test]
    fn cache_keeps_render_identity_without_disk_reads_and_reloads_changed_files() {
        let fixture = Fixture::new();
        let path = fixture.png(png::ColorType::Rgb, png::BitDepth::Eight, (1, 1), &[16, 185, 129]);
        let mut config = AppearanceConfig { wallpaper: Some(path.clone()), ..Default::default() };
        let paint = WallpaperPaint::default();
        let (mut backend, _) = crate::backend::headless::init((16, 16), 60_000).unwrap();
        let mut identity = |config: &AppearanceConfig, size| paint.with_buffer(config, size, |buffer| {
            let element = MemoryRenderBufferRenderElement::from_buffer(backend.renderer(), (0.0, 0.0), buffer,
                None, None, None, Kind::Unspecified).unwrap();
            (element.id().clone(), element.current_commit())
        });
        let first = identity(&config, (16, 16).into()).unwrap();
        paint.reload();
        assert_eq!(identity(&config, (16, 16).into()).unwrap(), first);
        std::fs::remove_file(&path).unwrap();
        assert_eq!(identity(&config, (16, 16).into()).unwrap(), first);
        assert_ne!(identity(&config, (32, 16).into()).unwrap().0, first.0);
        config.wallpaper_mode = WallpaperMode::Center;
        assert_ne!(identity(&config, (16, 16).into()).unwrap().0, first.0);
        config.wallpaper_mode = WallpaperMode::Fill;
        config.background_color = [1.0, 0.0, 0.0, 1.0];
        assert_ne!(identity(&config, (16, 16).into()).unwrap().0, first.0);
        paint.reload();
        assert!(identity(&config, (16, 16).into()).is_none());
        fixture.png(png::ColorType::Rgba, png::BitDepth::Eight, (2, 1), &[255; 8]);
        assert!(identity(&config, (16, 16).into()).is_none(), "failed source is cached too");
        paint.reload();
        assert_ne!(identity(&config, (16, 16).into()).unwrap().0, first.0);
    }

    #[test]
    fn real_wallpaper_capture_is_replaced_by_black_during_lock() {
        use crate::render::{capture_rgba, CursorPaint, PreviewPaint, Scene, ThumbnailPaint};
        use smithay::desktop::{Space, Window};
        let fixture = Fixture::new();
        let path = fixture.png(png::ColorType::Rgb, png::BitDepth::Eight, (1, 1), &[16, 185, 129]);
        let config = AppearanceConfig { wallpaper: Some(path), ..Default::default() };
        let paint = WallpaperPaint::default();
        let ring = crate::focus_ring::FocusRingPaint::default();
        let (mut backend, output) = crate::backend::headless::init((32, 16), 60_000).unwrap();
        let mut space = Space::<Window>::default();
        space.map_output(&output, (100, -40));
        let cursor = CursorPaint::default();
        let thumbnails = ThumbnailPaint::default();
        let preview = PreviewPaint::default();
        let mut scene = Scene {
            ssd_titlebars: None, ssd_hover: None,
            output: &output, space: &space, usable: Rectangle::from_size((32, 16).into()),
            viewport_offset: 0, secondary_strips: Vec::new(), strip_settle_offsets: vec![], window_fades: Default::default(),
            close_frames: vec![], windows: vec![], fullscreen: vec![], lock: None,
            cursor: None, named_cursor: None, cursor_paint: &cursor, cursor_size: 32, cursor_theme: None,
            dnd_icon: None, previews: [None, None], switcher: None, osd: None, drop_preview: None, zoom: None, assist_cards: vec![], thumbnail_paint: &thumbnails,
            overview: None, overview_exit: None, strip_preview: None,
            focus_ring: Some((&ring, &config, None)), wallpaper: Some(&paint),
        };
        let frame = capture_rgba::<_, smithay::reexports::pixman::Image<'static, 'static>>(backend.renderer(), &scene).unwrap();
        assert!(frame.rgba.chunks_exact(4).all(|pixel| pixel == [16, 185, 129, 255]));
        // A pending lock with no surface must hide the entire desktop.
        scene.lock = Some(None);
        scene.previews[0] = Some((Rectangle::from_size((32, 16).into()), &preview));
        let locked = capture_rgba::<_, smithay::reexports::pixman::Image<'static, 'static>>(backend.renderer(), &scene).unwrap();
        assert!(locked.rgba.chunks_exact(4).all(|pixel| pixel == [0, 0, 0, 255]));
        scene.lock = None;
        scene.previews[0] = None;
        let restored = capture_rgba::<_, smithay::reexports::pixman::Image<'static, 'static>>(backend.renderer(), &scene).unwrap();
        assert_eq!(restored.rgba, frame.rgba);
        output.change_current_state(None, None, Some(smithay::output::Scale::Fractional(1.5)), None);
        let scaled = capture_rgba::<_, smithay::reexports::pixman::Image<'static, 'static>>(backend.renderer(), &scene).unwrap();
        assert!(scaled.rgba.chunks_exact(4).all(|pixel| pixel == [16, 185, 129, 255]));
        // capture_rgba uses an untransformed screenshot target. Check the
        // rotated output's scene in its transformed physical coordinates.
        output.change_current_state(None, Some(Transform::_90), None, None);
        let elements = crate::render::scene_elements(backend.renderer(), &scene);
        let geometry = elements.last().unwrap().geometry(smithay::utils::Scale::from(1.5));
        assert_eq!(geometry.loc, (0, 0).into());
        assert!(geometry.contains(smithay::utils::Point::from((15, 31))));
    }
}
