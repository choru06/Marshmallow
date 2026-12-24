// SPDX-License-Identifier: MIT
//! Small previews of an already opened and checked file, and colour suggestions
//! from a picture, as in recent_files.py and session_extras.py. Only new pixels
//! leave this module: never the source's EXIF, ICC profile or comments.
use super::{cam16::{luminance, Cam, Rgb}, file_search::{extension, fold, unsafe_char}, shell_helpers::{home, refusal, run_tool, which, Refusal, Reply},
            snap_zones::{stamp, Stamp}};
use crate::capture::{base64, image_patterns, local_uri, request_file, request_image, Fail, PORTAL_TIMEOUT};
use image::{imageops::{self, FilterType}, metadata::Orientation, DynamicImage, ImageDecoder, ImageFormat, ImageReader, RgbaImage};
use serde_json::{json, Value};
use std::{collections::HashMap, env, fs::{self, File, OpenOptions}, io::{self, BufReader, Cursor, Read}, os::{fd::AsRawFd,
          unix::{fs::{FileExt, MetadataExt, OpenOptionsExt}, process::CommandExt}}, path::{Path, PathBuf}, process::{Command, Stdio}, time::Duration};

/// A message for the user.
pub(super) type Preview<T> = Result<T, &'static str>;
const MAX_BYTES: u64 = 16 * 1024 * 1024;
const MAX_PNG: usize = 512 * 1024;
const EDGE: u32 = 320;

// ---- opening -------------------------------------------------------------------

/// The object at `path` without opening it for I/O, so that a replaced FIFO or
/// device is never opened just to discover that it changed.
pub(super) fn pin(path: &Path, flags: i32) -> io::Result<File> {
    OpenOptions::new().read(true).custom_flags(libc::O_PATH | flags).open(path)
}

/// The pinned object's contents.
pub(super) fn reopen(pinned: &File) -> io::Result<File> {
    OpenOptions::new().read(true).custom_flags(libc::O_NONBLOCK).open(format!("/proc/self/fd/{}", pinned.as_raw_fd()))
}

/// A regular file that nothing can execute.
pub(super) fn document(info: &fs::Metadata) -> bool { info.is_file() && info.mode() & 0o111 == 0 }

/// Open the file at `path` if it still is what `before` observed.
pub(super) fn open_checked(path: &Path, before: &Stamp) -> io::Result<Option<File>> {
    let pinned = pin(path, libc::O_NOFOLLOW)?;
    if stamp(&pinned.metadata()?) != *before { return Ok(None); }
    let stream = reopen(&pinned)?;
    Ok((stamp(&stream.metadata()?) == *before).then_some(stream))
}

// ---- previews ------------------------------------------------------------------

#[derive(Clone, Copy, PartialEq)]
pub(super) enum Kind { Text, Image(ImageFormat), Pdf }

pub(super) fn kind(name: &str) -> Option<Kind> {
    Some(match fold(extension(name)).as_str() {
        ".txt" | ".md" | ".csv" | ".log" => Kind::Text,
        ".png" => Kind::Image(ImageFormat::Png),
        ".jpg" | ".jpeg" => Kind::Image(ImageFormat::Jpeg),
        ".webp" => Kind::Image(ImageFormat::WebP),
        ".pdf" => Kind::Pdf,
        _ => return None,
    })
}

pub(super) fn too_large(kind: Kind, size: u64) -> bool { kind != Kind::Text && size > MAX_BYTES }

pub(super) fn preview(stream: &File, kind: Kind) -> Preview<Value> {
    match kind {
        Kind::Text => text(stream),
        Kind::Image(format) => picture(stream, format),
        Kind::Pdf => pdf(stream),
    }
}

/// UTF-8 without its byte order mark; a cut last character is ignored if `truncated`.
pub(super) fn decode(data: &[u8], truncated: bool) -> Option<&str> {
    let text = match std::str::from_utf8(data) {
        Ok(text) => text,
        Err(error) if truncated && error.error_len().is_none() => std::str::from_utf8(&data[..error.valid_up_to()]).ok()?,
        Err(_) => return None,
    };
    Some(text.strip_prefix('\u{feff}').unwrap_or(text))
}

