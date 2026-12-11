// SPDX-License-Identifier: GPL-3.0-or-later
//! Private offscreen readback and per-surface frosted backdrop composition.

use std::{
    any::Any,
    cell::RefCell,
    sync::{Arc, Mutex, Weak},
};

use smithay::{
    backend::{
        allocator::Fourcc,
        renderer::{
            damage::OutputDamageTracker,
            element::{
                memory::{MemoryRenderBuffer, MemoryRenderBufferRenderElement},
                texture::TextureRenderElement,
                utils::{Relocate, RelocateRenderElement},
                AsRenderElements, Element, Id, Kind, RenderElement,
            },
            gles::{GlesRenderbuffer, GlesRenderer, GlesTexture},
            pixman::PixmanRenderer,
            utils::CommitCounter,
            Color32F, ErasedContextId, ExportMem, ImportAll, ImportMem, Offscreen, Renderer, Texture,
        },
    },
    desktop::{layer_map_for_output, PopupManager},
    reexports::{pixman::Image, wayland_server::protocol::wl_surface::WlSurface},
    utils::{Buffer, Logical, Physical, Point, Rectangle, Scale, Size, Transform},
    wayland::{compositor::with_states, shell::wlr_layer::Layer},
};

use super::backdrop_origins::{region_in_physical, rescaled_region_in_physical, surface_origins};
use super::{gles_blur::GpuBlurJob, rounded_clip::ClipRenderer, Scene, SceneElement};
use crate::{
    backdrop_blur::{blur_region, clip_region_alpha, BlurParams, ClipRect},
    handlers::background_effect,
};

/// CPU-blurred raster or GPU-blurred texture; both are placed at exact physical geometry.
#[allow(clippy::large_enum_variant)]
pub enum BackdropInner<R: Renderer> {
    Raster(MemoryRenderBufferRenderElement<R>),
    Texture(TextureRenderElement<R::TextureId>),
}

macro_rules! inner {
    ($owner:expr, $e:ident => $body:expr) => {
        match &$owner.element {
            BackdropInner::Raster($e) => $body,
            BackdropInner::Texture($e) => $body,
        }
    };
}

/// A blurred raster already has physical dimensions. Keeping those dimensions
/// exact avoids rounding twice at fractional (including sub-unit) scales.
pub struct BackdropElement<R: Renderer> {
    element: BackdropInner<R>,
    geometry: Rectangle<i32, Physical>,
}

impl<R: Renderer> Element for BackdropElement<R> {
    fn id(&self) -> &Id {
        inner!(self, e => e.id())
    }
    fn current_commit(&self) -> CommitCounter {
        inner!(self, e => e.current_commit())
    }
    fn src(&self) -> Rectangle<f64, Buffer> {
        inner!(self, e => e.src())
    }
    fn geometry(&self, _: Scale<f64>) -> Rectangle<i32, Physical> {
        self.geometry
    }
    fn transform(&self) -> Transform {
        inner!(self, e => e.transform())
    }
    fn alpha(&self) -> f32 {
        inner!(self, e => e.alpha())
    }
    fn damage_since(
        &self,
        _: Scale<f64>,
        commit: Option<CommitCounter>,
    ) -> smithay::backend::renderer::utils::DamageSet<i32, Physical> {
        inner!(self, e => e.damage_since(Scale::from(1.0), commit))
    }
}

impl<R: Renderer + ImportMem> RenderElement<R> for BackdropElement<R>
where
    R::TextureId: 'static,
{
    fn draw(
        &self,
        frame: &mut R::Frame<'_, '_>,
        src: Rectangle<f64, Buffer>,
        dst: Rectangle<i32, Physical>,
        damage: &[Rectangle<i32, Physical>],
        opaque: &[Rectangle<i32, Physical>],
    ) -> Result<(), R::Error> {
        match &self.element {
            BackdropInner::Raster(element) => RenderElement::<R>::draw(element, frame, src, dst, damage, opaque),
            BackdropInner::Texture(element) => RenderElement::<R>::draw(element, frame, src, dst, damage, opaque),
        }
    }
}

/// Concrete offscreen targets stay behind this trait, so the same scene path
/// serves pixman, nested GLES and DRM GLES without adding backend type plumbing.
pub trait BackdropRenderer: Renderer + ClipRenderer {
    /// GPU-resident blur of `below` (and an optional alpha `silhouette`). `None`
    /// selects the CPU path: pixman, or a GLES driver without custom shaders.
    fn gpu_blur<E: RenderElement<Self>>(
        &mut self,
        _job: &GpuBlurJob,
        _below: &[E],
        _silhouette: Option<&E>,
    ) -> Option<Self::TextureId>
    where
        Self: Sized,
    {
        None
    }

    fn read_backdrop<E: RenderElement<Self>>(
        &mut self,
        size: Size<i32, Physical>,
        scale: f64,
        elements: &[E],
        clear: Color32F,
    ) -> Result<Vec<u8>, String>
    where
        Self: Sized;
}

fn read_target<R, T, E>(
    renderer: &mut R,
    size: Size<i32, Physical>,
    scale: f64,
    elements: &[E],
    clear: Color32F,
) -> Result<Vec<u8>, String>
where
    R: Renderer + Offscreen<T> + ExportMem,
    E: RenderElement<R>,
{
    let bytes = super::rgba_byte_len(size.w, size.h).map_err(|err| err.to_string())?;
    let mut target = renderer
        .create_buffer(
            Fourcc::Abgr8888,
            size.to_logical(1).to_buffer(1, Transform::Normal),
        )
        .map_err(|err| err.to_string())?;
    let mapping = {
        let mut framebuffer = renderer.bind(&mut target).map_err(|err| err.to_string())?;
        let mut tracker = OutputDamageTracker::new(size, scale, Transform::Normal);
        let result = tracker
            .render_output(renderer, &mut framebuffer, 0, elements, clear)
            .map_err(|err| format!("{err:?}"))?;
        result.sync.wait().map_err(|err| format!("{err:?}"))?;
        renderer
            .copy_framebuffer(
                &framebuffer,
                Rectangle::from_size(size.to_logical(1).to_buffer(1, Transform::Normal)),
                Fourcc::Abgr8888,
            )
            .map_err(|err| err.to_string())?
    };
    // Same top-down convention as capture_rgba_inner, including GLES.
    renderer
        .map_texture(&mapping)
        .map_err(|err| err.to_string())?
        .get(..bytes)
        .map(<[u8]>::to_vec)
        .ok_or_else(|| "short backdrop readback".into())
}

