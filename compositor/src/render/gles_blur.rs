// SPDX-License-Identifier: GPL-3.0-or-later
//! GPU backdrop blur and rounded content clipping for `GlesRenderer`.
//!
//! Everything stays on the GPU: the backdrop is rendered into an offscreen
//! `GlesTexture`, filtered by a dual-Kawase down/up chain and graded
//! (Rec.709 saturation, brightness, deterministic grain) while an anti-aliased
//! rounded-box SDF shapes its alpha. No `ExportMem` readback and no `unsafe`.
//! The shader programs are compiled once per GL context and cached in its
//! user data; a driver that rejects them degrades to the CPU path with one
//! warning.

use smithay::{
    backend::{
        allocator::Fourcc,
        renderer::{
            damage::OutputDamageTracker,
            element::{Element, Id, Kind, RenderElement},
            gles::{
                GlesError, GlesFrame, GlesRenderer, GlesTexProgram, GlesTexture, Uniform, UniformName,
                UniformType, UniformValue,
            },
            utils::{CommitCounter, DamageSet, OpaqueRegions},
            Bind, Color32F, Frame, Offscreen, Renderer, Texture,
        },
    },
    utils::{Buffer, Physical, Point, Rectangle, Scale, Size, Transform},
};

use super::rounded_clip::{draw_hard, ClipSpec};
use crate::backdrop_blur::BlurParams;

#[cfg(test)]
thread_local! {
    /// Full GPU blur chains executed on this thread (cache hits run none).
    pub(crate) static BLUR_RUNS: std::cell::Cell<usize> = const { std::cell::Cell::new(0) };
}

/// Everything the GPU needs to know about one frosted region.
#[derive(Debug, Clone, Copy)]
pub struct GpuBlurJob {
    /// Offscreen size: the padded crop in physical pixels.
    pub size: Size<i32, Physical>,
    pub scale: f64,
    pub clear: Color32F,
    pub params: BlurParams,
    /// Frosted rounded box, relative to the crop origin.
    pub rect: Rectangle<i32, Physical>,
    /// Corner radii (top-left, top-right, bottom-right, bottom-left) in physical pixels.
    pub radii: [f32; 4],
}

#[derive(Clone)]
struct Programs {
    down: GlesTexProgram,
    up: GlesTexProgram,
    composite: GlesTexProgram,
    alpha_only: GlesTexProgram,
    rgb_only: GlesTexProgram,
    clip: GlesTexProgram,
}

/// Compile result cached per GL context; `None` means the driver said no.
struct ProgramSlot(Option<Programs>);

const HEAD: &str = r#"#version 100
//_DEFINES_
#if defined(EXTERNAL)
#extension GL_OES_EGL_image_external : require
#endif
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif
#if defined(EXTERNAL)
uniform samplerExternalOES tex;
#else
uniform sampler2D tex;
#endif
uniform float alpha;
varying vec2 v_coords;
#if defined(DEBUG_FLAGS)
uniform float tint;
#endif
vec4 fetch(vec2 uv) {
    vec4 c = texture2D(tex, uv);
#if defined(NO_ALPHA)
    c = vec4(c.rgb, 1.0);
#endif
    return c;
}
"#;

const ROUNDED: &str = r#"
uniform vec4 u_rect;
uniform vec4 u_radii;
float rounded_cover(vec2 p) {
    vec2 half_size = u_rect.zw * 0.5;
    vec2 q = p - (u_rect.xy + half_size);
    float r = q.x < 0.0 ? (q.y < 0.0 ? u_radii.x : u_radii.w)
                        : (q.y < 0.0 ? u_radii.y : u_radii.z);
    vec2 d = abs(q) - half_size + vec2(r);
    float sdf = min(max(d.x, d.y), 0.0) + length(max(d, 0.0)) - r;
    return clamp(0.5 - sdf, 0.0, 1.0);
}
"#;

const DOWN: &str = r#"
uniform vec2 u_half;
void main() {
    vec4 sum = fetch(v_coords) * 4.0;
    sum += fetch(v_coords - u_half);
    sum += fetch(v_coords + u_half);
    sum += fetch(v_coords + vec2(u_half.x, -u_half.y));
    sum += fetch(v_coords - vec2(u_half.x, -u_half.y));
    gl_FragColor = sum / 8.0;
}
"#;

