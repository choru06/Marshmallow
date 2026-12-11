// SPDX-License-Identifier: GPL-3.0-or-later
//! Compositor-owned close textures. No wl_buffer or client surface survives
//! in a closed animation. Capture is deliberately limited to close/unmap,
//! not every frame, and may fail without affecting the protocol lifecycle.

use smithay::{
    backend::{allocator::Fourcc, renderer::{
        damage::OutputDamageTracker,
        element::{surface::WaylandSurfaceRenderElement, memory::MemoryRenderBufferRenderElement,
            texture::{TextureBuffer, TextureRenderElement}, AsRenderElements, Kind, RenderElement},
        gles::{GlesRenderer, GlesTexture},
        pixman::{PixmanRenderer, PixmanTexture},
        Color32F, ImportAll, ImportMem, Offscreen, Renderer, Texture,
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

/// Borrowed only while capturing; closed frames retain no client handle.
#[derive(Clone, Copy)]
pub struct CloseDecoration<'a> {
    pub titlebars: &'a crate::ssd::Titlebars,
    pub appearance: &'a crate::focus_ring::AppearanceConfig,
    pub active: bool,
    pub hovered: Option<crate::ssd::SsdButton>,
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

fn capture_target<R, T>(renderer: &mut R, window: &Window, size: Size<i32, Logical>,
    decoration: Option<CloseDecoration<'_>>) -> Result<T, String>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer + Offscreen<T>,
    R::TextureId: Clone + Texture + Send + 'static,
{
    let decoration = decoration.filter(|_| crate::ssd::window_has_ssd(window, crate::shell::window_is_fullscreen(window)));
    let title_height = if decoration.is_some() { crate::ssd::TITLEBAR_HEIGHT } else { 0 };
    let capture_size = Size::from((size.w, size.h.checked_add(title_height).ok_or("snapshot height overflow")?));
    if !snapshot_size_allowed(capture_size) { return Err("close texture exceeds budget".into()); }
    // The local texture is rendered at one pixel per logical pixel. The
    // output pass scales it to the current fractional output scale.
    let origin = window.geometry().loc;
    let location: Point<i32, Physical> = (origin.x.checked_neg().ok_or("snapshot x overflow")?,
        origin.y.checked_neg().and_then(|y| y.checked_add(title_height)).ok_or("snapshot y overflow")?).into();
    let elements = window.render_elements::<WaylandSurfaceRenderElement<R>>(renderer, location, Scale::from(1.0), 1.0);
    if elements.is_empty() { return Err("no live surface to capture".into()); }
    if let Some(decoration) = decoration {
        let title = crate::shell::title_and_app_id(window).0;
        let maximized = crate::shell::window_is_maximized(window);
        use smithay::reexports::wayland_protocols::xdg::shell::server::xdg_toplevel::State;
        let tiled = window.toplevel().is_some_and(|toplevel| {
            let states = toplevel.current_state().states;
            states.contains(State::TiledLeft) || states.contains(State::TiledRight)
                || states.contains(State::TiledTop) || states.contains(State::TiledBottom)
        });
        let appearance = decoration.appearance;
        let radius = if maximized || (tiled && appearance.inner_gap == 0 && appearance.outer_gap == 0) {
            0
        } else { appearance.corner_radius };
        let bar = decoration.titlebars.with_buffer(usize::MAX, &title, size.w, 1, radius,
            decoration.active, maximized, decoration.hovered, |buffer|
                MemoryRenderBufferRenderElement::from_buffer(renderer, Point::default(), buffer, None,
                    None, Some((size.w, title_height).into()), Kind::Unspecified))
            .ok_or("cannot rasterize close titlebar")?.map_err(|err| err.to_string())?;
        let root = window.toplevel().ok_or("SSD requires a Wayland toplevel")?;
        let root_id = smithay::backend::renderer::element::Id::from_wayland_resource(root.wl_surface());
        let client_clip = Rectangle::new((0, title_height).into(), size.to_physical(1));
        let mut bar = Some(bar);
        let mut scene: Vec<crate::render::SceneElement<R>> = Vec::with_capacity(elements.len() + 1);
        for element in elements {
            if smithay::backend::renderer::element::Element::id(&element) == &root_id {
                if let Some(bar) = bar.take() { scene.push(crate::render::SceneElement::Label(bar)); }
                if let Some(element) = smithay::backend::renderer::element::utils::CropRenderElement::from_element(
                    element, Scale::from(1.0), client_clip) {
                    scene.push(crate::render::SceneElement::Clipped(element));
                }
            } else { scene.push(crate::render::SceneElement::Surface(element)); }
        }
        if let Some(bar) = bar { scene.push(crate::render::SceneElement::Label(bar)); }
        render_snapshot_target(renderer, capture_size, &scene)
    } else {
        render_snapshot_target(renderer, size, &elements)
    }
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
    pub fn capture_gles(renderer: &mut GlesRenderer, window: &Window, size: Size<i32, Logical>,
        decoration: Option<CloseDecoration<'_>>) -> Result<Self, String> {
        let texture: GlesTexture = capture_target(renderer, window, size, decoration)?;
        Ok(Self::Gles(TextureBuffer::from_texture(renderer, texture, 1, Transform::Normal, None)))
    }

    pub fn capture_pixman(renderer: &mut PixmanRenderer, window: &Window, size: Size<i32, Logical>,
        decoration: Option<CloseDecoration<'_>>) -> Result<Self, String> {
        let image: Image<'static, 'static> = capture_target(renderer, window, size, decoration)?;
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
    fn closed_ssd_texture_keeps_chrome_and_client_after_window_is_destroyed() {
        use smithay::backend::renderer::{Bind, ExportMem};
        let mut server = crate::test_support::TestServer::new();
        let mut client = server.connect();
        let window = server.ssd_window(&mut client, 160, 90);
        let titlebars = crate::ssd::Titlebars::default();
        let appearance = crate::focus_ring::AppearanceConfig::default();
        let decoration = CloseDecoration { titlebars: &titlebars, appearance: &appearance,
            active: true, hovered: None };
        let mut renderer = PixmanRenderer::new().unwrap();
        let texture = CloseTexture::capture_pixman(&mut renderer, &window.window, (160, 90).into(), Some(decoration)).unwrap();
        window.toplevel.destroy();
        window.xdg.destroy();
        window.surface.destroy();
        server.roundtrip(&mut client);
        drop(window);
        let rect = Rectangle::new((20, 10).into(), (160, 122).into());
        let frame = CloseFrame { texture, rect, alpha: 0.5 };
        let element = renderer.close_element(&frame, Scale::from(1.0)).unwrap();
        let mut output: Image<'static, 'static> = renderer.create_buffer(Fourcc::Abgr8888, (200, 150).into()).unwrap();
        let mapping = {
            let mut fb = renderer.bind(&mut output).unwrap();
            let mut tracker = OutputDamageTracker::new((200, 150), 1.0, Transform::Normal);
            tracker.render_output(&mut renderer, &mut fb, 0, &[element], Color32F::BLACK).unwrap();
            renderer.copy_framebuffer(&fb, Rectangle::from_size((200, 150).into()), Fourcc::Abgr8888).unwrap()
        };
        let pixels = renderer.map_texture(&mapping).unwrap();
        let at = |x: usize, y: usize| &pixels[(y * 200 + x) * 4..][..4];
        let chrome = at(100, 25);
        assert!((115..=129).contains(&chrome[0]) && chrome[0] != chrome[1], "pastel chrome survives closure and fades once");
        assert!((126..=129).contains(&at(100, 70)[0]), "client follows the 32px titlebar");
        assert_eq!(at(10, 25), &[0, 0, 0, 255]);
    }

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
