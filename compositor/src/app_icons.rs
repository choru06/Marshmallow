// SPDX-License-Identifier: GPL-3.0-or-later
//! Application icons for Overview cards and the Alt+Tab switcher, resolved
//! from the window's app ID.
//!
//! Only standard XDG data directories are consulted: `applications/<id>.desktop`
//! supplies `Icon=`, then the hicolor theme's PNG sizes and `pixmaps/` are
//! searched. The app ID is client-controlled, so it is validated as a single
//! file-name component and never used as a path. SVG-only icons are skipped
//! (no SVG decoder is bundled). Each app ID is resolved and decoded at most once
//! while it stays in a small LRU cache; misses are cached too. One cache is
//! shared by both paints, so an app shown in either is decoded only once.

use std::{
    cell::RefCell,
    collections::VecDeque,
    env,
    fs::File,
    io::Read,
    path::{Component, Path, PathBuf},
};

use rustix::fs::{open, Mode, OFlags};
use smithay::{
    backend::{allocator::Fourcc, renderer::element::memory::MemoryRenderBuffer},
    utils::Transform,
};

/// Logical edge of the square icon drawn beside a card title.
pub const ICON_SIZE: i32 = 18;
/// Largest logical edge a caller may ask for (the switcher's 48 px badge).
const MAX_EDGE: i32 = 64;
/// Resolved app IDs (hits and misses) kept at once.
const MAX_ENTRIES: usize = 32;
const MAX_DESKTOP_BYTES: u64 = 64 * 1024;
const MAX_PNG_BYTES: u64 = 2 * 1024 * 1024;
const MAX_PNG_DIMENSION: u32 = 1024;
/// Decoded sources are reduced to this edge; rasters are at most 48x4 px
/// (the switcher badge at scale 4), so larger ones are upscaled from here.
const MAX_SOURCE_EDGE: u32 = 128;
/// Preferred hicolor sizes: closest to the 18..192 px rasters first.
const HICOLOR_SIZES: [u32; 10] = [48, 64, 32, 96, 128, 256, 24, 22, 16, 512];

#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct Image {
    width: u32,
    height: u32,
    /// Premultiplied RGBA bytes (Abgr8888 on little endian).
    pixels: Vec<u8>,
}

/// `$XDG_DATA_HOME` (or `~/.local/share`) then `$XDG_DATA_DIRS`; relative
/// entries are ignored, as the base directory specification requires.
fn data_roots() -> Vec<PathBuf> {
    let home = env::var_os("HOME").filter(|value| !value.is_empty()).map(PathBuf::from);
    let mut roots = Vec::new();
    if let Some(data_home) = env::var_os("XDG_DATA_HOME").map(PathBuf::from)
        .filter(|path| path.is_absolute())
        .or_else(|| home.filter(|home| home.is_absolute()).map(|home| home.join(".local/share")))
    {
        roots.push(data_home);
    }
    let data_dirs = env::var_os("XDG_DATA_DIRS").filter(|value| !value.is_empty())
        .unwrap_or_else(|| "/usr/local/share:/usr/share".into());
    for directory in env::split_paths(&data_dirs).filter(|path| path.is_absolute()) {
        if !roots.contains(&directory) { roots.push(directory); }
    }
    roots
}

/// A single, non-hidden file-name component without separators or controls.
fn valid_name(name: &str) -> bool {
    !name.is_empty() && name.len() <= 255 && !name.starts_with('.')
        && !name.chars().any(|c| matches!(c, '/' | '\\') || c.is_control() || c.is_whitespace())
}

/// App IDs are reverse-DNS or plain names; anything else is not looked up.
fn valid_app_id(app_id: &str) -> bool {
    valid_name(app_id) && app_id.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | '_'))
}

