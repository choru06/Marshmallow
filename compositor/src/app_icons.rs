// SPDX-License-Identifier: GPL-3.0-or-later
//! Application icons for Overview cards and the Alt+Tab switcher.
//!
//! An icon the client attached with xdg-toplevel-icon comes first: its wl_shm
//! buffers (the one whose pixel edge best fits each raster), else its icon
//! name looked up like an `Icon=` value. Without either, the window's app ID
//! is resolved through standard XDG data directories only:
//! `applications/<id>.desktop` supplies `Icon=`, then the hicolor theme's PNG
//! sizes and `pixmaps/` are searched. App IDs and icon names are
//! client-controlled, so they are validated as a single file-name component
//! and never used as a path. SVG-only icons are skipped (no SVG decoder is
//! bundled). Each app ID, and each committed client icon, is resolved and
//! decoded at most once while it stays in a small LRU cache; misses are cached
//! too. One cache is shared by both paints, so an icon shown in either is
//! decoded only once.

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

/// Client buffers decoded per committed icon: the sizes below
/// [`MAX_SOURCE_EDGE`] closest to it, plus the smallest one at or above it.
const MAX_CLIENT_BUFFERS: usize = 6;

/// Identity of a window's committed xdg-toplevel-icon state. `generation`
/// is unique for every `set_icon` (including an unset), so a cached client
/// icon is never reused after the client replaces or removes it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ClientIconKey {
    /// Stable per surface; a new generation evicts the surface's older one.
    pub surface: u64,
    pub generation: u64,
}

/// What a client attached with xdg-toplevel-icon, read once per generation.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct ClientIcon {
    pub(crate) name: Option<String>,
    /// Converted wl_shm buffers with the original pixel edge of each.
    pub(crate) buffers: Vec<(u32, Image)>,
}

/// A window that may carry a client-provided icon.
pub trait ClientIconSource {
    /// The committed icon's identity; None when the client never set one.
    fn client_icon_key(&self) -> Option<ClientIconKey>;
    /// Name and buffers of the committed icon. Called only on a cache miss.
    fn read_client_icon(&self) -> ClientIcon;
}

/// Byte order of a 32-bit wl_shm pixel in memory (formats are little endian).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ShmLayout {
    /// Argb8888 (premultiplied alpha).
    Bgra,
    /// Xrgb8888.
    Bgrx,
    /// Abgr8888 (premultiplied alpha).
    Rgba,
    /// Xbgr8888.
    Rgbx,
}

/// Offset and byte length of a `width`x`height` buffer inside a pool of
/// `pool_len` bytes, or None for any inconsistent or oversized description.
/// The last row needs only `width * 4` bytes, not a whole stride.
pub(crate) fn shm_span(offset: i32, width: i32, height: i32, stride: i32, pool_len: usize) -> Option<(usize, usize)> {
    let max = MAX_PNG_DIMENSION as i32;
    if !(1..=max).contains(&width) || !(1..=max).contains(&height) { return None; }
    let offset = usize::try_from(offset).ok()?;
    let stride = usize::try_from(stride).ok()?;
    let row = width as usize * 4;
    if stride < row { return None; }
    let span = stride.checked_mul(height as usize - 1)?.checked_add(row)?;
    (offset.checked_add(span)? <= pool_len).then_some((offset, span))
}

/// Convert a copied wl_shm buffer (starting at its own offset) into the
/// cache's premultiplied RGBA, reduced to [`MAX_SOURCE_EDGE`]. Colour
/// channels above alpha (invalid premultiplication) are clamped.
pub(crate) fn shm_image(bytes: &[u8], width: u32, height: u32, stride: usize, layout: ShmLayout) -> Option<Image> {
    if width == 0 || height == 0 || width > MAX_PNG_DIMENSION || height > MAX_PNG_DIMENSION { return None; }
    let row = width as usize * 4;
    if stride < row { return None; }
    let needed = stride.checked_mul(height as usize - 1)?.checked_add(row)?;
    if bytes.len() < needed { return None; }
    let mut pixels = Vec::with_capacity(row * height as usize);
    for y in 0..height as usize {
        for src in bytes[y * stride..y * stride + row].chunks_exact(4) {
            let (r, g, b, a) = match layout {
                ShmLayout::Bgra => (src[2], src[1], src[0], src[3]),
                ShmLayout::Bgrx => (src[2], src[1], src[0], 255),
                ShmLayout::Rgba => (src[0], src[1], src[2], src[3]),
                ShmLayout::Rgbx => (src[0], src[1], src[2], 255),
            };
            pixels.extend_from_slice(&[r.min(a), g.min(a), b.min(a), a]);
        }
    }
    Some(reduced(Image { width, height, pixels }))
}