const UP: &str = r#"
uniform vec2 u_half;
void main() {
    vec2 h = u_half;
    vec4 sum = fetch(v_coords + vec2(-h.x * 2.0, 0.0));
    sum += fetch(v_coords + vec2(-h.x, h.y)) * 2.0;
    sum += fetch(v_coords + vec2(0.0, h.y * 2.0));
    sum += fetch(v_coords + vec2(h.x, h.y)) * 2.0;
    sum += fetch(v_coords + vec2(h.x * 2.0, 0.0));
    sum += fetch(v_coords + vec2(h.x, -h.y)) * 2.0;
    sum += fetch(v_coords + vec2(0.0, -h.y * 2.0));
    sum += fetch(v_coords + vec2(-h.x, -h.y)) * 2.0;
    gl_FragColor = sum / 12.0;
}
"#;

/// Silhouette pass: keeps only the surface's alpha (premultiplied black).
const ALPHA_ONLY: &str = r#"
void main() {
    gl_FragColor = vec4(0.0, 0.0, 0.0, fetch(v_coords).a);
}
"#;

/// Colour pass drawn over the silhouette: additive rgb with zero alpha, so the
/// target ends up holding straight-alpha `(blurred rgb, silhouette alpha)`.
const RGB_ONLY: &str = r#"
void main() {
    gl_FragColor = vec4(fetch(v_coords).rgb, 0.0);
}
"#;

const COMPOSITE: &str = r#"
uniform vec2 u_size;
uniform vec4 u_grade; // saturation, brightness, grain amplitude, use texture alpha
float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
void main() {
    vec4 c = fetch(v_coords);
    // The silhouette only decides *where* the glass exists (like the CPU
    // path); the frosted pixels themselves stay opaque.
    float a = u_grade.w > 0.5 ? step(1.0 / 512.0, c.a) : 1.0;
    vec3 rgb = c.rgb;
    float luma = dot(rgb, vec3(0.2126, 0.7152, 0.0722));
    rgb = (vec3(luma) + (rgb - vec3(luma)) * u_grade.x) * u_grade.y;
    vec2 p = v_coords * u_size;
    rgb += (hash12(floor(p)) * 2.0 - 1.0) * u_grade.z;
    rgb = clamp(rgb, 0.0, 1.0);
    a *= rounded_cover(p) * alpha;
    gl_FragColor = vec4(rgb * a, a);
}
"#;

/// Window content clip: coordinates are mapped from texture space back to the
/// element's destination pixels, where the rounded outline is expressed.
const CLIP: &str = r#"
uniform vec2 u_tex_size;
uniform vec4 u_map; // src origin (buffer px), dst/src scale
void main() {
    vec4 color = fetch(v_coords) * alpha;
    vec2 p = (vec2(v_coords.x, abs(v_coords.y)) * u_tex_size - u_map.xy) * u_map.zw;
    // Only round the window itself. CSD root pixels beyond its geometry
    // (e.g. shadows) are still drawn by draw_hard and may be marked opaque.
    if (all(greaterThanEqual(p, u_rect.xy)) && all(lessThan(p, u_rect.xy + u_rect.zw)))
        color *= rounded_cover(p);
#if defined(DEBUG_FLAGS)
    if (tint == 1.0)
        color = vec4(0.0, 0.2, 0.0, 0.2) + color * 0.8;
#endif
    gl_FragColor = color;
}
"#;

fn compile(renderer: &mut GlesRenderer) -> Option<Programs> {
    let uniform = |name: &'static str, kind| UniformName::new(name, kind);
    let rounded = [uniform("u_rect", UniformType::_4f), uniform("u_radii", UniformType::_4f)];
    let mut build = |body: &[&str], uniforms: &[UniformName<'_>]| {
        let source = std::iter::once(HEAD).chain(body.iter().copied()).collect::<String>();
        renderer.compile_custom_texture_shader(source, uniforms)
    };
    let result: Result<Programs, GlesError> = (|| {
        Ok(Programs {
            down: build(&[DOWN], &[uniform("u_half", UniformType::_2f)])?,
            up: build(&[UP], &[uniform("u_half", UniformType::_2f)])?,
            composite: build(
                &[ROUNDED, COMPOSITE],
                &[
                    uniform("u_rect", UniformType::_4f),
                    uniform("u_radii", UniformType::_4f),
                    uniform("u_size", UniformType::_2f),
                    uniform("u_grade", UniformType::_4f),
                ],
            )?,
            alpha_only: build(&[ALPHA_ONLY], &[])?,
            rgb_only: build(&[RGB_ONLY], &[])?,
            clip: build(
                &[ROUNDED, CLIP],
                &[
                    rounded[0].clone(),
                    rounded[1].clone(),
                    uniform("u_tex_size", UniformType::_2f),
                    uniform("u_map", UniformType::_4f),
                ],
            )?,
        })
    })();
    match result {
        Ok(programs) => Some(programs),
        Err(error) => {
            tracing::warn!(%error, "GLES shader compilation failed; backdrop blur and window corner clipping use the CPU fallback");
            None
        }
    }
}