/// Open without following a FIFO into a blocking read, then check the
/// descriptor itself: only bounded regular files are read.
fn read_bounded(path: &Path, limit: u64) -> Option<Vec<u8>> {
    let fd = open(path, OFlags::RDONLY | OFlags::NONBLOCK | OFlags::CLOEXEC, Mode::empty()).ok()?;
    let file = File::from(fd);
    let metadata = file.metadata().ok()?;
    if !metadata.is_file() || metadata.len() > limit { return None; }
    let mut bytes = Vec::new();
    file.take(limit + 1).read_to_end(&mut bytes).ok()?;
    (bytes.len() as u64 <= limit).then_some(bytes)
}

/// `Icon=` of the `[Desktop Entry]` group; localized keys are ignored.
fn desktop_icon(bytes: &[u8]) -> Option<String> {
    let text = std::str::from_utf8(bytes).ok()?;
    let mut in_entry = false;
    for line in text.lines().map(str::trim) {
        if line.is_empty() || line.starts_with('#') { continue; }
        if line.starts_with('[') {
            in_entry = line == "[Desktop Entry]";
            continue;
        }
        if !in_entry { continue; }
        if let Some((key, value)) = line.split_once('=') {
            if key.trim() == "Icon" {
                let value = value.trim();
                return (!value.is_empty()).then(|| value.to_owned());
            }
        }
    }
    None
}

/// Lexical containment: no `..`, and below one of the allowed directories.
/// Symlinks inside data directories (Flatpak exports, Nix profiles) are the
/// administrator's or user's own installation and are allowed.
fn inside(path: &Path, allowed: &[PathBuf]) -> bool {
    path.is_absolute()
        && path.components().all(|component| !matches!(component, Component::ParentDir))
        && allowed.iter().any(|root| path.starts_with(root))
}

/// Candidate PNG paths for an `Icon=` value or a bare icon name.
fn icon_candidates(roots: &[PathBuf], icon: &str) -> Vec<PathBuf> {
    let mut paths = Vec::new();
    if icon.contains('/') {
        // Absolute icon paths are honoured only inside the data directories'
        // own icon locations, never elsewhere on the file system.
        let allowed: Vec<_> = roots.iter().flat_map(|root| [root.join("icons"), root.join("pixmaps")]).collect();
        let path = PathBuf::from(icon);
        if path.extension().is_some_and(|ext| ext.eq_ignore_ascii_case("png")) && inside(&path, &allowed) {
            paths.push(path);
        }
        return paths;
    }
    // Legacy entries sometimes name the file with its extension.
    let name = [".png", ".svg", ".xpm"].iter()
        .find_map(|ext| icon.strip_suffix(ext)).unwrap_or(icon);
    if !valid_name(name) { return paths; }
    let file = format!("{name}.png");
    for size in HICOLOR_SIZES {
        for root in roots {
            paths.push(root.join("icons/hicolor").join(format!("{size}x{size}")).join("apps").join(&file));
        }
    }
    for root in roots {
        paths.push(root.join("pixmaps").join(&file));
    }
    paths
}

/// Desktop entry for the app ID (also in lower case), then the ID itself as
/// an icon name: many applications install an icon named after their ID.
pub(crate) fn icon_path(roots: &[PathBuf], app_id: &str) -> Option<PathBuf> {
    if !valid_app_id(app_id) { return None; }
    let lower = app_id.to_ascii_lowercase();
    let mut ids = vec![app_id];
    if lower != app_id { ids.push(&lower); }
    let mut names = Vec::new();
    'desktop: for id in &ids {
        for root in roots {
            let entry = root.join("applications").join(format!("{id}.desktop"));
            if let Some(icon) = read_bounded(&entry, MAX_DESKTOP_BYTES).as_deref().and_then(desktop_icon) {
                names.push(icon);
                break 'desktop;
            }
        }
    }
    names.extend(ids.iter().map(|id| (*id).to_owned()));
    names.dedup();
    names.iter().flat_map(|name| icon_candidates(roots, name))
        .find(|path| path.is_file())
}

