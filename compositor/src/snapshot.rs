// SPDX-License-Identifier: GPL-3.0-or-later
//! Compositor-owned close textures. No wl_buffer or client surface survives
//! in a closed animation. Capture is deliberately limited to close/unmap,
//! not every frame, and may fail without affecting the protocol lifecycle.

use smithay::{
    backend::{allocator::Fourcc, renderer::{
        damage::OutputDamageTracker,
        element::{surface::WaylandSurfaceRenderElement, texture::{TextureBuffer, TextureRenderElement}, AsRenderElements, Kind, RenderElement},
        gles::{GlesRenderer, GlesTexture},
        pixman::{PixmanRenderer, PixmanTexture},
        Color32F, ImportAll, Offscreen, Renderer, Texture,
    }},
    desktop::Window,
    reexports::pixman::Image,
    utils::{Logical, Physical, Point, Rectangle, Scale, Size, Transform},
};

pub const MAX_CLOSE_SNAPSHOTS: usize = 3;
const MAX_SNAPSHOT_BYTES: u64 = 32 * 1024 * 1024;

pub fn snapshot_size_allowed(size: Size<i32, Logical>) -> bool {
    size.w > 0 && size.h > 0
        && u64::try_from(size.w).ok().zip(u64::try_from(size.h).ok())
            .and_then(|(w, h)| w.checked_mul(h)?.checked_mul(4))
            .is_some_and(|bytes| bytes <= MAX_SNAPSHOT_BYTES)
}

/// The renderer's own storage, not an imported client buffer.
#[derive(Clone)]
pub enum CloseTexture {
    Gles(TextureBuffer<GlesTexture>),
    Pixman(TextureBuffer<PixmanTexture>),
}

#[derive(Clone)]
pub struct CloseFrame {
    pub texture: CloseTexture,
    pub rect: Rectangle<i32, Logical>,
    pub alpha: f32,
}

/// Scale around the center, using checked integer endpoints. Never enlarge
/// beyond the captured content; small windows retain at least one pixel.
pub fn close_rect(rect: Rectangle<i32, Logical>, progress: f32) -> Option<Rectangle<i32, Logical>> {
    if !progress.is_finite() || !snapshot_size_allowed(rect.size) { return None; }
    rect.loc.x.checked_add(rect.size.w)?;
    rect.loc.y.checked_add(rect.size.h)?;
    // Linear time progress in; the ease-out curve lives in `wm::animation`.
    let factor = f64::from(crate::wm::animation::close_scale(progress));
    let w = (f64::from(rect.size.w) * factor).round().max(1.0) as i32;
    let h = (f64::from(rect.size.h) * factor).round().max(1.0) as i32;
    let x = rect.loc.x.checked_add((rect.size.w - w) / 2)?;
    let y = rect.loc.y.checked_add((rect.size.h - h) / 2)?;
    x.checked_add(w)?;
    y.checked_add(h)?;
    Some(Rectangle::new((x, y).into(), (w, h).into()))
}

fn capture_target<R, T>(renderer: &mut R, window: &Window, size: Size<i32, Logical>) -> Result<T, String>
where
    R: Renderer + ImportAll + Offscreen<T>,
    R::TextureId: Clone + Texture + 'static,
{
    if !snapshot_size_allowed(size) { return Err("close texture exceeds budget".into()); }
    // The local texture is rendered at one pixel per logical pixel. The
    // output pass scales it to the current fractional output scale.
    let origin = window.geometry().loc;
    let location: Point<i32, Physical> = (origin.x.checked_neg().ok_or("snapshot x overflow")?,
        origin.y.checked_neg().ok_or("snapshot y overflow")?).into();
    let elements = window.render_elements::<WaylandSurfaceRenderElement<R>>(renderer, location, Scale::from(1.0), 1.0);
    if elements.is_empty() { return Err("no live surface to capture".into()); }
    render_snapshot_target(renderer, size, &elements)
}