/// Compiled once per GL context; every later call is a user-data lookup.
fn programs(renderer: &mut GlesRenderer) -> Option<Programs> {
    if let Some(slot) = renderer.egl_context().user_data().get::<ProgramSlot>() {
        return slot.0.clone();
    }
    let compiled = compile(renderer);
    renderer
        .egl_context()
        .user_data()
        .insert_if_missing(|| ProgramSlot(compiled.clone()));
    compiled
}

/// The rounded-clip program for window content, if the driver accepted it.
pub fn clip_program(renderer: &mut GlesRenderer) -> Option<GlesTexProgram> {
    programs(renderer).map(|programs| programs.clip)
}

/// Draw `inner` through the rounded-clip shader (or the hard-edged fallback).
#[allow(clippy::too_many_arguments)]
pub fn clip_draw<E: RenderElement<GlesRenderer>>(
    frame: &mut GlesFrame<'_, '_>,
    inner: &E,
    src: Rectangle<f64, Buffer>,
    dst: Rectangle<i32, Physical>,
    damage: &[Rectangle<i32, Physical>],
    opaque_regions: &[Rectangle<i32, Physical>],
    spec: &ClipSpec,
    program: Option<&GlesTexProgram>,
) -> Result<(), GlesError> {
    let Some(program) = program.filter(|_| {
        inner.transform() == Transform::Normal
            && src.size.w > 0.0
            && src.size.h > 0.0
            && spec.tex_size.w > 0
            && spec.tex_size.h > 0
    }) else {
        return draw_hard::<GlesRenderer, E>(frame, inner, src, dst, damage, opaque_regions, spec);
    };
    let [tl, tr, br, bl] = spec.clamped_radii().map(|radius| radius as f32);
    let uniforms: Vec<Uniform<'static>> = vec![
        Uniform::new("u_tex_size", UniformValue::_2f(spec.tex_size.w as f32, spec.tex_size.h as f32)),
        Uniform::new(
            "u_map",
            UniformValue::_4f(
                src.loc.x as f32,
                src.loc.y as f32,
                (f64::from(dst.size.w) / src.size.w) as f32,
                (f64::from(dst.size.h) / src.size.h) as f32,
            ),
        ),
        Uniform::new(
            "u_rect",
            UniformValue::_4f(
                spec.rect.loc.x as f32,
                spec.rect.loc.y as f32,
                spec.rect.size.w as f32,
                spec.rect.size.h as f32,
            ),
        ),
        Uniform::new("u_radii", UniformValue::_4f(tl, tr, br, bl)),
    ];
    frame.override_default_tex_program(program.clone(), uniforms);
    let result = inner.draw(frame, src, dst, damage, opaque_regions);
    frame.clear_tex_program_override();
    result
}

/// Draws an element through a texture shader that only reads `tex` / `v_coords`.
struct Shaded<'a, E> {
    inner: &'a E,
    program: GlesTexProgram,
}

impl<E: Element> Element for Shaded<'_, E> {
    fn id(&self) -> &Id {
        self.inner.id()
    }
    fn current_commit(&self) -> CommitCounter {
        self.inner.current_commit()
    }
    fn src(&self) -> Rectangle<f64, Buffer> {
        self.inner.src()
    }
    fn geometry(&self, scale: Scale<f64>) -> Rectangle<i32, Physical> {
        self.inner.geometry(scale)
    }
    fn location(&self, scale: Scale<f64>) -> Point<i32, Physical> {
        self.inner.location(scale)
    }
    fn transform(&self) -> Transform {
        self.inner.transform()
    }
    fn damage_since(&self, scale: Scale<f64>, commit: Option<CommitCounter>) -> DamageSet<i32, Physical> {
        self.inner.damage_since(scale, commit)
    }
    fn opaque_regions(&self, _: Scale<f64>) -> OpaqueRegions<i32, Physical> {
        OpaqueRegions::default()
    }
    fn alpha(&self) -> f32 {
        self.inner.alpha()
    }
    fn kind(&self) -> Kind {
        Kind::Unspecified
    }
}

impl<E: RenderElement<GlesRenderer>> Shaded<'_, E> {
    fn draw(&self, frame: &mut GlesFrame<'_, '_>, scale: Scale<f64>) -> Result<(), GlesError> {
        let geometry = self.inner.geometry(scale);
        if geometry.size.w <= 0 || geometry.size.h <= 0 {
            return Ok(());
        }
        frame.override_default_tex_program(self.program.clone(), Vec::new());
        let result = self.inner.draw(
            frame,
            self.inner.src(),
            geometry,
            &[Rectangle::from_size(geometry.size)],
            &[],
        );
        frame.clear_tex_program_override();
        result
    }
}