fn decode_png(bytes: &[u8]) -> Option<Image> {
    let mut decoder = png::Decoder::new(bytes);
    let limit = MAX_PNG_DIMENSION as usize * MAX_PNG_DIMENSION as usize * 4;
    decoder.set_limits(png::Limits { bytes: limit + 1024 * 1024 });
    decoder.set_transformations(png::Transformations::EXPAND | png::Transformations::STRIP_16);
    let mut reader = decoder.read_info().ok()?;
    let info = reader.info();
    if info.width == 0 || info.height == 0 || info.width > MAX_PNG_DIMENSION || info.height > MAX_PNG_DIMENSION {
        return None;
    }
    if reader.output_buffer_size() > limit { return None; }
    let mut decoded = vec![0u8; reader.output_buffer_size()];
    let frame = reader.next_frame(&mut decoded).ok()?;
    let channels = match frame.color_type {
        png::ColorType::Rgba => 4,
        png::ColorType::Rgb => 3,
        png::ColorType::GrayscaleAlpha => 2,
        png::ColorType::Grayscale => 1,
        png::ColorType::Indexed => return None,
    };
    let count = frame.width as usize * frame.height as usize;
    let mut pixels = vec![0u8; count * 4];
    for (src, dst) in decoded[..frame.buffer_size()].chunks_exact(channels).zip(pixels.chunks_exact_mut(4)) {
        let (r, g, b, a) = match channels {
            4 => (src[0], src[1], src[2], src[3]),
            3 => (src[0], src[1], src[2], 255),
            2 => (src[0], src[0], src[0], src[1]),
            _ => (src[0], src[0], src[0], 255),
        };
        let premultiply = |c: u8| ((u16::from(c) * u16::from(a) + 127) / 255) as u8;
        dst.copy_from_slice(&[premultiply(r), premultiply(g), premultiply(b), a]);
    }
    Some(Image { width: frame.width, height: frame.height, pixels })
}

/// Box-filter premultiplied pixels into the centre of a `size` square,
/// preserving the aspect ratio. Upscaling degenerates to nearest neighbour.
fn resample(image: &Image, size: u32) -> Vec<u8> {
    let (w, h) = (u64::from(image.width), u64::from(image.height));
    let edge = u64::from(size);
    let (dw, dh) = if w >= h { (edge, (h * edge / w).max(1)) } else { ((w * edge / h).max(1), edge) };
    let (ox, oy) = ((edge - dw) / 2, (edge - dh) / 2);
    let mut pixels = vec![0u8; (edge * edge * 4) as usize];
    for y in 0..dh {
        let (y0, y1) = (y * h / dh, ((y + 1) * h).div_ceil(dh).max(y * h / dh + 1).min(h));
        for x in 0..dw {
            let (x0, x1) = (x * w / dw, ((x + 1) * w).div_ceil(dw).max(x * w / dw + 1).min(w));
            let mut sum = [0u64; 4];
            for sy in y0..y1 {
                for sx in x0..x1 {
                    let i = ((sy * w + sx) * 4) as usize;
                    for (total, &value) in sum.iter_mut().zip(&image.pixels[i..i + 4]) { *total += u64::from(value); }
                }
            }
            let n = (y1 - y0) * (x1 - x0);
            let i = (((oy + y) * edge + ox + x) * 4) as usize;
            for (dst, total) in pixels[i..i + 4].iter_mut().zip(sum) { *dst = ((total + n / 2) / n) as u8; }
        }
    }
    pixels
}

/// Resolve and decode once; large sources are reduced so the cache stays small.
pub(crate) fn load(roots: &[PathBuf], app_id: &str) -> Option<Image> {
    let path = icon_path(roots, app_id)?;
    let image = decode_png(&read_bounded(&path, MAX_PNG_BYTES)?)?;
    if image.width.max(image.height) <= MAX_SOURCE_EDGE { return Some(image); }
    let pixels = resample(&image, MAX_SOURCE_EDGE);
    Some(Image { width: MAX_SOURCE_EDGE, height: MAX_SOURCE_EDGE, pixels })
}

struct Raster {
    edge: i32,
    scale: i32,
    buffer: MemoryRenderBuffer,
}

