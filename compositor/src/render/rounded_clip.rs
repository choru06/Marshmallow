// SPDX-License-Identifier: GPL-3.0-or-later
//! True rounded-corner clipping of a window's client content.
//!
//! One wrapper element serves every backend. `GlesRenderer` draws the inner
//! element through an analytic rounded-box SDF shader (anti-aliased); any
//! renderer without that shader (`PixmanRenderer`, or a GLES driver that
//! rejected the program) removes the fully-outside corner pixels from the draw
//! damage instead, so headless captures agree with GLES apart from the 1px
//! anti-aliased rim. A window with `corner_radius == 0`, fullscreen, maximized
//! or flush-tiled never reaches this module.

use smithay::{
    backend::renderer::{
        element::{Element, Id, Kind, RenderElement, UnderlyingStorage},
        gles::{GlesRenderer, GlesTexProgram},
        pixman::PixmanRenderer,
        utils::{CommitCounter, DamageSet, OpaqueRegions},
        Renderer, RendererSuper,
    },
    utils::{Buffer, Physical, Point, Rectangle, Scale, Size, Transform},
};

/// Clip shape in physical pixels, relative to the origin of `inner.geometry()`
/// (the destination `loc` an element is drawn at).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct ClipSpec {
    /// Visible window rectangle that receives the rounded outline, element-local.
    pub rect: Rectangle<i32, Physical>,
    /// Corner radii in physical pixels: top-left, top-right, bottom-right, bottom-left.
    pub radii: [i32; 4],
    /// Dimensions of the client texture (buffer pixels).
    pub tex_size: Size<i32, Buffer>,
}

impl ClipSpec {
    /// Per-corner radii clamped so opposite arcs never overlap.
    pub fn clamped_radii(&self) -> [i32; 4] {
        let limit = (self.rect.size.w.min(self.rect.size.h) / 2).max(0);
        self.radii.map(|radius| radius.clamp(0, limit))
    }

    /// The `r x r` squares in which an arc removes or softens pixels.
    fn corner_squares(&self) -> Vec<Rectangle<i32, Physical>> {
        let [tl, tr, br, bl] = self.clamped_radii();
        let (x, y, w, h) = (self.rect.loc.x, self.rect.loc.y, self.rect.size.w, self.rect.size.h);
        let mut squares = Vec::with_capacity(4);
        for (radius, loc) in [
            (tl, (x, y)),
            (tr, (x + w - tr, y)),
            (br, (x + w - br, y + h - br)),
            (bl, (x, y + h - bl)),
        ] {
            if radius > 0 {
                squares.push(Rectangle::new(loc.into(), (radius, radius).into()));
            }
        }
        squares
    }

    /// One-pixel-high rectangles covering exactly the pixels whose centres lie
    /// outside the rounded outline (the hard-edged fallback clip).
    pub fn cut_rects(&self) -> Vec<Rectangle<i32, Physical>> {
        let [tl, tr, br, bl] = self.clamped_radii();
        let (x, y, w, h) = (self.rect.loc.x, self.rect.loc.y, self.rect.size.w, self.rect.size.h);
        let mut rects = Vec::new();
        let mut corner = |radius: i32, left: bool, top: bool| {
            for row in 0..radius {
                // Distance of this row's centre from the arc centre.
                let dy = f64::from(radius) - (f64::from(row) + 0.5);
                let reach = (f64::from(radius).powi(2) - dy * dy).max(0.0).sqrt();
                let cut = (f64::from(radius) - reach - 0.5).ceil().clamp(0.0, f64::from(radius)) as i32;
                if cut == 0 {
                    continue;
                }
                let py = if top { y + row } else { y + h - 1 - row };
                let px = if left { x } else { x + w - cut };
                rects.push(Rectangle::new((px, py).into(), (cut, 1).into()));
            }
        };
        corner(tl, true, true);
        corner(tr, false, true);
        corner(br, false, false);
        corner(bl, true, false);
        rects
    }
}

