// SPDX-License-Identifier: MIT
use super::*;
use image::Rgba;

struct Picture(PathBuf);
impl Drop for Picture {
    fn drop(&mut self) { let _ = fs::remove_file(&self.0); }
}
fn saved(name: &str, data: &[u8]) -> Picture {
    let path = env::temp_dir().join(format!("mm-preview-{}-{name}", std::process::id()));
    fs::write(&path, data).unwrap();
    Picture(path)
}
fn encoded(image: RgbaImage, format: ImageFormat) -> Vec<u8> {
    let mut data = Cursor::new(Vec::new());
    let image = DynamicImage::ImageRgba8(image);
    if format == ImageFormat::Jpeg { DynamicImage::from(image.into_rgb8()).write_to(&mut data, format) } else { image.write_to(&mut data, format) }.unwrap();
    data.into_inner()
}

#[test]
fn text_is_clipped_and_must_be_plain() {
    let show = |data: &[u8]| { let file = saved("t", data); preview(&File::open(&file.0).unwrap(), Kind::Text) };
    assert_eq!(show(b"\xef\xbb\xbfa\r\nb\rc").unwrap(), json!({"kind":"text","text":"a\nb\nc","truncated":false}));
    let long = show("가\n".repeat(5000).as_bytes()).unwrap();
    assert_eq!((long["text"].as_str().unwrap().lines().count(), &long["truncated"]), (24, &json!(true)));
    for bad in [&b"\xff"[..], b"a\0", "a\u{202e}".as_bytes()] { assert!(show(bad).is_err()); }
    assert_eq!(decode("가".as_bytes().split_at(2).0, true), Some(""));
    assert_eq!(decode("가".as_bytes().split_at(2).0, false), None);
}

#[test]
fn pictures_are_small_upright_and_of_their_own_format() {
    let wide = RgbaImage::from_fn(1600, 400, |x, _| if x < 800 { Rgba([255, 0, 0, 255]) } else { Rgba([0, 0, 255, 0]) });
    let file = saved("p", &encoded(wide, ImageFormat::Png));
    let shown = preview(&File::open(&file.0).unwrap(), Kind::Image(ImageFormat::Png)).unwrap();
    assert_eq!((&shown["width"], &shown["height"]), (&json!(1600), &json!(400)));
    assert!(preview(&File::open(&file.0).unwrap(), Kind::Image(ImageFormat::Jpeg)).is_err());
    let reader = || ImageReader::new(BufReader::new(File::open(&file.0).unwrap())).with_guessed_format().unwrap();
    let (small, _) = thumbnail(reader(), 1_000_000, 320).unwrap();
    assert_eq!(small.dimensions(), (320, 80));
    // The invisible blue does not bleed across the edge.
    assert!(small.pixels().all(|pixel| pixel[3] == 0 || pixel[2] == 0));
    assert_eq!(thumbnail(reader(), 1000, 320).unwrap_err(), Unreadable::Large);
    // Orientation 6: stored sideways.
    let mut jpeg = encoded(RgbaImage::from_pixel(40, 20, Rgba([9, 9, 9, 255])), ImageFormat::Jpeg);
    let exif = b"\xff\xe1\x00\x22Exif\0\0MM\0*\0\0\0\x08\0\x01\x01\x12\0\x03\0\0\0\x01\0\x06\0\0\0\0\0\0";
    jpeg.splice(2..2, exif.iter().copied());
    let file = saved("j", &jpeg);
    let shown = preview(&File::open(&file.0).unwrap(), Kind::Image(ImageFormat::Jpeg)).unwrap();
    assert_eq!((&shown["width"], &shown["height"]), (&json!(20), &json!(40)));
}

#[test]
fn a_broken_pdf_is_refused_before_it_is_rendered() {
    let file = saved("pdf", b"not a pdf");
    assert!(preview(&File::open(&file.0).unwrap(), Kind::Pdf).is_err());
    let mut png = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR\0\0\0\x10\0\0\0\x20\x08\0\0\0\0".to_vec();
    png.extend(b"\0\0\0\0IEND\xaeB`\x82");
    assert_eq!(png_size(&png), Some((16, 32)));
    png.pop();
    assert_eq!(png_size(&png), None);
}

#[test]
fn colours_are_readable_distinct_and_from_visible_pixels() {
    let image = RgbaImage::from_fn(40, 10, |x, _| match x { 0..=19 => Rgba([200, 30, 60, 255]), 20..=33 => Rgba([30, 60, 200, 255]), _ => Rgba([0, 255, 0, 20]) });
    let found = palette(&image).unwrap();
    let choices = found["alternatives"].as_array().unwrap();
    assert_eq!((choices.len(), &found["method"], &found["accent"]), (2, &json!("hct"), &choices[0]["accent"]));
    let parse = |text: &Value| { let text = text.as_str().unwrap(); [1, 3, 5].map(|at| u8::from_str_radix(&text[at..at + 2], 16).unwrap()) };
    for choice in choices {
        let contrast = (luminance(parse(&choice["tint"])) + 0.05) / (luminance(parse(&choice["accent"])) + 0.05);
        assert!(contrast >= 4.5, "{choice} {contrast}");
    }
    assert!(palette(&RgbaImage::new(4, 4)).is_none());
    assert_eq!(palette(&RgbaImage::from_pixel(4, 4, Rgba([128, 128, 128, 255]))).unwrap()["alternatives"].as_array().unwrap().len(), 1);
    let file = saved("c", &encoded(image, ImageFormat::Png));
    assert_eq!(palette_file(&crate::capture::file_uri(&file.0)).unwrap(), found);
    assert!(palette_file("https://x/a.png").is_err() && palette_file("file:///dev/zero").is_err());
}