impl BackdropRenderer for PixmanRenderer {
    fn read_backdrop<E: RenderElement<Self>>(
        &mut self,
        size: Size<i32, Physical>,
        scale: f64,
        elements: &[E],
        clear: Color32F,
    ) -> Result<Vec<u8>, String> {
        read_target::<_, Image<'static, 'static>, _>(self, size, scale, elements, clear)
    }
}

impl BackdropRenderer for GlesRenderer {
    fn gpu_blur<E: RenderElement<Self>>(
        &mut self,
        job: &GpuBlurJob,
        below: &[E],
        silhouette: Option<&E>,
    ) -> Option<GlesTexture> {
        match super::gles_blur::blur(self, job, below, silhouette) {
            Ok(texture) => texture,
            Err(error) => {
                tracing::warn!(%error, "GPU backdrop blur failed; falling back to the CPU path");
                None
            }
        }
    }

    fn read_backdrop<E: RenderElement<Self>>(
        &mut self,
        size: Size<i32, Physical>,
        scale: f64,
        elements: &[E],
        clear: Color32F,
    ) -> Result<Vec<u8>, String> {
        read_target::<_, GlesRenderbuffer, _>(self, size, scale, elements, clear)
    }
}

/// Per-window `[[window_rule]]` blur policy for a toplevel's surface tree.
#[derive(Clone, Copy, Default)]
struct WindowBlurRule {
    blur: Option<bool>,
    /// Leading entries of the surface list that belong to the toplevel itself.
    root_surfaces: usize,
    /// Rule or inactive opacity makes an opaque client see-through.
    compositor_translucent: bool,
}

struct Candidate {
    surface: WlSurface,
    origin: Point<f64, Physical>,
    opening: Option<(Point<i32, Physical>, f64)>,
    rects: Option<Vec<Rectangle<i32, Logical>>>,
}

#[derive(PartialEq)]
struct Stamp {
    id: Id,
    commit: CommitCounter,
    geometry: Rectangle<i32, Physical>,
    src: Rectangle<f64, Buffer>,
    transform: Transform,
    alpha: f32,
}

#[derive(PartialEq)]
struct Key {
    crop: Rectangle<i32, Physical>,
    regions: Vec<Rectangle<i32, Physical>>,
    scale: f64,
    params: BlurParams,
    clear: [f32; 4],
    below: Vec<Stamp>,
    silhouette: Option<Stamp>,
    /// GPU textures are only valid inside the GL context that made them.
    context: ErasedContextId,
    /// Corner radii of the frosted outline (GPU path only; zero on the CPU path).
    radii: [i32; 4],
}

/// Stored blur result: CPU raster or a type-erased GPU texture with a stable element id.
enum Output {
    Raster(MemoryRenderBuffer),
    Texture(Box<dyn Any + Send>, Id),
}

/// A cache hit or a fresh result, typed for the renderer in use.
enum Blurred<R: Renderer> {
    Raster(MemoryRenderBuffer),
    Texture(R::TextureId, Id),
}

impl Output {
    fn typed<R: Renderer>(&self) -> Option<Blurred<R>>
    where
        R::TextureId: Clone + 'static,
    {
        match self {
            Self::Raster(buffer) => Some(Blurred::Raster(buffer.clone())),
            Self::Texture(texture, id) => texture
                .downcast_ref::<R::TextureId>()
                .map(|texture| Blurred::Texture(texture.clone(), id.clone())),
        }
    }

    fn store<R: Renderer>(blurred: &Blurred<R>) -> Self
    where
        R::TextureId: Clone + Send + 'static,
    {
        match blurred {
            Blurred::Raster(buffer) => Self::Raster(buffer.clone()),
            Blurred::Texture(texture, id) => Self::Texture(Box::new(texture.clone()), id.clone()),
        }
    }
}

struct Cached {
    key: Key,
    output: Output,
}

fn backdrop_element<R>(
    renderer: &mut R,
    crop: Rectangle<i32, Physical>,
    blurred: Blurred<R>,
    alpha: f32,
) -> Option<SceneElement<R>>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer,
    R::TextureId: Clone + Texture + Send + 'static,
{
    let element = match blurred {
        Blurred::Raster(buffer) => BackdropInner::Raster(
            MemoryRenderBufferRenderElement::from_buffer(
                renderer,
                crop.loc.to_f64(),
                &buffer,
                Some(alpha),
                None,
                None,
                Kind::Unspecified,
            )
            .ok()?,
        ),
        Blurred::Texture(texture, id) => BackdropInner::Texture(TextureRenderElement::from_static_texture(
            id,
            renderer.context_id(),
            crop.loc.to_f64(),
            texture,
            1,
            Transform::Normal,
            Some(alpha),
            None,
            None,
            None,
            Kind::Unspecified,
        )),
    };
    Some(SceneElement::Backdrop(BackdropElement { element, geometry: crop }))
}