/// Renderer-specific half of the clip: which draw routine and shader program
/// serve this backend. `SceneElement` requires it of every renderer the
/// compositor runs on.
pub trait ClipRenderer: Renderer + Sized {
    /// Compiled rounded-clip shader, cached per renderer; `None` selects the
    /// hard-edged damage clip (always the case on `PixmanRenderer`).
    fn clip_program(&mut self) -> Option<GlesTexProgram>;

    /// Draw `inner` with its corners clipped to `spec`.
    #[allow(clippy::too_many_arguments)]
    fn draw_clipped<E: RenderElement<Self>>(
        frame: &mut <Self as RendererSuper>::Frame<'_, '_>,
        inner: &E,
        src: Rectangle<f64, Buffer>,
        dst: Rectangle<i32, Physical>,
        damage: &[Rectangle<i32, Physical>],
        opaque_regions: &[Rectangle<i32, Physical>],
        spec: &ClipSpec,
        program: Option<&GlesTexProgram>,
    ) -> Result<(), <Self as RendererSuper>::Error>;
}

impl ClipRenderer for GlesRenderer {
    fn clip_program(&mut self) -> Option<GlesTexProgram> {
        super::gles_blur::clip_program(self)
    }

    fn draw_clipped<E: RenderElement<Self>>(
        frame: &mut <Self as RendererSuper>::Frame<'_, '_>,
        inner: &E,
        src: Rectangle<f64, Buffer>,
        dst: Rectangle<i32, Physical>,
        damage: &[Rectangle<i32, Physical>],
        opaque_regions: &[Rectangle<i32, Physical>],
        spec: &ClipSpec,
        program: Option<&GlesTexProgram>,
    ) -> Result<(), <Self as RendererSuper>::Error> {
        super::gles_blur::clip_draw(frame, inner, src, dst, damage, opaque_regions, spec, program)
    }
}

impl ClipRenderer for PixmanRenderer {
    fn clip_program(&mut self) -> Option<GlesTexProgram> {
        None
    }

    fn draw_clipped<E: RenderElement<Self>>(
        frame: &mut <Self as RendererSuper>::Frame<'_, '_>,
        inner: &E,
        src: Rectangle<f64, Buffer>,
        dst: Rectangle<i32, Physical>,
        damage: &[Rectangle<i32, Physical>],
        opaque_regions: &[Rectangle<i32, Physical>],
        spec: &ClipSpec,
        _: Option<&GlesTexProgram>,
    ) -> Result<(), <Self as RendererSuper>::Error> {
        draw_hard::<Self, E>(frame, inner, src, dst, damage, opaque_regions, spec)
    }
}

pub struct RoundedClip<E> {
    inner: E,
    spec: ClipSpec,
    program: Option<GlesTexProgram>,
}

impl<E> RoundedClip<E> {
    pub fn new(inner: E, spec: ClipSpec, program: Option<GlesTexProgram>) -> Self {
        Self { inner, spec, program }
    }

    pub fn spec(&self) -> &ClipSpec {
        &self.spec
    }

    /// Scale the clip outline with a surrounding magnification, so the
    /// element-local rectangle and radii keep matching the scaled draw.
    pub fn scaled(mut self, factor: f64) -> Self {
        let scale = |value: i32| (f64::from(value) * factor).round() as i32;
        let rect = self.spec.rect;
        self.spec.rect = Rectangle::new((scale(rect.loc.x), scale(rect.loc.y)).into(),
            (scale(rect.size.w), scale(rect.size.h)).into());
        self.spec.radii = self.spec.radii.map(scale);
        self
    }
}

impl<E: Element> Element for RoundedClip<E> {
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
    /// Corner squares are not opaque: the rim is anti-aliased or removed, so
    /// whatever lies beneath must still be drawn there.
    fn opaque_regions(&self, scale: Scale<f64>) -> OpaqueRegions<i32, Physical> {
        let squares = self.spec.corner_squares();
        let opaque: Vec<_> = self.inner.opaque_regions(scale).into_iter().collect();
        Rectangle::subtract_rects_many(opaque, squares).into_iter().collect()
    }
    fn alpha(&self) -> f32 {
        self.inner.alpha()
    }
    fn kind(&self) -> Kind {
        // The clipped pixels differ from the client buffer, so scanout bypass
        // must never be offered.
        Kind::Unspecified
    }
}