struct Entry {
    app_id: Box<str>,
    image: Option<Image>,
    // Two most recent (edge, scale) rasters: the overview title icon and the
    // switcher badge at one output scale both stay resident.
    rasters: [Option<Raster>; 2],
}

/// Bounded LRU of resolved app IDs and their small premultiplied textures.
pub struct AppIcons {
    roots: Vec<PathBuf>,
    entries: RefCell<VecDeque<Entry>>,
    #[cfg(test)]
    lookups: std::cell::Cell<usize>,
}

impl Default for AppIcons {
    fn default() -> Self { Self::with_roots(data_roots()) }
}

impl AppIcons {
    /// File-system resolutions so far (cache misses of the LRU itself).
    #[cfg(test)]
    pub(crate) fn lookups(&self) -> usize { self.lookups.get() }

    pub(crate) fn with_roots(roots: Vec<PathBuf>) -> Self {
        Self { roots, entries: RefCell::default(),
            #[cfg(test)]
            lookups: std::cell::Cell::new(0) }
    }

    /// The cached [`ICON_SIZE`] icon texture for `app_id` at `scale` (1..=4).
    pub fn with_buffer<T>(&self, app_id: &str, scale: i32, f: impl FnOnce(&MemoryRenderBuffer) -> T) -> Option<T> {
        self.with_sized_buffer(app_id, ICON_SIZE, scale, f)
    }

    /// The cached icon texture for `app_id`, `edge` logical pixels square at
    /// `scale` (1..=4), or None when the app has no usable PNG icon. Never
    /// touches the file system again for an app ID that is still cached,
    /// whether it was found or not; other sizes reuse the decoded source.
    pub fn with_sized_buffer<T>(&self, app_id: &str, edge: i32, scale: i32,
        f: impl FnOnce(&MemoryRenderBuffer) -> T) -> Option<T> {
        if !valid_app_id(app_id) { return None; }
        let edge = edge.clamp(1, MAX_EDGE);
        let scale = scale.clamp(1, 4);
        let mut entries = self.entries.borrow_mut();
        if let Some(index) = entries.iter().position(|entry| entry.app_id.as_ref() == app_id) {
            if index != 0 {
                let entry = entries.remove(index)?;
                entries.push_front(entry);
            }
        } else {
            #[cfg(test)]
            { self.lookups.set(self.lookups.get() + 1); }
            let image = load(&self.roots, app_id);
            entries.push_front(Entry { app_id: app_id.into(), image, rasters: [None, None] });
            entries.truncate(MAX_ENTRIES);
        }
        let entry = entries.front_mut()?;
        let image = entry.image.as_ref()?;
        if let Some(index) = entry.rasters.iter()
            .position(|raster| raster.as_ref().is_some_and(|r| r.edge == edge && r.scale == scale)) {
            entry.rasters.swap(0, index);
        } else {
            let px = edge * scale;
            let pixels = resample(image, px as u32);
            let buffer = MemoryRenderBuffer::from_slice(&pixels, Fourcc::Abgr8888, (px, px), scale,
                Transform::Normal, None);
            entry.rasters[1] = entry.rasters[0].take();
            entry.rasters[0] = Some(Raster { edge, scale, buffer });
        }
        entry.rasters[0].as_ref().map(|raster| f(&raster.buffer))
    }
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use std::sync::atomic::{AtomicU32, Ordering};

    static NEXT: AtomicU32 = AtomicU32::new(0);