fn render_snapshot_target<R, T, E>(renderer: &mut R, size: Size<i32, Logical>, elements: &[E]) -> Result<T, String>
where
    R: Renderer + Offscreen<T>,
    E: RenderElement<R>,
{
    if !snapshot_size_allowed(size) { return Err("close texture exceeds budget".into()); }
    let physical: Size<i32, Physical> = (size.w, size.h).into();
    let mut target = renderer.create_buffer(Fourcc::Abgr8888, size.to_buffer(1, Transform::Normal))
        .map_err(|err| err.to_string())?;
    {
        let mut framebuffer = renderer.bind(&mut target).map_err(|err| err.to_string())?;
        let mut tracker = OutputDamageTracker::new(physical, 1.0, Transform::Normal);
        let result = tracker.render_output(renderer, &mut framebuffer, 0, elements, Color32F::new(0.0, 0.0, 0.0, 0.0))
            .map_err(|err| format!("{err:?}"))?;
        // Complete sampling before the original client can release/reuse
        // its buffers. The new target has independent storage.
        result.sync.wait().map_err(|err| format!("{err:?}"))?;
    }
    Ok(target)
}

impl CloseTexture {
    pub fn capture_gles(renderer: &mut GlesRenderer, window: &Window, size: Size<i32, Logical>) -> Result<Self, String> {
        let texture: GlesTexture = capture_target(renderer, window, size)?;
        Ok(Self::Gles(TextureBuffer::from_texture(renderer, texture, 1, Transform::Normal, None)))
    }

    pub fn capture_pixman(renderer: &mut PixmanRenderer, window: &Window, size: Size<i32, Logical>) -> Result<Self, String> {
        let image: Image<'static, 'static> = capture_target(renderer, window, size)?;
        Ok(Self::Pixman(TextureBuffer::from_texture(renderer, PixmanTexture::from(image), 1, Transform::Normal, None)))
    }
}

/// Each renderer accepts only its own texture variant. Stable buffer IDs
/// allow the output damage tracker to invalidate both old and new bounds.
pub trait SnapshotRenderer: Renderer + crate::render::backdrop::BackdropRenderer {
    fn close_texture<'a>(&self, texture: &'a CloseTexture) -> Option<&'a TextureBuffer<Self::TextureId>>;

    fn close_element(&self, frame: &CloseFrame, scale: Scale<f64>) -> Option<TextureRenderElement<Self::TextureId>>
    where Self::TextureId: Clone + Texture {
        let buffer = self.close_texture(&frame.texture)?;
        Some(TextureRenderElement::from_texture_buffer(
            frame.rect.loc.to_f64().to_physical(scale), buffer, Some(frame.alpha),
            None, Some(frame.rect.size), Kind::Unspecified))
    }
}

impl SnapshotRenderer for GlesRenderer {
    fn close_texture<'a>(&self, texture: &'a CloseTexture) -> Option<&'a TextureBuffer<GlesTexture>> {
        match texture { CloseTexture::Gles(texture) => Some(texture), _ => None }
    }
}