impl<E: RenderElement<R>, R: ClipRenderer> RenderElement<R> for RoundedClip<E> {
    fn draw(
        &self,
        frame: &mut R::Frame<'_, '_>,
        src: Rectangle<f64, Buffer>,
        dst: Rectangle<i32, Physical>,
        damage: &[Rectangle<i32, Physical>],
        opaque_regions: &[Rectangle<i32, Physical>],
    ) -> Result<(), R::Error> {
        R::draw_clipped(frame, &self.inner, src, dst, damage, opaque_regions, &self.spec, self.program.as_ref())
    }

    fn underlying_storage(&self, _: &mut R) -> Option<UnderlyingStorage<'_>> {
        None
    }
}

/// The hard-edged fallback: draw only the pixels that lie inside the outline.
pub fn draw_hard<R: Renderer, E: RenderElement<R>>(
    frame: &mut <R as RendererSuper>::Frame<'_, '_>,
    inner: &E,
    src: Rectangle<f64, Buffer>,
    dst: Rectangle<i32, Physical>,
    damage: &[Rectangle<i32, Physical>],
    opaque_regions: &[Rectangle<i32, Physical>],
    spec: &ClipSpec,
) -> Result<(), <R as RendererSuper>::Error> {
    let remaining = Rectangle::subtract_rects_many(damage.to_vec(), spec.cut_rects());
    if remaining.is_empty() {
        return Ok(());
    }
    let opaque = Rectangle::subtract_rects_many(opaque_regions.to_vec(), spec.corner_squares());
    inner.draw(frame, src, dst, &remaining, &opaque)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn spec(radii: [i32; 4]) -> ClipSpec {
        ClipSpec {
            rect: Rectangle::new((10, 20).into(), (100, 60).into()),
            radii,
            tex_size: (100, 60).into(),
        }
    }

    fn covered(rects: &[Rectangle<i32, Physical>], x: i32, y: i32) -> bool {
        rects.iter().any(|r| x >= r.loc.x && x < r.loc.x + r.size.w && y >= r.loc.y && y < r.loc.y + r.size.h)
    }

    #[test]
    fn hard_cut_removes_exact_outside_pixels_and_keeps_the_interior() {
        let spec = spec([16; 4]);
        let cuts = spec.cut_rects();
        for (x, y) in [(10, 20), (109, 20), (10, 79), (109, 79)] {
            assert!(covered(&cuts, x, y), "extreme corner ({x},{y}) is cut");
        }
        for (x, y) in [(60, 50), (26, 36), (10, 50), (60, 20), (93, 63)] {
            assert!(!covered(&cuts, x, y), "({x},{y}) stays");
        }
        // Row 0 of a 16px arc removes 12 pixels, matching the analytic outline.
        assert!(covered(&cuts, 21, 20) && !covered(&cuts, 22, 20));
    }

    #[test]
    fn square_corners_and_zero_radii_cut_nothing() {
        assert!(spec([0; 4]).cut_rects().is_empty());
        assert!(spec([0; 4]).corner_squares().is_empty());
    }

    #[test]
    fn per_corner_radii_round_only_the_requested_corners() {
        // SSD: the titlebar owns the top corners, the client owns the bottom.
        let cuts = spec([0, 0, 12, 12]).cut_rects();
        assert!(!covered(&cuts, 10, 20) && !covered(&cuts, 109, 20));
        assert!(covered(&cuts, 10, 79) && covered(&cuts, 109, 79));
    }

    #[test]
    fn oversized_radius_is_clamped_to_half_the_short_edge() {
        assert_eq!(spec([500; 4]).clamped_radii(), [30; 4]);
    }
}