fn new_texture(renderer: &mut GlesRenderer, size: Size<i32, Physical>) -> Result<GlesTexture, String> {
    <GlesRenderer as Offscreen<GlesTexture>>::create_buffer(
        renderer,
        Fourcc::Abgr8888,
        size.to_logical(1).to_buffer(1, Transform::Normal),
    )
    .map_err(|err| err.to_string())
}

fn full(size: Size<i32, Physical>) -> Rectangle<i32, Physical> {
    Rectangle::from_size(size)
}

fn physical_size(texture: &GlesTexture) -> Size<i32, Physical> {
    let size = texture.size();
    (size.w, size.h).into()
}

/// One full-screen shader pass `src -> dst`.
fn pass(
    renderer: &mut GlesRenderer,
    src: &GlesTexture,
    dst: &mut GlesTexture,
    program: &GlesTexProgram,
    uniforms: &[Uniform<'_>],
) -> Result<(), String> {
    let size = physical_size(dst);
    let mut target = renderer.bind(dst).map_err(|err| err.to_string())?;
    let mut frame = renderer
        .render(&mut target, size, Transform::Normal)
        .map_err(|err| err.to_string())?;
    frame.clear(Color32F::TRANSPARENT, &[full(size)]).map_err(|err| err.to_string())?;
    frame
        .render_texture_from_to(
            src,
            Rectangle::from_size(src.size().to_f64()),
            full(size),
            &[full(size)],
            &[],
            Transform::Normal,
            1.0,
            Some(program),
            uniforms,
        )
        .map_err(|err| err.to_string())?;
    let _ = frame.finish().map_err(|err| err.to_string())?;
    Ok(())
}

fn half(offset: f32, smaller: Size<i32, Physical>) -> Uniform<'static> {
    Uniform::new(
        "u_half",
        UniformValue::_2f(offset * 0.5 / smaller.w.max(1) as f32, offset * 0.5 / smaller.h.max(1) as f32),
    )
}

/// Down/up levels and the per-tap offset for the requested box-like radius.
pub(super) fn kawase_plan(params: BlurParams, size: Size<i32, Physical>) -> (u32, f32) {
    if params.radius == 0 {
        return (0, 0.0);
    }
    let smallest = size.w.min(size.h).max(1) as u32;
    let max_levels = (u32::BITS - 1 - smallest.leading_zeros()).max(1);
    let levels = u32::from(params.passes).clamp(1, 4).min(max_levels);
    // Gaussian-equivalent spread of the CPU box chain, spent over 2^levels.
    let sigma = f32::from(params.radius) * 0.58 * f32::from(params.passes.max(1)).sqrt();
    let offset = (sigma / (0.7 * (1u32 << levels) as f32)).clamp(0.5, 8.0);
    (levels, offset)
}

fn finite(value: f32, default: f32) -> f32 {
    if value.is_finite() { value } else { default }
}

/// Only lower scene changes require re-rendering the backdrop and running
/// the down/up chain. No client alpha has been applied to this texture.
fn filter_backdrop<E: RenderElement<GlesRenderer>>(
    renderer: &mut GlesRenderer,
    programs: &Programs,
    job: &GpuBlurJob,
    below: &[E],
) -> Result<GlesTexture, String> {
    #[cfg(test)]
    BLUR_RUNS.with(|runs| runs.set(runs.get() + 1));
    // 1. The backdrop, straight into a texture (no CPU readback).
    let mut base = new_texture(renderer, job.size)?;
    {
        let mut target = renderer.bind(&mut base).map_err(|err| err.to_string())?;
        let mut tracker = OutputDamageTracker::new(job.size, job.scale, Transform::Normal);
        tracker
            .render_output(renderer, &mut target, 0, below, job.clear)
            .map_err(|err| format!("{err:?}"))?;
    }
    // 2. Dual-Kawase chain.
    let (levels, offset) = kawase_plan(job.params, job.size);
    let mut blurred = base;
    if levels > 0 {
        let mut chain = vec![blurred];
        for level in 1..=levels {
            let size: Size<i32, Physical> = ((job.size.w >> level).max(1), (job.size.h >> level).max(1)).into();
            let mut next = new_texture(renderer, size)?;
            pass(renderer, &chain[level as usize - 1], &mut next, &programs.down, &[half(offset, size)])?;
            chain.push(next);
        }
        for level in (0..levels as usize).rev() {
            let smaller = physical_size(&chain[level + 1]);
            let (head, tail) = chain.split_at_mut(level + 1);
            pass(renderer, &tail[0], &mut head[level], &programs.up, &[half(offset, smaller)])?;
        }
        blurred = chain.swap_remove(0);
    }
    Ok(blurred)
}