/// Frosted outline for the GPU path: the single region, rounded when it is a
/// whole clipped window. Multi-rect regions stay on the CPU path.
fn gpu_job(
    crop: Rectangle<i32, Physical>,
    regions: &[Rectangle<i32, Physical>],
    radii: [i32; 4],
    factor: f64,
    clear: Color32F,
    params: BlurParams,
) -> Option<GpuBlurJob> {
    let [region] = regions else { return None };
    let region = region.intersection(crop)?;
    Some(GpuBlurJob {
        size: crop.size,
        scale: factor,
        clear,
        params,
        rect: Rectangle::new(region.loc - crop.loc, region.size),
        radii: radii.map(|radius| radius as f32),
    })
}

/// Single-entry cache for the Alt+Tab HUD's frosted backdrop.
#[derive(Default)]
pub struct HudBlurCache(RefCell<Option<Cached>>);

#[cfg(test)]
impl HudBlurCache {
    pub(crate) fn is_populated(&self) -> bool { self.0.borrow().is_some() }
}

/// Surface-owned storage is freed on wl_surface destruction. A small LRU also
/// bounds multi-output/config variants; no client buffers are retained here.
#[derive(Default)]
struct Cache(Vec<Cached>);

const CACHE_BUDGET: usize = 64 * 1024 * 1024;
thread_local! {
    // Weak handles impose one LRU byte budget across the render thread's
    // surfaces without extending any wl_surface lifetime.
    static CACHES: RefCell<Vec<Weak<Mutex<Cache>>>> = const { RefCell::new(Vec::new()) };
}

fn cache_bytes(cache: &Cache) -> usize {
    cache
        .0
        .iter()
        .map(|entry| entry.key.crop.size.w as usize * entry.key.crop.size.h as usize * 4)
        .sum()
}

fn trim_caches(current: &Arc<Mutex<Cache>>, budget: usize) {
    CACHES.with(|registry| {
        let mut registry = registry.borrow_mut();
        let current = Arc::downgrade(current);
        registry.retain(|entry| entry.strong_count() > 0 && !entry.ptr_eq(&current));
        registry.push(current);
        let mut bytes: usize = registry
            .iter()
            .filter_map(Weak::upgrade)
            .filter_map(|cache| cache.lock().ok().map(|cache| cache_bytes(&cache)))
            .sum();
        for cache in registry.iter().filter_map(Weak::upgrade) {
            if bytes <= budget {
                break;
            }
            if let Ok(mut cache) = cache.lock() {
                while bytes > budget && !cache.0.is_empty() {
                    let entry = cache.0.remove(0);
                    bytes = bytes.saturating_sub(
                        entry.key.crop.size.w as usize * entry.key.crop.size.h as usize * 4,
                    );
                }
            }
        }
    });
}

fn mask_regions(
    pixels: &mut [u8],
    crop: Rectangle<i32, Physical>,
    regions: &[Rectangle<i32, Physical>],
) {
    let width = crop.size.w as usize;
    let mut coverage = vec![false; width * crop.size.h as usize];
    for rect in regions.iter().filter_map(|rect| rect.intersection(crop)) {
        let left = (rect.loc.x - crop.loc.x) as usize;
        let top = (rect.loc.y - crop.loc.y) as usize;
        for y in top..top + rect.size.h as usize {
            coverage[y * width + left..y * width + left + rect.size.w as usize].fill(true);
        }
    }
    for (pixel, covered) in pixels.chunks_exact_mut(4).zip(coverage) {
        if !covered {
            pixel.fill(0);
        } else {
            // MemoryRenderBuffer imports premultiplied RGBA. Preserve optional
            // rounded alpha coverage for future panel integration as well.
            let alpha = u16::from(pixel[3]);
            for channel in &mut pixel[..3] {
                *channel = ((u16::from(*channel) * alpha + 127) / 255) as u8;
            }
        }
    }
}

fn filter_padding(params: BlurParams) -> i32 {
    let radius = i32::from(params.radius);
    let passes = i32::from(params.passes);
    if radius >= 4 {
        ((radius + 1) / 2) * 2 * passes + 2
    } else {
        radius * passes
    }
}

fn padded_crop(
    rect: Rectangle<i32, Physical>,
    output: Rectangle<i32, Physical>,
    padding: i32,
) -> Option<Rectangle<i32, Physical>> {
    let rect = rect.intersection(output)?;
    let x = rect.loc.x.saturating_sub(padding).max(output.loc.x);
    let y = rect.loc.y.saturating_sub(padding).max(output.loc.y);
    let right = rect
        .loc
        .x
        .checked_add(rect.size.w)?
        .saturating_add(padding)
        .min(output.loc.x.checked_add(output.size.w)?);
    let bottom = rect
        .loc
        .y
        .checked_add(rect.size.h)?
        .saturating_add(padding)
        .min(output.loc.y.checked_add(output.size.h)?);
    Some(Rectangle::new(
        (x, y).into(),
        (right.checked_sub(x)?, bottom.checked_sub(y)?).into(),
    ))
}