/// Buffers worth converting for a client icon, by index into `edges`:
/// distinct valid sizes, at most one at or above [`MAX_SOURCE_EDGE`] (the
/// smallest, since larger ones reduce to the same source) and otherwise the
/// largest small ones, [`MAX_CLIENT_BUFFERS`] in all.
pub(crate) fn client_buffers_to_read(edges: &[u32]) -> Vec<usize> {
    let mut order: Vec<usize> = (0..edges.len())
        .filter(|&index| (1..=MAX_PNG_DIMENSION).contains(&edges[index])).collect();
    order.sort_by_key(|&index| edges[index]);
    order.dedup_by_key(|index| edges[*index]);
    if let Some(large) = order.iter().position(|&index| edges[index] >= MAX_SOURCE_EDGE) {
        order.truncate(large + 1);
    }
    let skip = order.len().saturating_sub(MAX_CLIENT_BUFFERS);
    order.drain(..skip);
    order
}

/// Index of the source that best fits a `target` pixel edge: the smallest
/// edge at or above it (downscaling keeps detail), else the largest one.
/// Among equal edges the first wins.
pub(crate) fn best_fit(edges: impl IntoIterator<Item = u32>, target: u32) -> Option<usize> {
    let mut best: Option<(usize, u32)> = None;
    for (index, edge) in edges.into_iter().enumerate() {
        let better = match best {
            None => true,
            Some((_, current)) if current >= target => edge >= target && edge < current,
            Some((_, current)) => edge > current,
        };
        if better { best = Some((index, edge)); }
    }
    best.map(|(index, _)| index)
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

/// Large sources are reduced so the cache stays small.
fn reduced(image: Image) -> Image {
    if image.width.max(image.height) <= MAX_SOURCE_EDGE { return image; }
    let pixels = resample(&image, MAX_SOURCE_EDGE);
    Image { width: MAX_SOURCE_EDGE, height: MAX_SOURCE_EDGE, pixels }
}

fn load_path(path: &Path) -> Option<Image> {
    decode_png(&read_bounded(path, MAX_PNG_BYTES)?).map(reduced)
}

/// Resolve and decode once; large sources are reduced so the cache stays small.
pub(crate) fn load(roots: &[PathBuf], app_id: &str) -> Option<Image> {
    load_path(&icon_path(roots, app_id)?)
}

/// A client's xdg-toplevel-icon name, searched like a bare `Icon=` value.
/// Unlike `Icon=`, it may never be a path, not even inside a data directory.
pub(crate) fn load_named(roots: &[PathBuf], name: &str) -> Option<Image> {
    if !valid_name(name) { return None; }
    icon_candidates(roots, name).iter().find(|path| path.is_file()).and_then(|path| load_path(path))
}

/// One decoded source of an entry, with the pixel edge it was supplied at.
struct Source {
    edge: u32,
    image: Image,
}

/// Client buffers first; without a usable one, the icon name. Empty when
/// neither works, so the window falls back to its app ID.
fn client_sources(roots: &[PathBuf], icon: ClientIcon) -> Vec<Source> {
    let buffers: Vec<Source> = icon.buffers.into_iter()
        .filter(|(edge, image)| *edge > 0 && image.width > 0 && image.height > 0
            && image.pixels.len() == image.width as usize * image.height as usize * 4)
        .map(|(edge, image)| Source { edge, image })
        .collect();
    if !buffers.is_empty() { return buffers; }
    icon.name.as_deref().and_then(|name| load_named(roots, name))
        .map(|image| vec![Source { edge: image.width.max(image.height), image }])
        .unwrap_or_default()
}

/// Premultiplied pixels of a `px` square from the best-fitting source.
fn raster_pixels(sources: &[Source], px: u32) -> Option<Vec<u8>> {
    let index = best_fit(sources.iter().map(|source| source.edge), px)?;
    Some(resample(&sources.get(index)?.image, px))
}

struct Raster {
    edge: i32,
    scale: i32,
    buffer: MemoryRenderBuffer,
}

#[derive(Debug, Clone, PartialEq, Eq)]
enum Key {
    App(Box<str>),
    Client(ClientIconKey),
}

/// A lookup key that allocates only when it is inserted.
#[derive(Clone, Copy)]
enum KeyRef<'a> {
    App(&'a str),
    Client(ClientIconKey),
}

impl KeyRef<'_> {
    fn is(self, key: &Key) -> bool {
        match (self, key) {
            (KeyRef::App(app_id), Key::App(cached)) => cached.as_ref() == app_id,
            (KeyRef::Client(client), Key::Client(cached)) => client == *cached,
            _ => false,
        }
    }

    fn owned(self) -> Key {
        match self {
            KeyRef::App(app_id) => Key::App(app_id.into()),
            KeyRef::Client(client) => Key::Client(client),
        }
    }
}