/// The caller supplies a backing texture only for an identical lower scene
/// and GL context. It is sampled read-only, never used as a render target.
pub fn blur<E: RenderElement<GlesRenderer>>(
    renderer: &mut GlesRenderer,
    job: &GpuBlurJob,
    below: &[E],
    silhouette: Option<&E>,
    backing: &mut Option<GlesTexture>,
) -> Result<Option<GlesTexture>, String> {
    if job.size.w <= 0 || job.size.h <= 0 {
        return Ok(None);
    }
    let Some(programs) = programs(renderer) else {
        return Ok(None);
    };
    let blurred = match backing {
        Some(texture) => texture.clone(),
        None => {
            let texture = filter_backdrop(renderer, &programs, job, below)?;
            if silhouette.is_some() {
                *backing = Some(texture.clone());
            }
            texture
        }
    };
    // 3. Optional silhouette: straight-alpha texture of (blurred rgb, surface alpha).
    let use_alpha = silhouette.is_some();
    let source = if let Some(surface) = silhouette {
        let mut shaped = new_texture(renderer, job.size)?;
        {
            let mut target = renderer.bind(&mut shaped).map_err(|err| err.to_string())?;
            let mut frame = renderer
                .render(&mut target, job.size, Transform::Normal)
                .map_err(|err| err.to_string())?;
            frame.clear(Color32F::TRANSPARENT, &[full(job.size)]).map_err(|err| err.to_string())?;
            Shaded { inner: surface, program: programs.alpha_only.clone() }
                .draw(&mut frame, Scale::from(job.scale))
                .map_err(|err| err.to_string())?;
            frame
                .render_texture_from_to(
                    &blurred,
                    Rectangle::from_size(blurred.size().to_f64()),
                    full(job.size),
                    &[full(job.size)],
                    &[],
                    Transform::Normal,
                    1.0,
                    Some(&programs.rgb_only),
                    &[],
                )
                .map_err(|err| err.to_string())?;
            let _ = frame.finish().map_err(|err| err.to_string())?;
        }
        shaped
    } else {
        blurred
    };
    // 4. Grade + rounded alpha.
    let mut output = new_texture(renderer, job.size)?;
    let params = job.params;
    let uniforms = [
        Uniform::new("u_size", UniformValue::_2f(job.size.w as f32, job.size.h as f32)),
        Uniform::new(
            "u_rect",
            UniformValue::_4f(
                job.rect.loc.x as f32,
                job.rect.loc.y as f32,
                job.rect.size.w as f32,
                job.rect.size.h as f32,
            ),
        ),
        Uniform::new("u_radii", UniformValue::_4f(job.radii[0], job.radii[1], job.radii[2], job.radii[3])),
        Uniform::new(
            "u_grade",
            UniformValue::_4f(
                finite(params.saturation, 1.0).max(0.0),
                finite(params.brightness, 1.0).max(0.0),
                finite(params.noise, 0.0).clamp(0.0, 1.0),
                if use_alpha { 1.0 } else { 0.0 },
            ),
        ),
    ];
    pass(renderer, &source, &mut output, &programs.composite, &uniforms)?;
    Ok(Some(output))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn params(radius: u8, passes: u8) -> BlurParams {
        BlurParams { radius, passes, ..BlurParams::default() }
    }

    #[test]
    fn plan_skips_the_chain_for_zero_radius_and_stays_bounded() {
        assert_eq!(kawase_plan(params(0, 3), (400, 300).into()), (0, 0.0));
        let (levels, offset) = kawase_plan(params(32, 6), (400, 300).into());
        assert!((1..=4).contains(&levels));
        assert!((0.5..=8.0).contains(&offset));
        // A tiny crop cannot be halved below one pixel.
        let (levels, _) = kawase_plan(params(12, 4), (3, 3).into());
        assert_eq!(levels, 1);
    }

    #[test]
    fn larger_radius_spreads_wider() {
        let size: Size<i32, Physical> = (800, 600).into();
        let spread = |radius| {
            let (levels, offset) = kawase_plan(params(radius, 3), size);
            offset * (1u32 << levels) as f32
        };
        assert!(spread(24) > spread(12) && spread(12) > spread(4));
    }
}