    /// A temporary XDG data directory, removed on drop.
    pub(crate) struct DataDir(pub PathBuf);
    impl DataDir {
        pub(crate) fn new() -> Self {
            let path = std::env::temp_dir().join(format!("mm-app-icons-{}-{}", std::process::id(),
                NEXT.fetch_add(1, Ordering::Relaxed)));
            std::fs::create_dir_all(&path).unwrap();
            Self(path)
        }
        pub(crate) fn write(&self, relative: &str, bytes: &[u8]) -> PathBuf {
            let path = self.0.join(relative);
            std::fs::create_dir_all(path.parent().unwrap()).unwrap();
            std::fs::write(&path, bytes).unwrap();
            path
        }
        pub(crate) fn desktop(&self, id: &str, icon: &str) {
            self.write(&format!("applications/{id}.desktop"),
                format!("[Desktop Action new]\nIcon=wrong\n[Desktop Entry]\nName=Test\nIcon[ko]=localized\nIcon={icon}\n").as_bytes());
        }
    }
    impl Drop for DataDir {
        fn drop(&mut self) { let _ = std::fs::remove_dir_all(&self.0); }
    }

    /// A solid opaque RGBA PNG encoded with the crate's own PNG dependency.
    pub(crate) fn png(size: u32, rgba: [u8; 4]) -> Vec<u8> {
        let mut bytes = Vec::new();
        {
            let mut encoder = png::Encoder::new(&mut bytes, size, size);
            encoder.set_color(png::ColorType::Rgba);
            encoder.set_depth(png::BitDepth::Eight);
            let mut writer = encoder.write_header().unwrap();
            writer.write_image_data(&rgba.repeat((size * size) as usize)).unwrap();
        }
        bytes
    }

    #[test]
    fn desktop_entry_icon_resolves_to_preferred_hicolor_png() {
        let data = DataDir::new();
        data.desktop("org.example.Editor", "example-editor");
        data.write("icons/hicolor/16x16/apps/example-editor.png", &png(16, [0, 0, 255, 255]));
        data.write("icons/hicolor/48x48/apps/example-editor.png", &png(48, [255, 0, 0, 255]));
        data.write("icons/hicolor/scalable/apps/example-editor.svg", b"<svg/>");
        let roots = vec![data.0.clone()];
        assert_eq!(icon_path(&roots, "org.example.Editor"),
            Some(data.0.join("icons/hicolor/48x48/apps/example-editor.png")));
        let image = load(&roots, "org.example.Editor").unwrap();
        assert_eq!((image.width, image.height), (48, 48));
        assert_eq!(&image.pixels[..4], &[255, 0, 0, 255]);
    }

    #[test]
    fn lower_case_desktop_id_app_id_icon_name_and_pixmaps_are_fallbacks() {
        let data = DataDir::new();
        let roots = vec![data.0.clone()];
        data.desktop("alacritty", "Alacritty");
        data.write("pixmaps/Alacritty.png", &png(32, [1, 2, 3, 255]));
        assert_eq!(icon_path(&roots, "Alacritty"), Some(data.0.join("pixmaps/Alacritty.png")));
        // No desktop entry at all: the icon named after the app ID is used.
        data.write("icons/hicolor/32x32/apps/org.example.Viewer.png", &png(32, [9, 9, 9, 255]));
        assert_eq!(icon_path(&roots, "org.example.Viewer"),
            Some(data.0.join("icons/hicolor/32x32/apps/org.example.Viewer.png")));
        // Legacy extension in Icon= is stripped; SVG-only icons are skipped.
        data.desktop("legacy", "legacy-icon.xpm");
        data.write("pixmaps/legacy-icon.png", &png(16, [4, 4, 4, 255]));
        assert_eq!(icon_path(&roots, "legacy"), Some(data.0.join("pixmaps/legacy-icon.png")));
        data.desktop("vector", "vector");
        data.write("icons/hicolor/scalable/apps/vector.svg", b"<svg/>");
        assert_eq!(icon_path(&roots, "vector"), None);
        assert!(load(&roots, "vector").is_none());
    }