struct Entry {
    key: Key,
    /// Empty for a cached miss.
    sources: Vec<Source>,
    // Two most recent (edge, scale) rasters: the overview title icon and the
    // switcher badge at one output scale both stay resident.
    rasters: [Option<Raster>; 2],
}

/// Bounded LRU of resolved icons (app IDs and committed client icons) and
/// their small premultiplied textures.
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
    /// Resolutions so far (cache misses of the LRU itself).
    #[cfg(test)]
    pub(crate) fn lookups(&self) -> usize { self.lookups.get() }

    pub(crate) fn with_roots(roots: Vec<PathBuf>) -> Self {
        Self { roots, entries: RefCell::default(),
            #[cfg(test)]
            lookups: std::cell::Cell::new(0) }
    }

    /// The cached [`ICON_SIZE`] app ID icon texture at `scale` (1..=4).
    #[cfg(test)]
    pub fn with_buffer<T>(&self, app_id: &str, scale: i32, f: impl FnOnce(&MemoryRenderBuffer) -> T) -> Option<T> {
        self.with_sized_buffer(app_id, ICON_SIZE, scale, f)
    }

    /// The cached app ID icon texture, `edge` logical pixels square.
    #[cfg(test)]
    pub fn with_sized_buffer<T>(&self, app_id: &str, edge: i32, scale: i32,
        f: impl FnOnce(&MemoryRenderBuffer) -> T) -> Option<T> {
        self.with_window_buffer(Some(app_id), None, edge, scale, f)
    }

    /// The cached icon texture of a window, `edge` logical pixels square at
    /// `scale` (1..=4), or None when it has no usable icon. A committed
    /// client icon wins; without one, or when neither its buffers nor its
    /// name give an image, the app ID is resolved. Never touches the file
    /// system or the client's buffers again for an icon that is still
    /// cached, whether it was found or not; other sizes reuse the decoded
    /// sources.
    pub fn with_window_buffer<T>(&self, app_id: Option<&str>, client: Option<&dyn ClientIconSource>, edge: i32,
        scale: i32, f: impl FnOnce(&MemoryRenderBuffer) -> T) -> Option<T> {
        let edge = edge.clamp(1, MAX_EDGE);
        let scale = scale.clamp(1, 4);
        let from_client = client.and_then(|source| source.client_icon_key().map(|key| (source, key)))
            .is_some_and(|(source, key)| self.ensure(KeyRef::Client(key), |roots| client_sources(roots, source.read_client_icon())));
        if !from_client {
            let app_id = app_id.filter(|app_id| valid_app_id(app_id))?;
            let found = self.ensure(KeyRef::App(app_id), |roots| load(roots, app_id)
                .map(|image| Source { edge: image.width.max(image.height), image }).into_iter().collect());
            if !found { return None; }
        }
        self.with_front_raster(edge, scale, f)
    }

    /// Move `key` to the front, resolving it on a miss. A client icon of a
    /// new generation replaces the surface's older one. Returns whether the
    /// entry has any source.
    fn ensure(&self, key: KeyRef<'_>, resolve: impl FnOnce(&[PathBuf]) -> Vec<Source>) -> bool {
        let mut entries = self.entries.borrow_mut();
        if let Some(index) = entries.iter().position(|entry| key.is(&entry.key)) {
            if index != 0 {
                if let Some(entry) = entries.remove(index) { entries.push_front(entry); }
            }
        } else {
            #[cfg(test)]
            { self.lookups.set(self.lookups.get() + 1); }
            if let KeyRef::Client(client) = key {
                let surface = client.surface;
                entries.retain(|entry| !matches!(&entry.key, Key::Client(other) if other.surface == surface));
            }
            let sources = resolve(&self.roots);
            entries.push_front(Entry { key: key.owned(), sources, rasters: [None, None] });
            entries.truncate(MAX_ENTRIES);
        }
        entries.front().is_some_and(|entry| !entry.sources.is_empty())
    }

    fn with_front_raster<T>(&self, edge: i32, scale: i32, f: impl FnOnce(&MemoryRenderBuffer) -> T) -> Option<T> {
        let mut entries = self.entries.borrow_mut();
        let entry = entries.front_mut()?;
        if let Some(index) = entry.rasters.iter()
            .position(|raster| raster.as_ref().is_some_and(|r| r.edge == edge && r.scale == scale)) {
            entry.rasters.swap(0, index);
        } else {
            let px = edge * scale;
            let pixels = raster_pixels(&entry.sources, px as u32)?;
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

    /// Switcher tests use plain numbers as windows; they never carry a client icon.
    impl ClientIconSource for u32 {
        fn client_icon_key(&self) -> Option<ClientIconKey> { None }
        fn read_client_icon(&self) -> ClientIcon { ClientIcon::default() }
    }

    /// A square of one premultiplied colour, as a converted client buffer.
    pub(crate) fn solid(edge: u32, rgba: [u8; 4]) -> Image {
        Image { width: edge, height: edge, pixels: rgba.repeat((edge * edge) as usize) }
    }

    /// A window whose committed xdg-toplevel-icon state the test controls.
    #[derive(Default)]
    pub(crate) struct FakeWindow {
        pub(crate) key: std::cell::Cell<Option<ClientIconKey>>,
        icon: RefCell<ClientIcon>,
        pub(crate) reads: std::cell::Cell<usize>,
    }
    impl FakeWindow {
        /// Commit a new icon (empty name and buffers: an unset) as `generation`.
        pub(crate) fn set(&self, generation: u64, name: Option<&str>, buffers: Vec<(u32, Image)>) {
            self.key.set(Some(ClientIconKey { surface: 7, generation }));
            *self.icon.borrow_mut() = ClientIcon { name: name.map(str::to_owned), buffers };
        }
    }
    impl ClientIconSource for FakeWindow {
        fn client_icon_key(&self) -> Option<ClientIconKey> { self.key.get() }
        fn read_client_icon(&self) -> ClientIcon {
            self.reads.set(self.reads.get() + 1);
            self.icon.borrow().clone()
        }
    }

    /// Top-left pixel of the `px` raster the most recently used entry gives.
    fn front_pixel(icons: &AppIcons, px: u32) -> Option<[u8; 4]> {
        let entries = icons.entries.borrow();
        let pixels = raster_pixels(&entries.front()?.sources, px)?;
        Some([pixels[0], pixels[1], pixels[2], pixels[3]])
    }

    const RED: [u8; 4] = [255, 0, 0, 255];
    const GREEN: [u8; 4] = [0, 255, 0, 255];
    const BLUE: [u8; 4] = [0, 0, 255, 255];

    fn editor_data() -> DataDir {
        let data = DataDir::new();
        data.desktop("org.example.Editor", "example-editor");
        data.write("icons/hicolor/48x48/apps/example-editor.png", &png(48, RED));
        data
    }

    #[test]
    fn client_buffer_icon_wins_over_desktop_entry() {
        let data = editor_data();
        let icons = AppIcons::with_roots(vec![data.0.clone()]);
        let window = FakeWindow::default();
        let source: &dyn ClientIconSource = &window;
        let draw = |app_id: Option<&str>, edge: i32, scale: i32|
            icons.with_window_buffer(app_id, Some(source), edge, scale, |_| ()).is_some();

        assert!(draw(Some("org.example.Editor"), ICON_SIZE, 1));
        assert_eq!(front_pixel(&icons, 18), Some(RED), "no client icon: the desktop entry");
        assert_eq!(window.reads.get(), 0, "nothing committed, nothing read");

        window.set(1, Some("example-editor"), vec![(32, solid(32, BLUE))]);
        for scale in [1, 2, 1] { assert!(draw(Some("org.example.Editor"), ICON_SIZE, scale)); }
        assert!(draw(Some("org.example.Editor"), 48, 2));
        assert_eq!(front_pixel(&icons, 18), Some(BLUE), "the client's buffer beats its own name and Icon=");
        assert_eq!(window.reads.get(), 1, "one read per committed icon, whatever the size");
        // A client icon needs no app ID; an invalid app ID does not hide it.
        assert!(draw(None, ICON_SIZE, 1));
        assert!(draw(Some("../escape"), ICON_SIZE, 1));
        assert_eq!(window.reads.get(), 1);
    }

    #[test]
    fn client_icon_name_resolves_through_the_icon_theme() {
        let data = editor_data();
        let custom = data.write("icons/hicolor/64x64/apps/custom-name.png", &png(64, GREEN));
        let roots = vec![data.0.clone()];
        assert!(load_named(&roots, "custom-name").is_some());
        assert!(load_named(&roots, "custom-name.png").is_some(), "legacy extension, as in Icon=");
        assert!(load_named(&roots, custom.to_str().unwrap()).is_none(), "a client name is never a path");
        assert!(load_named(&roots, "../custom-name").is_none());

        let icons = AppIcons::with_roots(roots);
        let window = FakeWindow::default();
        let source: &dyn ClientIconSource = &window;
        let pixel = |generation: u64, name: &str, buffers: Vec<(u32, Image)>| {
            window.set(generation, Some(name), buffers);
            icons.with_window_buffer(Some("org.example.Editor"), Some(source), ICON_SIZE, 1, |_| ())?;
            front_pixel(&icons, 18)
        };
        assert_eq!(pixel(1, "custom-name", Vec::new()), Some(GREEN));
        // Unusable buffers fall through to the name.
        let mut torn = solid(4, BLUE);
        torn.pixels.pop();
        assert_eq!(pixel(2, "custom-name", vec![(0, solid(4, BLUE)), (4, torn)]), Some(GREEN));
        // A path-like or unknown name falls back to the app ID.
        let path = custom.to_str().unwrap().to_owned();
        for (generation, name) in [(3, path.as_str()), (4, "../custom-name"), (5, "absent-icon")] {
            assert_eq!(pixel(generation, name, Vec::new()), Some(RED), "{name}");
        }
    }

    #[test]
    fn unset_or_new_client_icon_invalidates_the_cached_one() {
        let data = editor_data();
        let icons = AppIcons::with_roots(vec![data.0.clone()]);
        let window = FakeWindow::default();
        let source: &dyn ClientIconSource = &window;
        let pixel = |app_id: Option<&str>| {
            icons.with_window_buffer(app_id, Some(source), ICON_SIZE, 1, |_| ())?;
            front_pixel(&icons, 18)
        };
        let client_entries = || icons.entries.borrow().iter()
            .filter_map(|entry| match &entry.key { Key::Client(key) => Some(key.generation), Key::App(_) => None })
            .collect::<Vec<_>>();

        window.set(1, None, vec![(48, solid(48, BLUE))]);
        assert_eq!(pixel(Some("org.example.Editor")), Some(BLUE));
        // Unset: the new generation has nothing, so the app ID is used again.
        window.set(2, None, Vec::new());
        assert_eq!(pixel(Some("org.example.Editor")), Some(RED));
        assert_eq!(pixel(None), None, "no app ID to fall back to");
        assert_eq!(client_entries(), vec![2], "the replaced icon is evicted, not kept");
        // New contents in the same sizes are read again for the new generation.
        window.set(3, None, vec![(48, solid(48, GREEN))]);
        assert_eq!(pixel(Some("org.example.Editor")), Some(GREEN));
        assert_eq!(window.reads.get(), 3);
        assert_eq!(client_entries(), vec![3]);
        // Repeated frames hit the cache.
        for _ in 0..3 { assert_eq!(pixel(Some("org.example.Editor")), Some(GREEN)); }
        assert_eq!(window.reads.get(), 3);
        // A window that never set an icon uses its app ID.
        window.key.set(None);
        assert_eq!(pixel(Some("org.example.Editor")), Some(RED));
    }

    #[test]
    fn best_fitting_client_buffer_is_chosen_per_raster_size() {
        assert_eq!(best_fit([16, 48, 96], 18), Some(1));
        assert_eq!(best_fit([16, 48, 96], 48), Some(1));
        assert_eq!(best_fit([16, 48, 96], 72), Some(2));
        assert_eq!(best_fit([96, 48, 16], 16), Some(2));
        assert_eq!(best_fit([96, 48, 16], 192), Some(0), "nothing large enough: the largest");
        assert_eq!(best_fit([32, 32], 18), Some(0));
        assert_eq!(best_fit(std::iter::empty(), 18), None);

        let data = DataDir::new();
        let icons = AppIcons::with_roots(vec![data.0.clone()]);
        let window = FakeWindow::default();
        let source: &dyn ClientIconSource = &window;
        window.set(1, None, vec![(16, solid(16, RED)), (96, solid(96, BLUE)), (48, solid(48, GREEN))]);
        assert!(icons.with_window_buffer(None, Some(source), ICON_SIZE, 1, |_| ()).is_some());
        assert_eq!(front_pixel(&icons, 18), Some(GREEN), "title at scale 1");
        assert_eq!(front_pixel(&icons, 16), Some(RED));
        assert_eq!(front_pixel(&icons, 72), Some(BLUE), "title at scale 4");
        assert_eq!(front_pixel(&icons, 192), Some(BLUE), "badge at scale 4 upscales the largest");
        assert!(icons.with_window_buffer(None, Some(source), 48, 2, |_| ()).is_some());

        // Only useful buffers are converted: distinct valid sizes, the
        // smallest one at or above the source edge, and at most six.
        assert_eq!(client_buffers_to_read(&[48, 0, 16, 2048, 256, 128, 48, 32]), vec![2, 7, 0, 5]);
        let many: Vec<u32> = (1..=20).collect();
        assert_eq!(client_buffers_to_read(&many), (14..20).collect::<Vec<usize>>());
        assert!(client_buffers_to_read(&[]).is_empty());
    }

    #[test]
    fn shm_buffers_convert_and_bad_descriptions_are_rejected() {
        // 2x2 Argb8888 (B, G, R, A in memory) with a 12-byte stride; the
        // last row stops at its last pixel.
        let mut bytes = vec![30, 20, 10, 255, 0, 0, 0, 0, 9, 9, 9, 9];
        bytes.extend_from_slice(&[200, 200, 200, 100, 3, 2, 1, 128]);
        let image = shm_image(&bytes, 2, 2, 12, ShmLayout::Bgra).unwrap();
        assert_eq!((image.width, image.height), (2, 2));
        assert_eq!(image.pixels, vec![10, 20, 30, 255, 0, 0, 0, 0, 100, 100, 100, 100, 1, 2, 3, 128],
            "colour above alpha is clamped");
        let opaque = shm_image(&bytes, 2, 2, 12, ShmLayout::Bgrx).unwrap();
        assert_eq!(&opaque.pixels[..8], &[10, 20, 30, 255, 0, 0, 0, 255]);
        assert_eq!(shm_image(&[1, 2, 3, 4], 1, 1, 4, ShmLayout::Rgba).unwrap().pixels, vec![1, 2, 3, 4]);
        assert_eq!(shm_image(&[1, 2, 3, 4], 1, 1, 4, ShmLayout::Rgbx).unwrap().pixels, vec![1, 2, 3, 255]);
        assert!(shm_image(&bytes[..bytes.len() - 1], 2, 2, 12, ShmLayout::Bgra).is_none(), "truncated");
        assert!(shm_image(&bytes, 2, 2, 4, ShmLayout::Bgra).is_none(), "stride shorter than a row");
        assert!(shm_image(&[], 0, 0, 0, ShmLayout::Bgra).is_none());
        let big = [0u8, 0, 255, 255].repeat(300 * 300);
        let reduced = shm_image(&big, 300, 300, 1200, ShmLayout::Bgra).unwrap();
        assert_eq!((reduced.width, reduced.height), (MAX_SOURCE_EDGE, MAX_SOURCE_EDGE));
        assert!(reduced.pixels.chunks_exact(4).all(|p| p == RED));

        assert_eq!(shm_span(16, 2, 2, 12, 36), Some((16, 20)));
        assert_eq!(shm_span(16, 2, 2, 12, 35), None, "past the pool");
        assert_eq!(shm_span(-1, 2, 2, 12, 100), None);
        assert_eq!(shm_span(0, 2, 2, 7, 100), None);
        assert_eq!(shm_span(0, 2, 2, -12, 100), None);
        assert_eq!(shm_span(0, 0, 2, 8, 100), None);
        assert_eq!(shm_span(0, 2, -2, 8, 100), None);
        assert_eq!(shm_span(0, 2048, 2048, 8192, usize::MAX), None, "oversized");
        assert_eq!(shm_span(i32::MAX, 1, 1, 4, usize::MAX), Some((i32::MAX as usize, 4)));
    }
}
