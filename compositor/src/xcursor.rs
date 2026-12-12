// SPDX-License-Identifier: GPL-3.0-or-later

//! Safe loading of the first usable frame in an Xcursor theme.
//!
//! Clean-room format and theme reference: the "Cursor Files" and "Themes"
//! sections of the public Xorg Xcursor manual:
//! <https://xorg.freedesktop.org/releases/X11R7.5/doc/man/man3/Xcursor.3.html>.

use std::{
    collections::HashMap,
    env,
    fs::{self, File},
    io::Read,
    path::{Path, PathBuf},
};

use smithay::input::pointer::CursorIcon;

const IMAGE_TYPE: u32 = 0xfffd_0002;
const MAX_TOC_ENTRIES: u32 = 4096;
pub const MAX_XCURSOR_FILE_BYTES: usize = 4 * 1024 * 1024;
const MAX_INDEX_FILE_BYTES: usize = 64 * 1024;
const MAX_INHERITANCE_DEPTH: u8 = 4;
const MAX_VISITED_THEMES: usize = 128;

/// An unscaled cursor image with native-endian premultiplied ARGB8888 pixels.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct XCursorImage {
    pub width: u32,
    pub height: u32,
    pub xhot: u32,
    pub yhot: u32,
    pub nominal_size: u32,
    pub pixels: Vec<u8>,
}

/// Parse the best nominal size, retaining the first valid animation frame.
pub fn parse_xcursor_bytes(bytes: &[u8], target_size: u32) -> Option<XCursorImage> {
    if bytes.get(..4)? != b"Xcur" {
        return None;
    }
    let header_size = usize::try_from(word(bytes, 4)?).ok()?;
    let ntoc = word(bytes, 12)?;
    if header_size < 16 || ntoc > MAX_TOC_ENTRIES {
        return None;
    }
    let toc_bytes = usize::try_from(ntoc).ok()?.checked_mul(12)?;
    let toc_end = header_size.checked_add(toc_bytes)?;
    let toc = bytes.get(header_size..toc_end)?;
    // Rank only valid frames. Equal ranks keep the first animation frame,
    // and only the winner needs an owned pixel buffer.
    let mut best = None;
    for entry in toc.chunks_exact(12) {
        if word(entry, 0)? != IMAGE_TYPE {
            continue;
        }
        let size = word(entry, 4)?;
        let rank = (size < target_size, size.abs_diff(target_size));
        if best.as_ref().is_some_and(|(current, _)| *current <= rank) {
            continue;
        }
        let position = usize::try_from(word(entry, 8)?).ok()?;
        if position < toc_end {
            continue;
        }
        if let Some(frame) = parse_image(bytes, position, size) {
            best = Some((rank, frame));
            if size == target_size {
                break;
            }
        }
    }
    let (_, frame) = best?;
    let mut pixels = frame.pixels.to_vec();
    // Xcursor stores little-endian ARGB words. Fourcc::Argb8888 is native-endian.
    if cfg!(target_endian = "big") {
        for pixel in pixels.chunks_exact_mut(4) {
            pixel.reverse();
        }
    }
    Some(XCursorImage {
        width: frame.width,
        height: frame.height,
        xhot: frame.xhot,
        yhot: frame.yhot,
        nominal_size: frame.nominal_size,
        pixels,
    })
}

fn word(bytes: &[u8], offset: usize) -> Option<u32> {
    let bytes = bytes.get(offset..offset.checked_add(4)?)?;
    Some(u32::from_le_bytes(bytes.try_into().ok()?))
}

struct Frame<'a> {
    width: u32,
    height: u32,
    xhot: u32,
    yhot: u32,
    nominal_size: u32,
    pixels: &'a [u8],
}

fn parse_image(bytes: &[u8], position: usize, nominal_size: u32) -> Option<Frame<'_>> {
    let header = bytes.get(position..position.checked_add(36)?)?;
    let header_size = usize::try_from(word(header, 0)?).ok()?;
    if header_size < 36 || word(header, 4)? != IMAGE_TYPE || word(header, 8)? != nominal_size {
        return None;
    }
    let width = word(header, 16)?;
    let height = word(header, 20)?;
    let xhot = word(header, 24)?;
    let yhot = word(header, 28)?;
    if !(1..=512).contains(&width)
        || !(1..=512).contains(&height)
        || xhot >= width
        || yhot >= height
    {
        return None;
    }
    let pixel_bytes = usize::try_from(width)
        .ok()?
        .checked_mul(usize::try_from(height).ok()?)?
        .checked_mul(4)?;
    let start = position.checked_add(header_size)?;
    let pixels = bytes.get(start..start.checked_add(pixel_bytes)?)?;
    Some(Frame {
        width,
        height,
        xhot,
        yhot,
        nominal_size,
        pixels,
    })
}