fn text(stream: &File) -> Preview<Value> {
    const LIMIT: usize = 8192;
    let mut data = Vec::new();
    let read = stream.take(LIMIT as u64 + 1).read_to_end(&mut data).map_err(|_| "파일을 미리 볼 수 없습니다. 파일을 직접 여세요.")?;
    let truncated = read > LIMIT;
    data.truncate(LIMIT);
    let text = decode(&data, truncated).ok_or("파일을 미리 볼 수 없습니다. 파일을 직접 여세요.")?.replace("\r\n", "\n").replace('\r', "\n");
    if text.chars().any(|c| unsafe_char(c) && c != '\t' && c != '\n') { return Err("일반 UTF-8 텍스트 파일만 미리 볼 수 있습니다."); }
    let end = text.char_indices().nth(2048).map_or(text.len(), |(at, _)| at);
    let clipped = text[..end].split('\n').take(24).collect::<Vec<_>>().join("\n");
    Ok(json!({"kind": "text", "text": clipped, "truncated": truncated || clipped != text}))
}

fn picture(stream: &File, format: ImageFormat) -> Preview<Value> {
    const BROKEN: &str = "이미지를 미리 볼 수 없습니다. 파일을 직접 여세요.";
    let mut reader = ImageReader::new(BufReader::new(stream));
    reader.set_format(format);
    let (thumbnail, (width, height)) = thumbnail(reader, 12_000_000, EDGE).map_err(|large| match large {
        Unreadable::Large => "이미지가 너무 큽니다. 파일을 직접 여세요.",
        Unreadable::Broken => BROKEN,
    })?;
    let mut png = Cursor::new(Vec::new());
    thumbnail.write_to(&mut png, ImageFormat::Png).map_err(|_| BROKEN)?;
    let png = png.into_inner();
    if png.len() > MAX_PNG { return Err("미리보기 크기를 초과했습니다. 파일을 직접 여세요."); }
    Ok(json!({"kind": "image", "png": base64(&png), "width": width, "height": height}))
}

fn pdf(stream: &File) -> Preview<Value> {
    const BROKEN: &str = "PDF를 미리 볼 수 없습니다. 파일을 직접 여세요.";
    let mut magic = [0; 5];
    if stream.read_exact_at(&mut magic, 0).is_err() || magic != *b"%PDF-" {
        return Err("PDF 형식을 확인할 수 없습니다. 파일을 직접 여세요.");
    }
    let mut command = Command::new(which("pdftoppm").ok_or("PDF 미리보기 도구가 없습니다. 파일을 직접 여세요.")?);
    // The checked descriptor is its stdin: never a path or a command from the document.
    command.args(["-f", "1", "-l", "1", "-scale-to", "320", "-singlefile", "-png", "-"])
        .stdin(Stdio::from(stream.try_clone().map_err(|_| BROKEN)?));
    // SAFETY: setrlimit only, with owned values.
    unsafe {
        command.pre_exec(|| {
            for (key, limit) in [(libc::RLIMIT_AS, 512 << 20), (libc::RLIMIT_CPU, 2), (libc::RLIMIT_CORE, 0)] {
                let mut current = libc::rlimit { rlim_cur: 0, rlim_max: 0 };
                if libc::getrlimit(key, &mut current) != 0 { return Err(io::Error::last_os_error()); }
                let bound: libc::rlim_t = current.rlim_max.min(current.rlim_cur).min(limit);
                if libc::setrlimit(key, &libc::rlimit { rlim_cur: bound, rlim_max: bound }) != 0 { return Err(io::Error::last_os_error()); }
            }
            Ok(())
        });
    }
    let Some((0, png)) = run_tool(command, Duration::from_secs(3), MAX_PNG) else { return Err(BROKEN) };
    let (width, height) = png_size(&png).ok_or("PDF 미리보기를 확인하지 못했습니다. 파일을 직접 여세요.")?;
    if !(1..=EDGE).contains(&width) || !(1..=EDGE).contains(&height) {
        return Err("PDF 미리보기 크기를 확인하지 못했습니다. 파일을 직접 여세요.");
    }
    Ok(json!({"kind": "pdf", "png": base64(&png), "width": width, "height": height}))
}