fn candidates<R>(renderer: &mut R, scene: &Scene<'_>, scale: Scale<f64>) -> Vec<(Id, Candidate)>
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer,
    R::TextureId: Clone + Texture + Send + 'static,
{
    let automatic = scene
        .focus_ring
        .as_ref()
        .is_some_and(|(_, config, _)| config.blur_layer_surfaces);
    let origin = scene
        .space
        .output_geometry(scene.output)
        .map_or_else(|| scene.output.current_location(), |area| area.loc);
    let mut result = Vec::new();
    let mut collect = |surfaces: Vec<(WlSurface, Point<f64, Physical>)>,
                       raw: Vec<super::Element<R>>,
                       auto: bool,
                       opening: Option<(Point<i32, Physical>, f64)>,
                       rule: WindowBlurRule| {
        for (index, (surface, origin)) in surfaces.into_iter().enumerate() {
            let id = Id::from_wayland_resource(&surface);
            let Some(element) = raw.iter().find(|element| element.id() == &id) else {
                continue;
            };
            // `[[window_rule]] blur` governs the toplevel's own surface tree,
            // not its popups.
            let rule_blur = if index < rule.root_surfaces { rule.blur } else { None };
            if rule_blur == Some(false) {
                continue;
            }
            let rule_auto = rule_blur == Some(true);
            let auto = auto || rule_auto;
            let explicit = background_effect::surface_has_blur_override(&surface);
            let rects = background_effect::surface_blur_rects(&surface);
            // An active explicit object (including a null/empty region) is
            // authoritative over shell heuristics.
            if explicit && !background_effect::surface_has_blur(&surface) {
                continue;
            }
            if !explicit && !auto {
                continue;
            }
            let geometry = element.geometry(scale);
            // Compositor-side opacity is applied after these probe elements,
            // so a rule-blurred window with `opacity < 1` is still see-through.
            if !explicit && element.alpha() >= 1.0 && !(rule_auto && rule.compositor_translucent) {
                let local = Rectangle::from_size(geometry.size);
                if local
                    .subtract_rects(element.opaque_regions(scale))
                    .is_empty()
                {
                    continue;
                }
            }
            result.push((
                id,
                Candidate {
                    surface,
                    origin,
                    opening,
                    rects,
                },
            ));
        }
    };
    let map = layer_map_for_output(scene.output);
    for layer in map.layers() {
        let Some(geometry) = map.layer_geometry(layer) else {
            continue;
        };
        let location = (geometry.loc + origin).to_physical_precise_round(scale);
        let mut surfaces = surface_origins(layer.wl_surface(), location, scale);
        for (popup, offset) in PopupManager::popups_for_surface(layer.wl_surface()) {
            let offset = (offset - popup.geometry().loc).to_physical_precise_round(scale);
            surfaces.extend(surface_origins(
                popup.wl_surface(),
                location + offset,
                scale,
            ));
        }
        let raw = layer.render_elements::<super::Element<R>>(renderer, location, scale, 1.0);
        collect(
            surfaces,
            raw,
            automatic && layer.layer() != Layer::Background,
            None,
            WindowBlurRule::default(),
        );
    }
    for window in scene.windows.iter().chain(scene.fullscreen.iter()) {
        let (Some(offset), Some(mut location)) = (
            super::scene_window_offset(scene, window),
            scene.space.element_location(window),
        ) else {
            continue;
        };
        let Some(x) = location
            .x
            .checked_add(crate::shell::viewport_render_offset(window, offset))
            .and_then(|x| x.checked_add(super::incoming_glide(scene, window).0))
        else {
            continue;
        };
        location.x = x;
        let Some(render_location) = super::native_root(location, window.geometry().loc, scale) else {
            continue;
        };
        let Some(toplevel) = window.toplevel() else {
            continue;
        };
        let opening = super::scene_opening_pose(scene, window, location, scale);
        let mut surfaces = surface_origins(toplevel.wl_surface(), render_location, scale);
        let root_surfaces = surfaces.len();
        for (popup, offset) in PopupManager::popups_for_surface(toplevel.wl_surface()) {
            let offset = (window.geometry().loc + offset - popup.geometry().loc)
                .to_physical_precise_round(scale);
            surfaces.extend(surface_origins(
                popup.wl_surface(),
                render_location + offset,
                scale,
            ));
        }
        let fullscreen = scene.fullscreen.contains(window);
        let inactive = scene
            .focus_ring
            .as_ref()
            .filter(|(_, _, focused)| focused.as_ref() != Some(window))
            .map_or(1.0, |(_, appearance, _)| appearance.inactive_opacity);
        let rule = WindowBlurRule {
            blur: if fullscreen { None } else { crate::shell::window_rule_blur(window) },
            root_surfaces: root_surfaces.min(surfaces.len()),
            compositor_translucent: crate::shell::window_rule_opacity(window) < 1.0 || inactive < 1.0,
        };
        collect(
            surfaces,
            window.render_elements::<super::Element<R>>(renderer, render_location, scale, 1.0),
            false,
            opening,
            rule,
        );
    }
    result
}

/// Blur remains inside the same transformed/cropped client pixels as its
/// surface. Compositor-owned titlebars and depth effects never request blur.
fn surface_regions<R>(element: &SceneElement<R>, candidate: &Candidate, scale: Scale<f64>,
    output: Rectangle<i32, Physical>) -> Option<Vec<Rectangle<i32, Physical>>>
where R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer, R::TextureId: 'static {
    if !matches!(element, SceneElement::Surface(_) | SceneElement::Clipped(_) | SceneElement::Scaled(_)
        | SceneElement::SsdClient(_) | SceneElement::SsdOverlay(_) | SceneElement::Rounded(_)) { return None; }
    let visible = element.geometry(scale);
    Some(if let Some(rects) = &candidate.rects {
        rects.iter().filter_map(|rect| {
            let rect = match (element, candidate.opening) {
                (SceneElement::Scaled(_) | SceneElement::SsdClient(_) | SceneElement::SsdOverlay(_) | SceneElement::Rounded(_), Some((center, factor))) =>
                    rescaled_region_in_physical(*rect, candidate.origin, scale, center, factor),
                _ => region_in_physical(*rect, candidate.origin, scale),
            }?;
            rect.intersection(visible)?.intersection(output)
        }).collect()
    } else { visible.intersection(output).into_iter().collect() })
}