impl SnapshotRenderer for PixmanRenderer {
    fn close_texture<'a>(&self, texture: &'a CloseTexture) -> Option<&'a TextureBuffer<PixmanTexture>> {
        match texture { CloseTexture::Pixman(texture) => Some(texture), _ => None }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn close_texture_budget_rejects_large_and_invalid_dimensions() {
        assert!(snapshot_size_allowed((3840, 2160).into()));
        assert!(snapshot_size_allowed((4096, 2048).into()));
        assert!(!snapshot_size_allowed((4096, 2049).into()));
        assert!(!snapshot_size_allowed((i32::MAX, i32::MAX).into()));
        assert!(!snapshot_size_allowed((0, 10).into()));
        let mut invalid_size = Size::from((0, 10));
        invalid_size.w = -1;
        assert!(!snapshot_size_allowed(invalid_size));
    }

    #[test]
    fn pixman_snapshot_renders_independent_content_with_alpha_and_scale() {
        use smithay::backend::renderer::{element::{solid::SolidColorRenderElement, Id}, utils::CommitCounter, Bind, ExportMem};
        let mut renderer = PixmanRenderer::new().unwrap();
        let size: Size<i32, Logical> = (40, 20).into();
        let image: Image<'static, 'static> = {
            let elements = [
                SolidColorRenderElement::new(Id::new(), Rectangle::new((0, 0).into(), (20, 20).into()),
                    CommitCounter::default(), Color32F::new(1.0, 0.0, 0.0, 1.0), Kind::Unspecified),
                SolidColorRenderElement::new(Id::new(), Rectangle::new((20, 0).into(), (20, 20).into()),
                    CommitCounter::default(), Color32F::new(0.0, 0.0, 1.0, 1.0), Kind::Unspecified),
            ];
            render_snapshot_target(&mut renderer, size, &elements).unwrap()
        }; // source elements are gone
        let texture = CloseTexture::Pixman(TextureBuffer::from_texture(&renderer, PixmanTexture::from(image), 1, Transform::Normal, None));
        let frame = CloseFrame { texture, rect: Rectangle::new((10, 5).into(), (32, 16).into()), alpha: 0.5 };
        let element = renderer.close_element(&frame, Scale::from(1.0)).unwrap();
        let mut output: Image<'static, 'static> = renderer.create_buffer(Fourcc::Abgr8888, (64, 32).into()).unwrap();
        let mapping = {
            let mut framebuffer = renderer.bind(&mut output).unwrap();
            let mut tracker = OutputDamageTracker::new((64, 32), 1.0, Transform::Normal);
            tracker.render_output(&mut renderer, &mut framebuffer, 0, &[element], Color32F::new(0.0, 0.0, 0.0, 1.0)).unwrap();
            renderer.copy_framebuffer(&framebuffer, Rectangle::from_size((64, 32).into()), Fourcc::Abgr8888).unwrap()
        };
        let bytes = renderer.map_texture(&mapping).unwrap();
        let pixel = |x: usize, y: usize| &bytes[(y * 64 + x) * 4..(y * 64 + x + 1) * 4];
        let red = pixel(15, 10);
        let blue = pixel(35, 10);
        assert!((126..=129).contains(&red[0]) && red[1] == 0 && red[2] == 0);
        assert!((126..=129).contains(&blue[2]) && blue[0] == 0 && blue[1] == 0);
        assert_eq!(pixel(5, 10), &[0, 0, 0, 255]);
        assert_eq!(pixel(45, 10), &[0, 0, 0, 255]);
    }

    #[test]
    fn close_shrink_preserves_center_and_stays_inside_capture() {
        for (w, h) in [(1, 1), (301, 199), (3840, 2160)] {
            let rect = Rectangle::new((-47, -19).into(), (w, h).into());
            let mut previous = rect;
            for step in 0..=100 {
                let current = close_rect(rect, step as f32 / 100.0).unwrap();
                assert!(current.size.w <= previous.size.w && current.size.h <= previous.size.h);
                assert!(current.loc.x >= rect.loc.x && current.loc.y >= rect.loc.y);
                assert!((2 * current.loc.x + current.size.w - 2 * rect.loc.x - w).abs() <= 1);
                assert!((2 * current.loc.y + current.size.h - 2 * rect.loc.y - h).abs() <= 1);
                assert!(current.loc.x + current.size.w <= rect.loc.x + w);
                assert!(current.loc.y + current.size.h <= rect.loc.y + h);
                previous = current;
            }
        }
        assert!(close_rect(Rectangle::new((i32::MAX, 0).into(), (10, 10).into()), 0.0).is_none());
        assert!(close_rect(Rectangle::new((0, 0).into(), (10, 10).into()), f32::NAN).is_none());
    }
}