fn png_size(png: &[u8]) -> Option<(u32, u32)> {
    let whole = (33..=MAX_PNG).contains(&png.len()) && png.starts_with(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR")
        && png.ends_with(b"\0\0\0\0IEND\xaeB`\x82");
    let number = |at: usize| Some(u32::from_be_bytes(png.get(at..at + 4)?.try_into().ok()?));
    if whole { Some((number(16)?, number(20)?)) } else { None }
}

// ---- pictures ------------------------------------------------------------------

#[derive(Debug, PartialEq)]
enum Unreadable { Large, Broken }

/// The upright picture inside an `edge` square, and its full upright size.
fn thumbnail<R: io::BufRead + io::Seek>(reader: ImageReader<R>, max_pixels: u64, edge: u32) -> Result<(RgbaImage, (u32, u32)), Unreadable> {
    let mut decoder = reader.into_decoder().map_err(|_| Unreadable::Broken)?;
    let (width, height) = decoder.dimensions();
    if width == 0 || height == 0 || u64::from(width) * u64::from(height) > max_pixels { return Err(Unreadable::Large); }
    let orientation = decoder.orientation().unwrap_or(Orientation::NoTransforms);
    let image = DynamicImage::from_decoder(decoder).map_err(|_| Unreadable::Broken)?;
    let mut small = DynamicImage::ImageRgba8(shrink(image, edge));
    small.apply_orientation(orientation);
    let turned = matches!(orientation, Orientation::Rotate90 | Orientation::Rotate270 | Orientation::Rotate90FlipH | Orientation::Rotate270FlipH);
    Ok((small.into_rgba8(), if turned { (height, width) } else { (width, height) }))
}

fn shrink(image: DynamicImage, edge: u32) -> RgbaImage {
    let (width, height) = (image.width(), image.height());
    let alpha = image.color().has_alpha();
    let mut image = image.into_rgba8();
    if width <= edge && height <= edge { return image; }
    let scale = f64::from(edge) / f64::from(width.max(height));
    let fit = |side: u32, times: u32| ((f64::from(side) * scale).round().max(1.0) as u32 * times).min(side);
    // Transparent pixels must not bleed their hidden colour into visible ones.
    if alpha {
        for pixel in image.pixels_mut() {
            let a = u16::from(pixel[3]);
            for channel in &mut pixel.0[..3] { *channel = ((u16::from(*channel) * a + 127) / 255) as u8; }
        }
    }
    // A cheap average first: the good filter only has to do the last step.
    if width.max(height) > edge * 4 { image = imageops::thumbnail(&image, fit(width, 4), fit(height, 4)); }
    let mut small = imageops::resize(&image, fit(width, 1), fit(height, 1), FilterType::CatmullRom);
    if alpha {
        for pixel in small.pixels_mut() {
            let a = u32::from(pixel[3]).max(1);
            for channel in &mut pixel.0[..3] { *channel = ((u32::from(*channel) * 255 + a / 2) / a).min(255) as u8; }
        }
    }
    small
}

// ---- colour suggestions --------------------------------------------------------

const NO_PALETTE: Refusal = refusal("unavailable", "");

fn hex(rgb: Rgb) -> String { format!("#{:02X}{:02X}{:02X}", rgb[0], rgb[1], rgb[2]) }

/// A light surface and an accent that stays readable on it.
fn pair(cam: &Cam, hue: f64, chroma: f64) -> Value {
    let chroma = chroma.clamp(0.0, 48.0);
    let tint = cam.solve(hue, (chroma * 0.55).min(22.0), 92.0);
    let accent = |tone| cam.solve(hue, chroma, tone);
    let readable = |rgb: &Rgb| (luminance(tint) + 0.05) / (luminance(*rgb) + 0.05) >= 4.5;
    let accent = [40.0, 35.0, 30.0].map(accent).into_iter().find(readable).unwrap_or_else(|| accent(25.0));
    json!({"accent": hex(accent), "tint": hex(tint)})
}

/// Up to three clearly different hue families, the most present first.
fn palette(image: &RgbaImage) -> Option<Value> {
    #[derive(Clone, Copy, Default)]
    struct Family { weight: f64, x: f64, y: f64, chroma: f64 }
    let cam = Cam::new();
    let (mut families, mut neutral, mut seen) = ([Family::default(); 24], 0.0, HashMap::new());
    for pixel in image.pixels() {
        let [r, g, b, a] = pixel.0;
        if a < 160 { continue; }
        let [hue, chroma, tone] = *seen.entry([r, g, b]).or_insert_with(|| cam.hct([r, g, b]));
        let opacity = f64::from(a) / 255.0;
        if chroma < 8.0 || !(5.0..=97.0).contains(&tone) { neutral += 0.1 * opacity; continue; }
        let weight = opacity * (0.1 + (chroma / 80.0).min(1.0) * (1.0 - (2.0 * tone / 100.0 - 1.0).abs()));
        let family = &mut families[(hue / 15.0) as usize % 24];
        family.weight += weight;
        family.x += weight * hue.to_radians().cos();
        family.y += weight * hue.to_radians().sin();
        family.chroma += weight * chroma;
    }
    let mut ranked: Vec<usize> = (0..24).filter(|at| families[*at].weight > 0.0).collect();
    ranked.sort_by(|a, b| families[*b].weight.total_cmp(&families[*a].weight).then(a.cmp(b)));
    let mut choices = Vec::new();
    match ranked.first().map(|best| families[*best].weight) {
        None if neutral == 0.0 => return None,
        None => choices.push(pair(&cam, 0.0, 0.0)),
        Some(peak) => {
            let mut selected: Vec<usize> = Vec::new();
            for at in ranked.into_iter().take_while(|at| families[*at].weight >= peak * 0.12) {
                if choices.len() == 3 { break; }
                if selected.iter().any(|other| { let gap = at.abs_diff(*other); gap.min(24 - gap) < 3 }) { continue; }
                selected.push(at);
                let Family { weight, x, y, chroma } = families[at];
                choices.push(pair(&cam, y.atan2(x).to_degrees(), chroma / weight));
            }
            if choices.len() < 3 && neutral >= peak * 0.35 { choices.push(pair(&cam, 0.0, 0.0)); }
        }
    }
    Some(json!({"accent": choices[0]["accent"], "tint": choices[0]["tint"], "alternatives": choices, "method": "hct"}))
}

/// Suggest colours from one explicitly chosen picture.
fn image_palette(path: &Path) -> Option<Value> {
    // A chosen link is followed, but only to a regular file.
    let pinned = pin(path, 0).ok()?;
    let info = pinned.metadata().ok()?;
    if !info.is_file() || info.size() > 64 * 1024 * 1024 { return None; }
    let before = stamp(&info);
    let stream = reopen(&pinned).ok()?;
    let unchanged = || stream.metadata().is_ok_and(|info| stamp(&info) == before);
    if !unchanged() { return None; }
    let reader = ImageReader::new(BufReader::new(&stream)).with_guessed_format().ok()?;
    if !matches!(reader.format()?, ImageFormat::Png | ImageFormat::Jpeg | ImageFormat::WebP | ImageFormat::Bmp | ImageFormat::Gif) { return None; }
    let (small, _) = thumbnail(reader, 20_000_000, 64).ok()?;
    let result = palette(&small)?;
    (unchanged() && fs::metadata(path).is_ok_and(|info| stamp(&info) == before)).then_some(result)
}

pub(super) fn palette_file(uri: &str) -> Reply<Value> {
    local_uri(uri).and_then(|path| image_palette(&path)).ok_or(NO_PALETTE)
}

/// One picture chosen by the user: the portal, or Zenity where no portal runs.
/// Never a second window after a refusal or timeout.
pub(super) fn pick_image(title: &str, svg: bool) -> io::Result<PathBuf> {
    pick(title, "Images", &image_patterns(svg), |address| request_image(address, title, svg, PORTAL_TIMEOUT))
}

/// One file matching `patterns`, chosen the same way as a picture.
pub(super) fn pick_file(title: &str, label: &str, patterns: &[String]) -> io::Result<PathBuf> {
    pick(title, label, patterns, |address| request_file(address, title, label, patterns, PORTAL_TIMEOUT))
}

/// NotFound when nothing can ask, Interrupted when the user cancelled.
fn pick(title: &str, label: &str, patterns: &[String], portal: impl FnOnce(Option<&str>) -> Result<PathBuf, Fail>) -> io::Result<PathBuf> {
    let address = env::var("DBUS_SESSION_BUS_ADDRESS").ok();
    match portal(address.as_deref()) {
        Ok(path) => return Ok(path),
        Err(Fail::Refused("unavailable", _)) => (),
        Err(Fail::Cancelled) => return Err(io::ErrorKind::Interrupted.into()),
        Err(_) => return Err(io::ErrorKind::Other.into()),
    }
    let mut command = Command::new(which("zenity").ok_or(io::ErrorKind::NotFound)?);
    command.args(["--file-selection", &format!("--title={title}"), &format!("--filename={}/", home().unwrap_or_default().display()),
                  &format!("--file-filter={label} | {}", patterns.join(" "))]).stdin(Stdio::null());
    let chosen = match run_tool(command, Duration::from_secs(100), 8192) {
        Some((0, raw)) => String::from_utf8(raw).ok(),
        // Zenity exits 1 when its window is closed or cancelled.
        Some((1, _)) => return Err(io::ErrorKind::Interrupted.into()),
        _ => None,
    };
    let path = chosen.as_deref().map(|text| text.strip_suffix('\n').unwrap_or(text)).filter(|text| !text.chars().any(|c| c.is_ascii_control()));
    path.map(PathBuf::from).filter(|path| path.is_absolute()).ok_or_else(|| io::ErrorKind::Other.into())
}

pub(super) fn palette_pick() -> Reply<Value> {
    pick_image("사진에서 색 추천", false).ok().and_then(|path| image_palette(&path)).ok_or(NO_PALETTE)
}

#[cfg(test)]
#[path = "file_preview_tests.rs"]
mod tests;