/// Insert from back to front. Each offscreen read sees the already processed
/// suffix only: never the requesting surface, higher windows, or the cursor.
pub(super) fn compose<R>(renderer: &mut R, scene: &Scene<'_>, elements: &mut Vec<SceneElement<R>>)
where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer + BackdropRenderer,
    R::TextureId: Clone + Texture + Send + 'static,
{
    // This guard precedes surface inspection, cached pixels and readback. Locked
    // scenes cannot sample the desktop even before a locker supplies a buffer.
    if scene.lock.is_some() {
        return;
    }
    let Some((paint, appearance, _)) = scene.focus_ring.as_ref() else {
        return;
    };
    // Consumed every frame so a stale drop zone can never frost a later scene.
    let drop_panel = paint.effects.drop_panel.borrow_mut().take();
    if !appearance.blur_enabled {
        return;
    }
    let Some(mode) = scene.output.current_mode() else {
        return;
    };
    let factor = scene.output.current_scale().fractional_scale();
    let scale = Scale::from(factor);
    let origin = scene
        .space
        .output_geometry(scene.output)
        .map_or_else(|| scene.output.current_location(), |area| area.loc)
        .to_physical_precise_round(scale);
    let output = Rectangle::new(
        origin,
        scene.output.current_transform().transform_size(mode.size),
    );
    let candidates = candidates(renderer, scene, scale);
    let params = BlurParams {
        radius: appearance.blur_radius,
        passes: appearance.blur_passes,
        noise: appearance.blur_noise,
        saturation: appearance.blur_saturation,
        brightness: appearance.blur_brightness,
    };
    for index in (0..elements.len()).rev() {
        let Some((_, candidate)) = candidates.iter().find(|(id, _)| id == elements[index].id())
        else {
            continue;
        };
        let visible = elements[index].geometry(scale);
        let Some(regions) = surface_regions(&elements[index], candidate, scale, output) else { continue; };
        let Some(bounds) = regions.iter().copied().reduce(|a, b| a.merge(b)) else {
            continue;
        };
        // A multipass filter's support extends beyond one radius.
        let Some(crop) = padded_crop(bounds, output, filter_padding(params)) else {
            continue;
        };
        // Bound allocations even for a maliciously large output configuration.
        if super::rgba_byte_len(crop.size.w, crop.size.h).map_or(true, |n| n > 64 * 1024 * 1024) {
            continue;
        }
        let below = elements[index + 1..]
            .iter()
            .filter(|element| element.geometry(scale).intersection(crop).is_some())
            .map(|element| Stamp {
                id: element.id().clone(),
                commit: element.current_commit(),
                geometry: element.geometry(scale),
                src: element.src(),
                transform: element.transform(),
                alpha: element.alpha(),
            })
            .collect();
        let color = scene.clear_color();
        // A clipped window frosts exactly its rounded content: the outline is
        // only applied when the single blur region is the whole clip rectangle.
        let radii = match (&elements[index], regions.as_slice()) {
            (SceneElement::Rounded(clip), [region]) => {
                let origin = visible.loc + clip.spec().rect.loc;
                if Rectangle::new(origin, clip.spec().rect.size) == *region {
                    clip.spec().clamped_radii()
                } else {
                    [0; 4]
                }
            }
            _ => [0; 4],
        };
        let key = Key {
            crop,
            regions,
            scale: factor,
            params,
            clear: [color.r(), color.g(), color.b(), color.a()],
            below,
            context: renderer.context_id().erased(),
            radii,
            silhouette: candidate.rects.is_none().then(|| Stamp {
                id: elements[index].id().clone(),
                commit: elements[index].current_commit(),
                geometry: visible,
                src: elements[index].src(),
                transform: elements[index].transform(),
                alpha: elements[index].alpha(),
            }),
        };
        let buffer = with_states(&candidate.surface, |states| {
            states
                .data_map
                .insert_if_missing_threadsafe(|| Arc::new(Mutex::new(Cache::default())));
            let handle = states.data_map.get::<Arc<Mutex<Cache>>>()?.clone();
            let mut cache = handle.lock().ok()?;
            if let Some(index) = cache.0.iter().position(|entry| entry.key == key) {
                let cached = cache.0.remove(index);
                let blurred = cached.output.typed::<R>();
                cache.0.push(cached);
                if let Some(blurred) = blurred {
                    return Some((handle.clone(), blurred));
                }
                // A texture from another renderer type: rebuild below.
                cache.0.pop();
            }
            let offset: Point<i32, Physical> =
                (crop.loc.x.checked_neg()?, crop.loc.y.checked_neg()?).into();
            let relocated: Vec<_> = elements[index + 1..]
                .iter()
                .map(|element| {
                    RelocateRenderElement::from_element(element, offset, Relocate::Relative)
                })
                .collect();
            // GPU path: the backdrop never leaves the GPU. Static frames hit
            // the cache above and run no shader pass at all.
            let gpu = gpu_job(crop, &key.regions, key.radii, factor, color, params).and_then(|job| {
                let surface = key.silhouette.is_some().then(|| {
                    RelocateRenderElement::from_element(&elements[index], offset, Relocate::Relative)
                });
                renderer.gpu_blur(&job, &relocated, surface.as_ref())
            });
            if let Some(texture) = gpu {
                let blurred = Blurred::<R>::Texture(texture, Id::new());
                if cache.0.len() >= 2 {
                    cache.0.remove(0);
                }
                cache.0.push(Cached { output: Output::store(&blurred), key });
                return Some((handle.clone(), blurred));
            }
            let width = crop.size.w as usize;
            let height = crop.size.h as usize;
            // Automatic shell policy follows the client's actual silhouette:
            // an invisible fullscreen shell container must not frost the desktop.
            // Explicit protocol rectangles intentionally override pixel alpha.
            let silhouette = if key.silhouette.is_some() {
                let surface = RelocateRenderElement::from_element(
                    &elements[index],
                    offset,
                    Relocate::Relative,
                );
                Some(
                    renderer
                        .read_backdrop(
                            crop.size,
                            factor,
                            &[surface],
                            Color32F::new(0.0, 0.0, 0.0, 0.0),
                        )
                        .ok()?,
                )
            } else {
                None
            };
            let mut pixels = if silhouette
                .as_ref()
                .is_some_and(|pixels| pixels.chunks_exact(4).all(|pixel| pixel[3] == 0))
            {
                vec![0; width * height * 4]
            } else {
                let rgba = renderer
                    .read_backdrop(crop.size, factor, &relocated, color)
                    .ok()?;
                blur_region(&rgba, width, height, params)
            };
            if pixels.len() != width * height * 4 {
                return None;
            }
            if !clip_region_alpha(
                &mut pixels,
                width,
                height,
                ClipRect {
                    x: (bounds.loc.x - crop.loc.x) as usize,
                    y: (bounds.loc.y - crop.loc.y) as usize,
                    width: bounds.size.w as usize,
                    height: bounds.size.h as usize,
                },
                0.0,
            ) {
                return None;
            }
            mask_regions(&mut pixels, crop, &key.regions);
            if let Some(silhouette) = silhouette {
                for (pixel, mask) in pixels.chunks_exact_mut(4).zip(silhouette.chunks_exact(4)) {
                    if mask[3] == 0 {
                        pixel.fill(0);
                    }
                }
            }
            let buffer = MemoryRenderBuffer::from_slice(
                &pixels,
                Fourcc::Abgr8888,
                (crop.size.w, crop.size.h),
                1,
                Transform::Normal,
                None,
            );
            if cache.0.len() >= 2 {
                cache.0.remove(0);
            }
            let blurred = Blurred::<R>::Raster(buffer);
            cache.0.push(Cached { output: Output::store(&blurred), key });
            Some((handle.clone(), blurred))
        });
        if let Some((cache, blurred)) = buffer {
            trim_caches(&cache, CACHE_BUDGET);
            if let Some(element) = backdrop_element(renderer, crop, blurred, elements[index].alpha()) {
                elements.insert(index + 1, element);
            }
        }
    }
    // The drag-snap drop zone frosts the desktop beneath its lavender glass.
    compose_hud(renderer, scene, elements, drop_panel, &paint.effects.drop_blur,
        appearance.corner_radius.max(12), 1.0, factor, scale, output, params);
    if let Some((_, paint)) = scene.switcher.as_ref() {
        let panel = paint.panel.borrow().clone();
        compose_hud(renderer, scene, elements, panel, &paint.blur, crate::switcher::PANEL_RADIUS, 1.0, factor, scale, output, params);
    }
    if let Some((_, paint, opacity)) = scene.osd.as_ref() {
        let pill = paint.pill.borrow().clone();
        compose_hud(renderer, scene, elements, pill, &paint.blur, crate::osd::RADIUS, *opacity, factor, scale, output, params);
    }
}

/// Frost the desktop behind the Alt+Tab panel: read everything below the
/// panel element, blur it and clip it to the panel's rounded silhouette.
#[allow(clippy::too_many_arguments)]
fn compose_hud<R>(
    renderer: &mut R,
    scene: &Scene<'_>,
    elements: &mut Vec<SceneElement<R>>,
    panel: Option<(Id, Rectangle<i32, Logical>)>,
    blur: &HudBlurCache,
    panel_radius: i32,
    opacity: f32,
    factor: f64,
    scale: Scale<f64>,
    output: Rectangle<i32, Physical>,
    params: BlurParams,
) where
    R: Renderer + ImportAll + ImportMem + crate::render::rounded_clip::ClipRenderer + BackdropRenderer,
    R::TextureId: Clone + Texture + Send + 'static,
{
    let Some((id, rect)) = panel else { return; };
    let Some(index) = elements.iter().position(|element| element.id() == &id) else { return; };
    let Some(full) = super::preview_physical_rect(rect, scale) else { return; };
    let Some(bounds) = full.intersection(output) else { return; };
    let Some(crop) = padded_crop(bounds, output, filter_padding(params)) else { return; };
    if super::rgba_byte_len(crop.size.w, crop.size.h).map_or(true, |n| n > 64 * 1024 * 1024) {
        return;
    }
    let below: Vec<Stamp> = elements[index + 1..]
        .iter()
        .filter(|element| element.geometry(scale).intersection(crop).is_some())
        .map(|element| Stamp {
            id: element.id().clone(),
            commit: element.current_commit(),
            geometry: element.geometry(scale),
            src: element.src(),
            transform: element.transform(),
            alpha: element.alpha(),
        })
        .collect();
    let color = scene.clear_color();
    let hud_radius = (f64::from(panel_radius) * factor).round() as i32;
    let key = Key {
        crop,
        regions: vec![full],
        scale: factor,
        params,
        clear: [color.r(), color.g(), color.b(), color.a()],
        below,
        silhouette: None,
        context: renderer.context_id().erased(),
        radii: [hud_radius; 4],
    };
    let mut cache = blur.0.borrow_mut();
    let hit = cache.as_ref().filter(|cached| cached.key == key).and_then(|cached| cached.output.typed::<R>());
    let blurred = match hit {
        Some(blurred) => blurred,
        None => {
            let Some(offset) = crop.loc.x.checked_neg().zip(crop.loc.y.checked_neg()) else { return; };
            let offset: Point<i32, Physical> = offset.into();
            let relocated: Vec<_> = elements[index + 1..]
                .iter()
                .map(|element| RelocateRenderElement::from_element(element, offset, Relocate::Relative))
                .collect();
            let gpu = gpu_job(crop, &key.regions, key.radii, factor, color, params)
                .and_then(|job| renderer.gpu_blur(&job, &relocated, None));
            if let Some(texture) = gpu {
                let blurred = Blurred::<R>::Texture(texture, Id::new());
                *cache = Some(Cached { output: Output::store(&blurred), key });
                blurred
            } else {
            let (width, height) = (crop.size.w as usize, crop.size.h as usize);
            let Ok(rgba) = renderer.read_backdrop(crop.size, factor, &relocated, color) else { return; };
            let mut pixels = blur_region(&rgba, width, height, params);
            if pixels.len() != width * height * 4 {
                return;
            }
            let (cx, cy) = (
                f64::from(full.loc.x) + f64::from(full.size.w) / 2.0,
                f64::from(full.loc.y) + f64::from(full.size.h) / 2.0,
            );
            let (hw, hh) = (f64::from(full.size.w) / 2.0, f64::from(full.size.h) / 2.0);
            let radius = f64::from(panel_radius) * factor;
            for (i, pixel) in pixels.chunks_exact_mut(4).enumerate() {
                let x = f64::from(crop.loc.x) + (i % width) as f64 + 0.5;
                let y = f64::from(crop.loc.y) + (i / width) as f64 + 0.5;
                let d = f64::from(crate::window_effects::rounded_rect_sdf(
                    (x - cx) as f32, (y - cy) as f32, hw as f32, hh as f32, radius as f32));
                let cover = (0.5 - d).clamp(0.0, 1.0);
                let alpha = f64::from(pixel[3]) * cover;
                for channel in &mut pixel[..3] {
                    *channel = (f64::from(*channel) * alpha / 255.0).round() as u8;
                }
                pixel[3] = alpha.round() as u8;
            }
            let buffer = MemoryRenderBuffer::from_slice(
                &pixels, Fourcc::Abgr8888, (crop.size.w, crop.size.h), 1, Transform::Normal, None);
            let blurred = Blurred::<R>::Raster(buffer);
            *cache = Some(Cached { output: Output::store(&blurred), key });
            blurred
            }
        }
    };
    drop(cache);
    if let Some(element) = backdrop_element(renderer, crop, blurred, opacity) {
        elements.insert(index + 1, element);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use smithay::utils::{Physical, Rectangle};

    #[test]
    fn ssd_backdrop_uses_combined_opening_pivot_and_never_blurs_chrome_or_root_overflow() {
        let mut server = crate::test_support::TestServer::new();
        let mut client = server.connect();
        let window = server.ssd_window(&mut client, 200, 160);
        window.xdg.set_window_geometry(10, 50, 180, 100);
        window.surface.commit();
        server.roundtrip(&mut client);
        server.state.space.map_element(window.window.clone(), (100, 100), false);
        let cursor = super::super::CursorPaint::default();
        let thumbnails = super::super::ThumbnailPaint::default();
        let titlebars = crate::ssd::Titlebars::default();
        let mut scene = Scene {
            output: &server.state.output, space: &server.state.space,
            usable: Rectangle::from_size((800, 600).into()), viewport_offset: 0,
            strip_settle_offsets: vec![], strip_preview: None, close_frames: vec![],
            window_fades: Default::default(), windows: vec![&window.window], fullscreen: vec![],
            lock: None, cursor: None, named_cursor: None, cursor_paint: &cursor,
            cursor_size: 24, cursor_theme: None, dnd_icon: None, previews: [None, None], switcher: None, osd: None, drop_preview: None, zoom: None,
            assist_cards: vec![], thumbnail_paint: &thumbnails, overview: None, overview_exit: None,
            wallpaper: None, focus_ring: None, ssd_titlebars: Some(&titlebars), ssd_hover: None,
        };
        scene.window_fades.entering.push((window.window.clone(), 0.1));
        let mut renderer = PixmanRenderer::new().unwrap();
        for (factor, expected_center) in [(1.0, (190, 134)), (1.25, (238, 168)), (1.5, (285, 201)), (2.0, (380, 268))] {
            let scale = Scale::from(factor);
            let opening = super::super::scene_opening_pose(&scene, &window.window, (100, 100).into(), scale);
            assert_eq!(opening.unwrap().0, expected_center.into(), "SSD pivot includes the titlebar");
            let root = super::super::native_root((100, 100).into(), (10, 50).into(), scale).unwrap();
            let candidate = Candidate {
                surface: window.server_surface.clone(), origin: root.to_f64(), opening,
                rects: Some(vec![Rectangle::new((-100, -100).into(), (500, 500).into())]),
            };
            let surfaces = super::super::scene_window_elements(&mut renderer, &scene, &window.window, scale, 1.0);
            let element = surfaces.iter().find(|element| matches!(element, SceneElement::SsdClient(_))).unwrap();
            let output = Rectangle::new((0, 0).into(), (1600, 1200).into());
            assert_eq!(surface_regions(element, &candidate, scale, output), Some(vec![element.geometry(scale)]),
                "explicit blur rectangles must clip to the posed client, excluding its root-buffer overflow");
            let mut chrome = Vec::new();
            super::super::append_live_titlebar(&mut renderer, &mut chrome, &scene, &window.window,
                scale, 1.0, Some(element.geometry(scale)));
            let chrome = chrome.iter().find(|element| matches!(element, SceneElement::Titlebar(_))).unwrap();
            assert!(surface_regions(chrome, &candidate, scale, output).is_none(), "chrome never becomes a blur candidate");
            assert_eq!(chrome.geometry(scale).loc.y + chrome.geometry(scale).size.h, element.geometry(scale).loc.y);
        }
    }

    #[test]
    fn backdrop_raster_keeps_exact_physical_geometry_at_every_scale() {
        let mut renderer = PixmanRenderer::new().unwrap();
        let geometry = Rectangle::new((-13, 7).into(), (5, 9).into());
        let buffer = MemoryRenderBuffer::from_slice(
            &[255; 5 * 9 * 4],
            Fourcc::Abgr8888,
            (5, 9),
            1,
            Transform::Normal,
            None,
        );
        let element = BackdropElement {
            element: BackdropInner::Raster(
                MemoryRenderBufferRenderElement::from_buffer(
                    &mut renderer,
                    geometry.loc.to_f64(),
                    &buffer,
                    None,
                    None,
                    None,
                    Kind::Unspecified,
                )
                .unwrap(),
            ),
            geometry,
        };
        for scale in [0.5, 0.75, 1.0, 1.25, 1.5, 2.0] {
            assert_eq!(element.geometry(Scale::from(scale)), geometry);
        }
    }

    #[test]
    fn scanline_mask_preserves_disjoint_regions_and_premultiplies_alpha() {
        let crop = Rectangle::new((-5, 10).into(), (4, 2).into());
        let mut pixels = [200, 100, 50, 128].repeat(8);
        mask_regions(
            &mut pixels,
            crop,
            &[
                Rectangle::new((-7, 10).into(), (3, 2).into()),
                Rectangle::new((-2, 11).into(), (2, 1).into()),
            ],
        );
        assert_eq!(
            pixels,
            [
                100, 50, 25, 128, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 100, 50, 25, 128, 0, 0, 0, 0,
                0, 0, 0, 0, 100, 50, 25, 128,
            ]
        );
    }

    #[test]
    fn padded_crop_clamps_to_output_and_rejects_invisible_regions() {
        let output = Rectangle::<i32, Physical>::new((-100, 20).into(), (200, 100).into());
        let panel = Rectangle::new((-95, 25).into(), (40, 20).into());
        assert_eq!(
            padded_crop(panel, output, 12),
            Some(Rectangle::new((-100, 20).into(), (57, 37).into()))
        );
        assert_eq!(
            padded_crop(
                Rectangle::new((200, 20).into(), (20, 20).into()),
                output,
                12
            ),
            None
        );
    }

    #[test]
    fn static_backdrop_reuses_buffer_and_lower_damage_invalidates_it_while_lock_stays_black() {
        use crate::test_support::TestServer;
        use wayland_protocols_wlr::layer_shell::v1::client::zwlr_layer_shell_v1::Layer as ClientLayer;
        let mut server = TestServer::new();
        server.state.config.appearance.blur_radius = 4;
        server.state.config.appearance.blur_passes = 1;
        server.state.config.appearance.blur_noise = 0.0;
        server.state.config.appearance.blur_saturation = 1.0;
        server.state.config.appearance.blur_brightness = 1.0;
        let mut client = server.connect();
        let qh = client.queue.handle();
        let compositor = client.data.compositor.as_ref().unwrap().clone();
        let shell = client.data.layer_shell.as_ref().unwrap().clone();
        let mut surfaces = Vec::new();
        let mut roles = Vec::new();
        let mut buffers = Vec::new();
        for (layer, color) in [
            (ClientLayer::Background, 0xffff0000),
            (ClientLayer::Overlay, 0x40404040),
        ] {
            let surface = compositor.create_surface(&qh, ());
            let role = shell.get_layer_surface(
                &surface,
                client.data.output.as_ref(),
                layer,
                "blur-cache".into(),
                &qh,
                (),
            );
            role.set_size(80, 60);
            role.set_exclusive_zone(-1);
            surface.commit();
            server.roundtrip(&mut client);
            let serial = client
                .data
                .layer_configures
                .iter()
                .rev()
                .find(|(candidate, _, _, _)| candidate == &role)
                .unwrap()
                .1;
            role.ack_configure(serial);
            let buffer = server.buffer_color(&client, 80, 60, color);
            surface.attach(Some(&buffer), 0, 0);
            surface.damage_buffer(0, 0, 80, 60);
            surface.commit();
            server.roundtrip(&mut client);
            surfaces.push(surface);
            roles.push(role);
            buffers.push(buffer);
        }
        let glass = server.surface(&client, &surfaces[1]);
        let cached_id = || {
            with_states(&glass, |states| {
                let cache = states
                    .data_map
                    .get::<Arc<Mutex<Cache>>>()
                    .unwrap()
                    .lock()
                    .unwrap();
                let cached = cache.0.last().unwrap();
                let Output::Raster(buffer) = &cached.output else { panic!("pixman caches rasters") };
                let mut renderer = PixmanRenderer::new().unwrap();
                MemoryRenderBufferRenderElement::from_buffer(
                    &mut renderer,
                    (0.0, 0.0),
                    buffer,
                    None,
                    None,
                    None,
                    Kind::Unspecified,
                )
                .unwrap()
                .id()
                .clone()
            })
        };
        let red = server.screenshot_pixels();
        let first_id = cached_id();
        assert_eq!(server.screenshot_pixels(), red);
        assert_eq!(
            cached_id(),
            first_id,
            "steady frames must reuse the render buffer identity"
        );
        let cache = with_states(&glass, |states| {
            states.data_map.get::<Arc<Mutex<Cache>>>().unwrap().clone()
        });
        trim_caches(&cache, 0);
        assert!(
            cache.lock().unwrap().0.is_empty(),
            "the shared byte budget must evict cached rasters"
        );
        assert_eq!(
            server.screenshot_pixels(),
            red,
            "eviction must preserve rendered pixels"
        );
        let first_id = cached_id();
        let blue_buffer = server.buffer_color(&client, 80, 60, 0xff0000ff);
        surfaces[0].attach(Some(&blue_buffer), 0, 0);
        surfaces[0].damage_buffer(0, 0, 80, 60);
        surfaces[0].commit();
        server.roundtrip(&mut client);
        let blue = server.screenshot_pixels();
        assert_ne!(
            blue, red,
            "the real underlying commit must change glass pixels"
        );
        assert_ne!(
            cached_id(),
            first_id,
            "backdrop damage must invalidate the cached filter"
        );
        let _lock = client.data.lock_manager.as_ref().unwrap().lock(&qh, ());
        server.roundtrip(&mut client);
        let locked = server.screenshot_pixels();
        assert!(
            locked.chunks_exact(4).all(|pixel| pixel == [0, 0, 0, 255]),
            "pending lock must render opaque black even with populated desktop blur caches"
        );
        drop((roles, buffers, blue_buffer));
    }
}