/// Resolve a configured or environment-selected theme and its fallbacks.
pub fn load_cursor_for_icon(
    theme: Option<&str>,
    icon: CursorIcon,
    size: u32,
) -> Option<XCursorImage> {
    let environment_theme = env::var("XCURSOR_THEME")
        .ok()
        .filter(|name| !name.is_empty());
    load_cursor_from_roots(
        &theme_roots(),
        theme.or(environment_theme.as_deref()),
        icon,
        size,
    )
}

fn load_cursor_from_roots(
    roots: &[PathBuf],
    theme: Option<&str>,
    icon: CursorIcon,
    size: u32,
) -> Option<XCursorImage> {
    if theme.is_some_and(|name| !valid_theme_name(name)) {
        return None;
    }
    let mut canonical_roots = Vec::new();
    for root in roots {
        if let Ok(root) = root.canonicalize() {
            if root.is_dir() && !canonical_roots.contains(&root) {
                canonical_roots.push(root);
            }
        }
    }
    let names = cursor_names(icon);
    for name in [theme, Some("default"), Some("Adwaita"), Some("breeze_cursors")]
        .into_iter()
        .flatten()
    {
        // Each fallback gets its own budget, so an abusive configured theme
        // cannot exhaust the search before a standard fallback is considered.
        let mut visited = HashMap::new();
        if let Some(image) = load_theme(&canonical_roots, name, names, size, 0, &mut visited) {
            return Some(image);
        }
    }
    None
}

fn theme_roots() -> Vec<PathBuf> {
    let home = env::var_os("HOME")
        .filter(|value| !value.is_empty())
        .map(PathBuf::from);
    let data_home = env::var_os("XDG_DATA_HOME")
        .map(PathBuf::from)
        .filter(|path| path.is_absolute())
        .or_else(|| home.as_ref().map(|home| home.join(".local/share")));
    let mut roots = Vec::new();
    if let Some(data_home) = data_home {
        roots.push(data_home.join("icons"));
    }
    if let Some(home) = home {
        roots.push(home.join(".icons"));
    }
    let data_dirs = env::var_os("XDG_DATA_DIRS")
        .filter(|value| !value.is_empty())
        .unwrap_or_else(|| "/usr/local/share:/usr/share".into());
    for directory in env::split_paths(&data_dirs).filter(|path| path.is_absolute()) {
        roots.push(directory.join("icons"));
    }
    roots
}

fn valid_theme_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 255
        && name != "."
        && name != ".."
        && !name
            .chars()
            .any(|c| matches!(c, '/' | '\\' | ':') || c.is_control())
}

fn load_theme(
    roots: &[PathBuf],
    theme: &str,
    names: &[&str],
    size: u32,
    depth: u8,
    visited: &mut HashMap<String, u8>,
) -> Option<XCursorImage> {
    if depth > MAX_INHERITANCE_DEPTH || !valid_theme_name(theme) {
        return None;
    }
    if let Some(&previous_depth) = visited.get(theme) {
        if previous_depth <= depth {
            return None;
        }
    } else if visited.len() >= MAX_VISITED_THEMES {
        return None;
    }
    // A later, shorter path through a diamond may still reach useful parents.
    visited.insert(theme.to_owned(), depth);
    for root in roots {
        let cursors = root.join(theme).join("cursors");
        for name in names {
            if let Some(image) = read_theme_file(&cursors.join(name), roots, MAX_XCURSOR_FILE_BYTES)
                .and_then(|bytes| parse_xcursor_bytes(&bytes, size))
            {
                return Some(image);
            }
        }
    }
    if depth == MAX_INHERITANCE_DEPTH {
        return None;
    }
    for root in roots {
        let index = root.join(theme).join("index.theme");
        let Some(bytes) = read_theme_file(&index, roots, MAX_INDEX_FILE_BYTES) else {
            continue;
        };
        for parent in inherited_themes(&bytes) {
            if let Some(image) = load_theme(roots, &parent, names, size, depth + 1, visited) {
                return Some(image);
            }
        }
    }
    None
}