    #[test]
    fn earlier_data_directory_wins_and_unsafe_ids_or_paths_are_rejected() {
        let home = DataDir::new();
        let system = DataDir::new();
        let roots = vec![home.0.clone(), system.0.clone()];
        home.desktop("app", "home-icon");
        system.desktop("app", "system-icon");
        home.write("icons/hicolor/48x48/apps/home-icon.png", &png(4, [1, 1, 1, 255]));
        system.write("icons/hicolor/48x48/apps/system-icon.png", &png(4, [2, 2, 2, 255]));
        assert_eq!(icon_path(&roots, "app"), Some(home.0.join("icons/hicolor/48x48/apps/home-icon.png")));

        let outside = DataDir::new();
        let secret = outside.write("secret.png", &png(4, [5, 5, 5, 255]));
        let long = "a".repeat(256);
        for id in ["../secret", "a/b", "", ".hidden", "a b", "app\n", long.as_str()] {
            assert_eq!(icon_path(&roots, id), None, "{id:?}");
        }
        // An absolute Icon= outside the data directories' icon locations is ignored.
        home.desktop("absolute", secret.to_str().unwrap());
        assert_eq!(icon_path(&roots, "absolute"), None);
        let escape = format!("{}/icons/../../{}", home.0.display(), secret.strip_prefix("/").unwrap().display());
        home.desktop("escape", &escape);
        assert_eq!(icon_path(&roots, "escape"), None);
        let inner = home.write("icons/custom/abs.png", &png(4, [6, 6, 6, 255]));
        home.desktop("inner", inner.to_str().unwrap());
        assert_eq!(icon_path(&roots, "inner"), Some(inner));
        // A relative or path-like icon name is never joined into a path.
        home.desktop("relative", "../../secret");
        assert_eq!(icon_path(&roots, "relative"), None);
    }

    #[test]
    fn corrupt_or_oversized_png_is_a_miss() {
        let data = DataDir::new();
        let roots = vec![data.0.clone()];
        data.write("pixmaps/broken.png", b"not a png");
        assert!(icon_path(&roots, "broken").is_some());
        assert!(load(&roots, "broken").is_none());
        data.write("pixmaps/huge.png", &png(MAX_PNG_DIMENSION + 1, [0, 0, 0, 255]));
        assert!(load(&roots, "huge").is_none());
        data.write("pixmaps/large.png", &png(300, [10, 20, 30, 255]));
        let image = load(&roots, "large").unwrap();
        assert_eq!((image.width, image.height), (MAX_SOURCE_EDGE, MAX_SOURCE_EDGE));
        assert!(image.pixels.chunks_exact(4).all(|p| p == [10, 20, 30, 255]));
    }

    #[test]
    fn resample_preserves_premultiplied_colour_and_aspect() {
        let wide = Image { width: 4, height: 2, pixels: [200u8, 100, 50, 255].repeat(8) };
        let pixels = resample(&wide, 8);
        let at = |x: usize, y: usize| &pixels[(y * 8 + x) * 4..(y * 8 + x) * 4 + 4];
        assert_eq!(at(0, 0), &[0, 0, 0, 0], "letterbox stays transparent");
        assert_eq!(at(0, 3), &[200, 100, 50, 255]);
        assert_eq!(at(7, 4), &[200, 100, 50, 255]);
        assert_eq!(at(7, 7), &[0, 0, 0, 0]);
        let half = Image { width: 2, height: 1, pixels: vec![255, 255, 255, 255, 0, 0, 0, 0] };
        assert_eq!(resample(&half, 1), vec![128, 128, 128, 128]);
        assert!(resample(&half, 18).chunks_exact(4).all(|p| p[..3].iter().all(|&c| c <= p[3])));
    }