fn read_theme_file(path: &Path, roots: &[PathBuf], limit: usize) -> Option<Vec<u8>> {
    let canonical = path.canonicalize().ok()?;
    if !roots.iter().any(|root| canonical.starts_with(root)) {
        return None;
    }
    let metadata = fs::metadata(&canonical).ok()?;
    if !metadata.is_file() || metadata.len() > limit as u64 {
        return None;
    }
    let file = File::open(canonical).ok()?;
    let metadata = file.metadata().ok()?;
    if !metadata.is_file() || metadata.len() > limit as u64 {
        return None;
    }
    let mut bytes = Vec::new();
    file.take(limit as u64 + 1).read_to_end(&mut bytes).ok()?;
    (bytes.len() <= limit).then_some(bytes)
}

fn inherited_themes(bytes: &[u8]) -> Vec<String> {
    let Ok(text) = std::str::from_utf8(bytes) else {
        return Vec::new();
    };
    let mut in_theme_section = false;
    let mut parents = Vec::new();
    for line in text.lines().map(str::trim) {
        if line.is_empty() || line.starts_with('#') || line.starts_with(';') {
            continue;
        }
        if line.starts_with('[') {
            in_theme_section = line == "[Icon Theme]";
        } else if in_theme_section {
            if let Some((key, value)) = line.split_once('=') {
                if key.trim() == "Inherits" {
                    for name in value
                        .split([',', ';'])
                        .map(str::trim)
                        .filter(|name| valid_theme_name(name))
                    {
                        if parents.len() == MAX_VISITED_THEMES {
                            return parents;
                        }
                        parents.push(name.to_owned());
                    }
                }
            }
        }
    }
    parents
}

fn cursor_names(icon: CursorIcon) -> &'static [&'static str] {
    match icon {
        CursorIcon::Default => &["default", "left_ptr", "arrow"],
        CursorIcon::ContextMenu => &["context-menu", "context_menu", "left_ptr"],
        CursorIcon::Help => &["help", "question_arrow", "whats_this"],
        CursorIcon::Pointer => &["pointer", "hand2", "hand1", "pointing_hand"],
        CursorIcon::Progress => &["progress", "left_ptr_watch", "half-busy"],
        CursorIcon::Wait => &["wait", "watch"],
        CursorIcon::Cell => &["cell", "plus", "cross"],
        CursorIcon::Crosshair => &["crosshair", "tcross", "cross"],
        CursorIcon::Text => &["text", "xterm", "ibeam"],
        CursorIcon::VerticalText => &["vertical-text", "vertical_text", "xterm"],
        CursorIcon::Alias => &["alias", "link", "dnd-link"],
        CursorIcon::Copy => &["copy", "dnd-copy"],
        CursorIcon::Move => &["move", "fleur", "all-scroll"],
        CursorIcon::NoDrop => &["no-drop", "dnd-no-drop", "dnd-none"],
        CursorIcon::NotAllowed => &["not-allowed", "crossed_circle", "forbidden"],
        CursorIcon::Grab => &["grab", "openhand", "hand1"],
        CursorIcon::Grabbing => &["grabbing", "closedhand", "dnd-none"],
        CursorIcon::EwResize | CursorIcon::EResize | CursorIcon::WResize => &[
            "ew-resize", "e-resize", "w-resize", "sb_h_double_arrow", "size_hor",
        ],
        CursorIcon::NsResize | CursorIcon::NResize | CursorIcon::SResize => &[
            "ns-resize", "n-resize", "s-resize", "sb_v_double_arrow", "size_ver",
        ],
        CursorIcon::NwseResize | CursorIcon::NwResize | CursorIcon::SeResize => &[
            "nwse-resize", "nw-resize", "se-resize", "bd_double_arrow", "size_fdiag",
        ],
        CursorIcon::NeswResize | CursorIcon::NeResize | CursorIcon::SwResize => &[
            "nesw-resize", "ne-resize", "sw-resize", "fd_double_arrow", "size_bdiag",
        ],
        CursorIcon::ColResize => &["col-resize", "split_h", "sb_h_double_arrow"],
        CursorIcon::RowResize => &["row-resize", "split_v", "sb_v_double_arrow"],
        CursorIcon::AllScroll => &["all-scroll", "fleur", "move"],
        CursorIcon::ZoomIn => &["zoom-in", "zoom_in"],
        CursorIcon::ZoomOut => &["zoom-out", "zoom_out"],
        _ => &["default", "left_ptr", "arrow"],
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn public_loader_rejects_traversal() {
        assert!(load_cursor_for_icon(Some("../evil"), CursorIcon::Default, 24).is_none());
    }
    use std::{
        fs,
        path::Path,
        sync::atomic::{AtomicU64, Ordering},
    };

    const IMAGE_TYPE: u32 = 0xfffd_0002;

    fn put_word(bytes: &mut [u8], offset: usize, value: u32) {
        bytes[offset..offset + 4].copy_from_slice(&value.to_le_bytes());
    }

    // Tiny physical dimensions deliberately differ from the nominal size:
    // a cursor's ink bounds need not fill its nominal square.
    fn cursor_file(frames: &[(u32, u32)]) -> Vec<u8> {
        let toc_end = 16 + frames.len() * 12;
        let mut bytes = vec![0; toc_end + frames.len() * 60];
        bytes[..4].copy_from_slice(b"Xcur");
        put_word(&mut bytes, 4, 16);
        put_word(&mut bytes, 8, 0x0001_0000);
        put_word(&mut bytes, 12, frames.len() as u32);
        for (index, &(nominal_size, color)) in frames.iter().enumerate() {
            let toc = 16 + index * 12;
            let chunk = toc_end + index * 60;
            put_word(&mut bytes, toc, IMAGE_TYPE);
            put_word(&mut bytes, toc + 4, nominal_size);
            put_word(&mut bytes, toc + 8, chunk as u32);
            for (field, value) in [36, IMAGE_TYPE, nominal_size, 1, 3, 2, 2, 1, 50]
                .into_iter()
                .enumerate()
            {
                put_word(&mut bytes, chunk + field * 4, value);
            }
            for pixel in 0..6 {
                put_word(&mut bytes, chunk + 36 + pixel * 4, color);
            }
        }
        bytes
    }

    #[test]
    fn exact_nominal_size_wins_even_when_toc_is_unsorted() {
        let bytes = cursor_file(&[(48, 1), (16, 2), (32, 3)]);
        assert_eq!(parse_xcursor_bytes(&bytes, 32).unwrap().nominal_size, 32);
    }

    #[test]
    fn smallest_larger_size_wins_over_a_closer_smaller_size() {
        let bytes = cursor_file(&[(64, 1), (24, 2), (48, 3)]);
        assert_eq!(parse_xcursor_bytes(&bytes, 25).unwrap().nominal_size, 48);
    }

    #[test]
    fn largest_smaller_size_is_used_when_no_larger_size_exists() {
        let bytes = cursor_file(&[(32, 1), (16, 2), (48, 3)]);
        assert_eq!(parse_xcursor_bytes(&bytes, 128).unwrap().nominal_size, 48);
    }

    #[test]
    fn animated_cursor_uses_first_frame_at_selected_nominal_size() {
        let bytes = cursor_file(&[(16, 0), (32, 0xff12_3456), (32, 0xff65_4321)]);
        let image = parse_xcursor_bytes(&bytes, 32).unwrap();
        assert_eq!(&image.pixels[..4], &0xff12_3456u32.to_ne_bytes());
    }

    #[test]
    fn unsorted_animation_keeps_first_valid_frame_when_exact_size_is_broken() {
        let mut bytes = cursor_file(&[(64, 1), (32, 2), (48, 3), (24, 4), (48, 5), (48, 6)]);
        let toc_end = 16 + 6 * 12;
        put_word(&mut bytes, toc_end + 60 + 16, 0); // Broken 32 px frame.
        put_word(&mut bytes, toc_end + 120 + 16, 0); // Broken first 48 px frame.
        let image = parse_xcursor_bytes(&bytes, 32).unwrap();
        assert_eq!(image.nominal_size, 48);
        assert_eq!(&image.pixels[..4], &5u32.to_ne_bytes());
    }

    #[test]
    fn invalid_first_animation_frame_does_not_hide_next_valid_frame() {
        let mut bytes = cursor_file(&[(32, 1), (32, 0xff12_3456)]);
        put_word(&mut bytes, 40 + 16, 0);
        let image = parse_xcursor_bytes(&bytes, 32).unwrap();
        assert_eq!(&image.pixels[..4], &0xff12_3456u32.to_ne_bytes());
    }

    #[test]
    fn invalid_preferred_size_does_not_hide_usable_alternative_size() {
        let mut bytes = cursor_file(&[(32, 1), (48, 2)]);
        put_word(&mut bytes, 40 + 16, 0);
        assert_eq!(parse_xcursor_bytes(&bytes, 32).unwrap().nominal_size, 48);
    }

    #[test]
    fn preserves_hotspot_dimensions_and_native_argb_pixel_words() {
        let mut bytes = cursor_file(&[(32, 0x8040_2010)]);
        put_word(&mut bytes, 28 + 40, 0xffab_cdef);
        let image = parse_xcursor_bytes(&bytes, 32).unwrap();
        let mut pixels = 0x8040_2010u32.to_ne_bytes().to_vec();
        pixels.extend_from_slice(&0xffab_cdefu32.to_ne_bytes());
        pixels.extend_from_slice(&0x8040_2010u32.to_ne_bytes().repeat(4));
        assert_eq!(
            image,
            XCursorImage {
                width: 3,
                height: 2,
                xhot: 2,
                yhot: 1,
                nominal_size: 32,
                pixels,
            }
        );
    }

    #[test]
    fn honors_extended_file_and_chunk_header_lengths() {
        let mut bytes = cursor_file(&[(32, 0xff12_3456)]);
        bytes.splice(16..16, [0u8; 8]);
        put_word(&mut bytes, 4, 24);
        put_word(&mut bytes, 32, 36);
        bytes.splice(72..72, [0u8; 8]);
        put_word(&mut bytes, 36, 44);
        let image = parse_xcursor_bytes(&bytes, 32).unwrap();
        assert_eq!(&image.pixels[..4], &0xff12_3456u32.to_ne_bytes());
    }

    #[test]
    fn rejects_bad_magic() {
        let mut bytes = cursor_file(&[(32, 1)]);
        bytes[0] = b'x';
        assert!(parse_xcursor_bytes(&bytes, 32).is_none());
    }

    #[test]
    fn rejects_every_truncated_prefix() {
        let bytes = cursor_file(&[(32, 1)]);
        for end in 0..bytes.len() {
            assert!(parse_xcursor_bytes(&bytes[..end], 32).is_none(), "{end}");
        }
    }

    #[test]
    fn rejects_oversized_or_truncated_toc() {
        for count in [2, 4097, u32::MAX] {
            let mut bytes = cursor_file(&[(32, 1)]);
            bytes.truncate(28);
            put_word(&mut bytes, 12, count);
            assert!(parse_xcursor_bytes(&bytes, 32).is_none(), "{count}");
        }
    }

    #[test]
    fn rejects_out_of_bounds_chunk_positions() {
        for offset in [0, 16, 88, u32::MAX] {
            let mut bytes = cursor_file(&[(32, 1)]);
            put_word(&mut bytes, 24, offset);
            assert!(parse_xcursor_bytes(&bytes, 32).is_none(), "{offset}");
        }
    }

    #[test]
    fn rejects_invalid_dimensions_hotspots_and_chunk_identity() {
        for (offset, value) in [
            (0, 35),
            (0, u32::MAX),
            (4, 0),
            (8, 48),
            (16, 0),
            (16, 9999),
            (16, u32::MAX),
            (20, 0),
            (20, 513),
            (24, 3),
            (28, 2),
        ] {
            let mut bytes = cursor_file(&[(32, 1)]);
            put_word(&mut bytes, 28 + offset, value);
            assert!(
                parse_xcursor_bytes(&bytes, 32).is_none(),
                "field {offset}: {value}"
            );
        }
    }

    #[test]
    fn ignores_non_image_toc_entries() {
        let mut bytes = cursor_file(&[(32, 1), (48, 2)]);
        put_word(&mut bytes, 16, 0xfffe_0001);
        assert_eq!(parse_xcursor_bytes(&bytes, 32).unwrap().nominal_size, 48);
    }

    #[test]
    fn rejects_short_or_out_of_bounds_file_headers() {
        for length in [0, 15, u32::MAX] {
            let mut bytes = cursor_file(&[(32, 1)]);
            put_word(&mut bytes, 4, length);
            assert!(parse_xcursor_bytes(&bytes, 32).is_none(), "{length}");
        }
    }

    #[test]
    fn accepts_maximum_512_pixel_image_dimensions() {
        let mut bytes = cursor_file(&[(512, 0xff12_3456)]);
        put_word(&mut bytes, 28 + 16, 512);
        put_word(&mut bytes, 28 + 20, 512);
        bytes.resize(28 + 36 + 512 * 512 * 4, 0);
        let image = parse_xcursor_bytes(&bytes, 512).unwrap();
        assert_eq!((image.width, image.height, image.pixels.len()), (512, 512, 1_048_576));
    }

    struct ThemeTree(PathBuf);

    impl ThemeTree {
        fn new() -> Self {
            static NEXT: AtomicU64 = AtomicU64::new(0);
            let root = Path::new(env!("CARGO_MANIFEST_DIR"));
            loop {
                let id = NEXT.fetch_add(1, Ordering::Relaxed);
                let path = root.join(format!(".xcursor-test-{}-{id}", std::process::id()));
                match fs::create_dir(&path) {
                    Ok(()) => return Self(path),
                    Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => continue,
                    Err(error) => panic!("create isolated theme directory: {error}"),
                }
            }
        }

        fn write(&self, relative: &str, bytes: &[u8]) {
            let path = self.0.join(relative);
            fs::create_dir_all(path.parent().unwrap()).unwrap();
            fs::write(path, bytes).unwrap();
        }

        fn cursor(&self, theme: &str, name: &str, color: u32) {
            self.write(
                &format!("{theme}/cursors/{name}"),
                &cursor_file(&[(32, color)]),
            );
        }

        fn load(&self, theme: Option<&str>, icon: CursorIcon) -> Option<XCursorImage> {
            load_cursor_from_roots(std::slice::from_ref(&self.0), theme, icon, 32)
        }
    }

    impl Drop for ThemeTree {
        fn drop(&mut self) {
            let root = Path::new(env!("CARGO_MANIFEST_DIR")).canonicalize().unwrap();
            let target = self.0.canonicalize().unwrap();
            assert_eq!(target.parent(), Some(root.as_path()));
            assert!(target.file_name().unwrap().to_string_lossy().starts_with(".xcursor-test-"));
            fs::remove_dir_all(target).unwrap();
        }
    }

    #[test]
    fn resolves_pointer_through_legacy_hand2_alias() {
        let tree = ThemeTree::new();
        tree.cursor("TestTheme", "hand2", 0xff12_3456);
        let image = tree.load(Some("TestTheme"), CursorIcon::Pointer).unwrap();
        assert_eq!(&image.pixels[..4], &0xff12_3456u32.to_ne_bytes());
    }

    #[test]
    fn resolves_inherited_theme_from_icon_theme_section() {
        let tree = ThemeTree::new();
        tree.cursor("TestTheme", "hand2", 0xff12_3456);
        tree.write(
            "ChildTheme/index.theme",
            b"# comment\n[Icon Theme]\nName=Child\nInherits=Missing, TestTheme\n",
        );
        assert!(tree.load(Some("ChildTheme"), CursorIcon::Pointer).is_some());
    }

    #[test]
    fn inheritance_cycles_terminate_without_hiding_fallbacks() {
        let tree = ThemeTree::new();
        tree.write("A/index.theme", b"[Icon Theme]\nInherits=B\n");
        tree.write("B/index.theme", b"[Icon Theme]\nInherits=A\n");
        assert!(tree.load(Some("A"), CursorIcon::Pointer).is_none());
        tree.cursor("Adwaita", "pointer", 1);
        assert!(tree.load(Some("A"), CursorIcon::Pointer).is_some());
    }

    #[test]
    fn inheritance_stops_after_four_parent_hops() {
        let tree = ThemeTree::new();
        for (child, parent) in [("A", "B"), ("B", "C"), ("C", "D"), ("D", "E"), ("E", "F")] {
            tree.write(
                &format!("{child}/index.theme"),
                format!("[Icon Theme]\nInherits={parent}\n").as_bytes(),
            );
        }
        tree.cursor("F", "pointer", 1);
        assert!(tree.load(Some("A"), CursorIcon::Pointer).is_none());
        tree.cursor("E", "pointer", 2);
        assert!(tree.load(Some("A"), CursorIcon::Pointer).is_some());
    }

    #[test]
    fn rejects_theme_path_traversal_even_if_a_fallback_exists() {
        let tree = ThemeTree::new();
        tree.cursor("default", "pointer", 1);
        for theme in ["../evil", "..", ".", "/tmp/evil", "a/b", "a\\b", "C:evil", "bad\0name"] {
            assert!(tree.load(Some(theme), CursorIcon::Pointer).is_none(), "{theme:?}");
        }
    }

    #[test]
    fn rejects_malicious_inherited_names_but_checks_safe_parents() {
        let tree = ThemeTree::new();
        tree.write("Child/index.theme", b"[Icon Theme]\nInherits=../evil, TestTheme\n");
        tree.cursor("TestTheme", "pointer", 1);
        assert!(tree.load(Some("Child"), CursorIcon::Pointer).is_some());
    }

    #[test]
    fn ignores_inherits_keys_outside_icon_theme_section() {
        let tree = ThemeTree::new();
        tree.write("Child/index.theme", b"[Unrelated]\nInherits=Parent\n");
        tree.cursor("Parent", "pointer", 1);
        assert!(tree.load(Some("Child"), CursorIcon::Pointer).is_none());
    }

    #[test]
    fn rejects_oversized_theme_index_without_reading_inherited_names() {
        let tree = ThemeTree::new();
        let mut bytes = b"[Icon Theme]\nInherits=Parent\n#".to_vec();
        bytes.resize(64 * 1024 + 1, b' ');
        tree.write("Child/index.theme", &bytes);
        tree.cursor("Parent", "pointer", 1);
        assert!(tree.load(Some("Child"), CursorIcon::Pointer).is_none());
    }

    #[test]
    fn caps_wide_inheritance_search_without_hiding_default_fallback() {
        let tree = ThemeTree::new();
        let mut index = String::from("[Icon Theme]\nInherits=");
        for id in 0..256 {
            index.push_str(&format!("Missing-{id},"));
        }
        index.push_str("Last\n");
        tree.write("Child/index.theme", index.as_bytes());
        tree.cursor("Last", "pointer", 1);
        assert!(tree.load(Some("Child"), CursorIcon::Pointer).is_none());
        tree.cursor("default", "pointer", 2);
        assert!(tree.load(Some("Child"), CursorIcon::Pointer).is_some());
    }

    #[test]
    fn shorter_inheritance_path_revisits_parent_seen_at_depth_limit() {
        let tree = ThemeTree::new();
        for (theme, parents) in [
            ("Root", "A,Shared"),
            ("A", "B"),
            ("B", "C"),
            ("C", "Shared"),
            ("Shared", "Leaf"),
        ] {
            tree.write(
                &format!("{theme}/index.theme"),
                format!("[Icon Theme]\nInherits={parents}\n").as_bytes(),
            );
        }
        tree.cursor("Leaf", "pointer", 1);
        assert!(tree.load(Some("Root"), CursorIcon::Pointer).is_some());
    }

    #[test]
    fn inherited_theme_can_live_in_later_search_root() {
        let child = ThemeTree::new();
        let parent = ThemeTree::new();
        child.write("Child/index.theme", b"[Icon Theme]\nInherits=Parent\n");
        parent.cursor("Parent", "pointer", 1);
        let roots = [child.0.clone(), parent.0.clone()];
        assert!(load_cursor_from_roots(&roots, Some("Child"), CursorIcon::Pointer, 32).is_some());
    }

    #[test]
    fn explicit_theme_precedes_inheritance_and_default_fallback() {
        let tree = ThemeTree::new();
        tree.cursor("Child", "hand2", 0xff00_0001);
        tree.cursor("Parent", "pointer", 0xff00_0002);
        tree.cursor("default", "pointer", 0xff00_0003);
        tree.write("Child/index.theme", b"[Icon Theme]\nInherits=Parent\n");
        let image = tree.load(Some("Child"), CursorIcon::Pointer).unwrap();
        assert_eq!(&image.pixels[..4], &0xff00_0001u32.to_ne_bytes());
    }

    #[test]
    fn theme_roots_preserve_search_order() {
        let first = ThemeTree::new();
        let second = ThemeTree::new();
        first.cursor("TestTheme", "pointer", 0xff00_0001);
        second.cursor("TestTheme", "pointer", 0xff00_0002);
        let roots = [first.0.clone(), second.0.clone()];
        let image = load_cursor_from_roots(&roots, Some("TestTheme"), CursorIcon::Pointer, 32).unwrap();
        assert_eq!(&image.pixels[..4], &0xff00_0001u32.to_ne_bytes());
    }

    #[test]
    fn absent_theme_uses_standard_fallback_order() {
        let tree = ThemeTree::new();
        tree.cursor("default", "pointer", 0xff00_0001);
        tree.cursor("Adwaita", "pointer", 0xff00_0002);
        tree.cursor("breeze_cursors", "pointer", 0xff00_0003);
        let image = tree.load(None, CursorIcon::Pointer).unwrap();
        assert_eq!(&image.pixels[..4], &0xff00_0001u32.to_ne_bytes());
    }

    #[test]
    fn rejects_oversized_and_non_regular_cursor_files() {
        let tree = ThemeTree::new();
        tree.write("TestTheme/cursors/pointer", &vec![0; 4 * 1024 * 1024 + 1]);
        fs::create_dir_all(tree.0.join("TestTheme/cursors/hand2")).unwrap();
        assert!(tree.load(Some("TestTheme"), CursorIcon::Pointer).is_none());
    }

    #[test]
    fn malformed_alias_does_not_hide_next_valid_alias() {
        let tree = ThemeTree::new();
        tree.write("TestTheme/cursors/pointer", b"not an Xcursor file");
        tree.cursor("TestTheme", "hand2", 1);
        assert!(tree.load(Some("TestTheme"), CursorIcon::Pointer).is_some());
    }

    #[test]
    fn resolves_all_standard_css_cursor_names() {
        let tree = ThemeTree::new();
        for (icon, name) in [
            (CursorIcon::Default, "default"),
            (CursorIcon::ContextMenu, "context-menu"),
            (CursorIcon::Help, "help"),
            (CursorIcon::Pointer, "pointer"),
            (CursorIcon::Progress, "progress"),
            (CursorIcon::Wait, "wait"),
            (CursorIcon::Cell, "cell"),
            (CursorIcon::Crosshair, "crosshair"),
            (CursorIcon::Text, "text"),
            (CursorIcon::VerticalText, "vertical-text"),
            (CursorIcon::Alias, "alias"),
            (CursorIcon::Copy, "copy"),
            (CursorIcon::Move, "move"),
            (CursorIcon::NoDrop, "no-drop"),
            (CursorIcon::NotAllowed, "not-allowed"),
            (CursorIcon::Grab, "grab"),
            (CursorIcon::Grabbing, "grabbing"),
            (CursorIcon::EResize, "e-resize"),
            (CursorIcon::NResize, "n-resize"),
            (CursorIcon::NeResize, "ne-resize"),
            (CursorIcon::NwResize, "nw-resize"),
            (CursorIcon::SResize, "s-resize"),
            (CursorIcon::SeResize, "se-resize"),
            (CursorIcon::SwResize, "sw-resize"),
            (CursorIcon::WResize, "w-resize"),
            (CursorIcon::EwResize, "ew-resize"),
            (CursorIcon::NsResize, "ns-resize"),
            (CursorIcon::NeswResize, "nesw-resize"),
            (CursorIcon::NwseResize, "nwse-resize"),
            (CursorIcon::ColResize, "col-resize"),
            (CursorIcon::RowResize, "row-resize"),
            (CursorIcon::AllScroll, "all-scroll"),
            (CursorIcon::ZoomIn, "zoom-in"),
            (CursorIcon::ZoomOut, "zoom-out"),
        ] {
            let theme = format!("Theme-{name}");
            tree.cursor(&theme, name, 1);
            assert!(tree.load(Some(&theme), icon).is_some(), "{icon:?}: {name}");
        }
    }

    #[cfg(unix)]
    #[test]
    fn permits_symlink_aliases_to_regular_files_within_theme_roots() {
        let tree = ThemeTree::new();
        tree.cursor("TestTheme", "real-cursor", 1);
        std::os::unix::fs::symlink("real-cursor", tree.0.join("TestTheme/cursors/pointer")).unwrap();
        assert!(tree.load(Some("TestTheme"), CursorIcon::Pointer).is_some());
    }

    #[cfg(unix)]
    #[test]
    fn rejects_symlink_cursor_and_index_files_outside_theme_roots() {
        let tree = ThemeTree::new();
        let outside = ThemeTree::new();
        outside.write("escape", &cursor_file(&[(32, 1)]));
        fs::create_dir_all(tree.0.join("TestTheme/cursors")).unwrap();
        std::os::unix::fs::symlink(
            outside.0.join("escape"),
            tree.0.join("TestTheme/cursors/pointer"),
        ).unwrap();
        assert!(tree.load(Some("TestTheme"), CursorIcon::Pointer).is_none());
        outside.write("index.theme", b"[Icon Theme]\nInherits=Parent\n");
        tree.cursor("Parent", "pointer", 1);
        std::os::unix::fs::symlink(
            outside.0.join("index.theme"),
            tree.0.join("TestTheme/index.theme"),
        ).unwrap();
        assert!(tree.load(Some("TestTheme"), CursorIcon::Pointer).is_none());
    }
}