    #[test]
    fn cache_resolves_each_app_id_once_including_misses_and_is_bounded() {
        let data = DataDir::new();
        data.desktop("present", "present");
        data.write("icons/hicolor/48x48/apps/present.png", &png(48, [0, 255, 0, 255]));
        let icons = AppIcons::with_roots(vec![data.0.clone()]);
        assert!(icons.with_buffer("present", 1, |_| ()).is_some());
        assert!(icons.with_buffer("present", 2, |_| ()).is_some());
        assert!(icons.with_buffer("present", 1, |_| ()).is_some());
        assert_eq!(icons.lookups.get(), 1, "scales share one decoded source");
        for _ in 0..3 { assert!(icons.with_buffer("missing", 1, |_| ()).is_none()); }
        assert_eq!(icons.lookups.get(), 2, "a miss is cached, not retried every frame");
        // Invalid IDs never reach the file system or the cache.
        assert!(icons.with_buffer("../present", 1, |_| ()).is_none());
        assert_eq!(icons.lookups.get(), 2);
        // Installing the icon later does not change a cached miss.
        data.write("pixmaps/missing.png", &png(8, [1, 1, 1, 255]));
        assert!(icons.with_buffer("missing", 1, |_| ()).is_none());
        for n in 0..MAX_ENTRIES * 2 { let _ = icons.with_buffer(&format!("app{n}"), 1, |_| ()); }
        assert_eq!(icons.entries.borrow().len(), MAX_ENTRIES);
        assert!(icons.entries.borrow().iter().all(|entry| entry.rasters.iter().flatten().count() <= 2));
        let before = icons.lookups.get();
        // Evicted entries are resolved again (now finding the installed icon).
        assert!(icons.with_buffer("missing", 1, |_| ()).is_some());
        assert_eq!(icons.lookups.get(), before + 1);
    }

    #[test]
    fn raster_scale_keeps_logical_size_and_reuses_buffers() {
        use smithay::backend::renderer::{element::{memory::MemoryRenderBufferRenderElement, Element, Kind},
            pixman::PixmanRenderer};
        use smithay::utils::{Physical, Scale, Size};
        let data = DataDir::new();
        data.write("pixmaps/tool.png", &png(48, [0, 0, 255, 255]));
        let icons = AppIcons::with_roots(vec![data.0.clone()]);
        let mut renderer = PixmanRenderer::new().unwrap();
        let mut element = |scale: i32| icons.with_buffer("tool", scale, |buffer|
            MemoryRenderBufferRenderElement::from_buffer(&mut renderer, (0.0, 0.0), buffer, None, None, None,
                Kind::Unspecified).unwrap()).unwrap();
        let one = element(1);
        let two = element(2);
        assert_eq!(one.geometry(Scale::from(1.0)).size, Size::<i32, Physical>::from((ICON_SIZE, ICON_SIZE)));
        assert_eq!(two.geometry(Scale::from(2.0)).size, Size::<i32, Physical>::from((ICON_SIZE * 2, ICON_SIZE * 2)));
        assert_ne!(one.id(), two.id());
        assert_eq!(element(1).id(), one.id());
        assert_eq!(element(2).id(), two.id());
    }

    #[test]
    fn title_and_badge_sizes_share_one_decoded_source() {
        use smithay::backend::renderer::{element::{memory::MemoryRenderBufferRenderElement, Element, Kind},
            pixman::PixmanRenderer};
        use smithay::utils::{Physical, Scale, Size};
        let data = DataDir::new();
        data.write("pixmaps/tool.png", &png(48, [0, 0, 255, 255]));
        let icons = AppIcons::with_roots(vec![data.0.clone()]);
        let mut renderer = PixmanRenderer::new().unwrap();
        let mut element = |edge: i32| icons.with_sized_buffer("tool", edge, 2, |buffer|
            MemoryRenderBufferRenderElement::from_buffer(&mut renderer, (0.0, 0.0), buffer, None, None, None,
                Kind::Unspecified).unwrap()).unwrap();
        let title = element(ICON_SIZE);
        let badge = element(48);
        let scale = Scale::from(2.0);
        assert_eq!(title.geometry(scale).size, Size::<i32, Physical>::from((ICON_SIZE * 2, ICON_SIZE * 2)));
        assert_eq!(badge.geometry(scale).size, Size::<i32, Physical>::from((96, 96)));
        assert_ne!(title.id(), badge.id());
        // Alternating between the two sizes reuses both rasters.
        assert_eq!(element(ICON_SIZE).id(), title.id());
        assert_eq!(element(48).id(), badge.id());
        assert_eq!(icons.lookups(), 1, "both sizes come from one resolution");
    }
}
