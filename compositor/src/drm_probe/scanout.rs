// SPDX-License-Identifier: GPL-3.0-or-later
//! Direct-scanout eligibility. Pure policy: every invariant must hold, and
//! any doubt falls back to normal GLES composition.

/// One DMA-BUF format/modifier pair accepted by the primary plane.
pub(crate) type PlaneFormat = (u32, u64);

/// Compositor-wide facts that always force composition.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub(crate) struct SceneFacts {
    pub(crate) locked: bool,
    pub(crate) overview_open: bool,
    pub(crate) switcher_open: bool,
    pub(crate) osd_active: bool,
    pub(crate) drag_snap_preview: bool,
    /// Visible Top/Overlay layer surfaces on this output.
    pub(crate) visible_overlay_layers: usize,
    /// Open/close/workspace-slide/fade animations in flight.
    pub(crate) active_animations: usize,
    /// Dimming scrim behind a modal surface.
    pub(crate) modal_scrim: bool,
    /// The software cursor would be drawn into the primary plane.
    pub(crate) software_cursor_on_primary: bool,
    /// The desktop is magnified; a plane would show it unscaled.
    pub(crate) zoomed: bool,
}

/// The topmost fullscreen window and its attached buffer.
#[derive(Clone, Debug, PartialEq)]
pub(crate) struct WindowFacts {
    pub(crate) fullscreen: bool,
    pub(crate) opacity: f32,
    /// The buffer has no alpha, or its opaque region covers the output.
    pub(crate) opaque: bool,
    /// The root buffer starts at the output's top-left corner, so a buffer
    /// of the output's size lands on exactly the pixels it would be drawn on.
    pub(crate) covers_output: bool,
    /// Subsurfaces, popups or dialogs above the root would be lost.
    pub(crate) extra_surfaces: bool,
    /// Server-side decorations or a cropping viewport change the picture.
    pub(crate) decorated: bool,
    pub(crate) buffer_size: (i32, i32),
    /// Client buffer transform and scale already equal the output's.
    pub(crate) transform_matches: bool,
    pub(crate) dmabuf: Option<DmabufFacts>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct DmabufFacts {
    pub(crate) fourcc: u32,
    pub(crate) modifier: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Blocker {
    Locked,
    OverviewOpen,
    SwitcherOpen,
    OsdActive,
    DragSnapPreview,
    OverlayLayer,
    ModalScrim,
    Animating,
    NoFullscreenWindow,
    Translucent,
    NotOpaque,
    NotCoveringOutput,
    ExtraSurfaces,
    Decorated,
    SizeMismatch,
    TransformMismatch,
    NotDmabuf,
    IncompatibleFormat,
    SoftwareCursor,
    Zoomed,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct DirectScanoutCandidate {
    pub(crate) format: DmabufFacts,
}

pub(crate) fn direct_scanout_blocker(
    scene: &SceneFacts,
    window: Option<&WindowFacts>,
    output_size: (i32, i32),
    plane_formats: &[PlaneFormat],
) -> Option<Blocker> {
    if scene.locked { return Some(Blocker::Locked); }
    if scene.zoomed { return Some(Blocker::Zoomed); }
    if scene.overview_open { return Some(Blocker::OverviewOpen); }
    if scene.switcher_open { return Some(Blocker::SwitcherOpen); }
    if scene.osd_active { return Some(Blocker::OsdActive); }
    if scene.drag_snap_preview { return Some(Blocker::DragSnapPreview); }
    if scene.visible_overlay_layers > 0 { return Some(Blocker::OverlayLayer); }
    if scene.modal_scrim { return Some(Blocker::ModalScrim); }
    if scene.active_animations > 0 { return Some(Blocker::Animating); }
    let Some(window) = window.filter(|window| window.fullscreen) else {
        return Some(Blocker::NoFullscreenWindow);
    };
    // `!(x >= 1.0)` also rejects NaN.
    if !(window.opacity >= 1.0) { return Some(Blocker::Translucent); }
    if !window.opaque { return Some(Blocker::NotOpaque); }
    if !window.covers_output { return Some(Blocker::NotCoveringOutput); }
    if window.extra_surfaces { return Some(Blocker::ExtraSurfaces); }
    if window.decorated { return Some(Blocker::Decorated); }
    if output_size.0 <= 0 || output_size.1 <= 0 || window.buffer_size != output_size {
        return Some(Blocker::SizeMismatch);
    }
    if !window.transform_matches { return Some(Blocker::TransformMismatch); }
    if scene.software_cursor_on_primary { return Some(Blocker::SoftwareCursor); }
    let Some(dmabuf) = window.dmabuf else { return Some(Blocker::NotDmabuf); };
    if !plane_formats.contains(&(dmabuf.fourcc, dmabuf.modifier)) {
        return Some(Blocker::IncompatibleFormat);
    }
    None
}

pub(crate) fn evaluate_direct_scanout(
    scene: &SceneFacts,
    window: Option<&WindowFacts>,
    output_size: (i32, i32),
    plane_formats: &[PlaneFormat],
) -> Option<DirectScanoutCandidate> {
    if direct_scanout_blocker(scene, window, output_size, plane_formats).is_some() {
        return None;
    }
    window?.dmabuf.map(|format| DirectScanoutCandidate { format })
}

#[cfg(test)]
mod tests {
    use super::*;

    const SIZE: (i32, i32) = (1920, 1080);
    const XRGB: u32 = 0x3432_5258;
    const FORMATS: &[PlaneFormat] = &[(XRGB, 0), (XRGB, 0x0100_0000_0000_0001)];

    fn window() -> WindowFacts {
        WindowFacts {
            fullscreen: true, opacity: 1.0, opaque: true, covers_output: true,
            extra_surfaces: false, decorated: false, buffer_size: SIZE,
            transform_matches: true, dmabuf: Some(DmabufFacts { fourcc: XRGB, modifier: 0 }),
        }
    }

    fn blocker(scene: SceneFacts, window: Option<WindowFacts>) -> Option<Blocker> {
        direct_scanout_blocker(&scene, window.as_ref(), SIZE, FORMATS)
    }

    #[test]
    fn clean_fullscreen_dmabuf_is_a_candidate() {
        let scene = SceneFacts::default();
        let candidate = evaluate_direct_scanout(&scene, Some(&window()), SIZE, FORMATS);
        assert_eq!(candidate, Some(DirectScanoutCandidate { format: DmabufFacts { fourcc: XRGB, modifier: 0 } }));
    }

    #[test]
    fn every_scene_disqualifier_blocks() {
        let cases: [(SceneFacts, Blocker); 10] = [
            (SceneFacts { locked: true, ..Default::default() }, Blocker::Locked),
            (SceneFacts { overview_open: true, ..Default::default() }, Blocker::OverviewOpen),
            (SceneFacts { switcher_open: true, ..Default::default() }, Blocker::SwitcherOpen),
            (SceneFacts { osd_active: true, ..Default::default() }, Blocker::OsdActive),
            (SceneFacts { drag_snap_preview: true, ..Default::default() }, Blocker::DragSnapPreview),
            (SceneFacts { visible_overlay_layers: 1, ..Default::default() }, Blocker::OverlayLayer),
            (SceneFacts { modal_scrim: true, ..Default::default() }, Blocker::ModalScrim),
            (SceneFacts { active_animations: 2, ..Default::default() }, Blocker::Animating),
            (SceneFacts { software_cursor_on_primary: true, ..Default::default() }, Blocker::SoftwareCursor),
            (SceneFacts { zoomed: true, ..Default::default() }, Blocker::Zoomed),
        ];
        for (scene, expected) in cases {
            assert_eq!(blocker(scene, Some(window())), Some(expected));
            assert!(evaluate_direct_scanout(&scene, Some(&window()), SIZE, FORMATS).is_none());
        }
    }

    #[test]
    fn every_window_disqualifier_blocks() {
        let scene = SceneFacts::default();
        let cases: [(Option<WindowFacts>, Blocker); 13] = [
            (None, Blocker::NoFullscreenWindow),
            (Some(WindowFacts { fullscreen: false, ..window() }), Blocker::NoFullscreenWindow),
            (Some(WindowFacts { opacity: 0.99, ..window() }), Blocker::Translucent),
            (Some(WindowFacts { opacity: f32::NAN, ..window() }), Blocker::Translucent),
            (Some(WindowFacts { opaque: false, ..window() }), Blocker::NotOpaque),
            (Some(WindowFacts { covers_output: false, ..window() }), Blocker::NotCoveringOutput),
            (Some(WindowFacts { extra_surfaces: true, ..window() }), Blocker::ExtraSurfaces),
            (Some(WindowFacts { decorated: true, ..window() }), Blocker::Decorated),
            (Some(WindowFacts { buffer_size: (1280, 720), ..window() }), Blocker::SizeMismatch),
            (Some(WindowFacts { transform_matches: false, ..window() }), Blocker::TransformMismatch),
            (Some(WindowFacts { dmabuf: None, ..window() }), Blocker::NotDmabuf),
            (Some(WindowFacts { dmabuf: Some(DmabufFacts { fourcc: XRGB, modifier: 7 }), ..window() }), Blocker::IncompatibleFormat),
            (Some(WindowFacts { dmabuf: Some(DmabufFacts { fourcc: 1, modifier: 0 }), ..window() }), Blocker::IncompatibleFormat),
        ];
        for (window, expected) in cases {
            assert_eq!(blocker(scene, window), Some(expected));
        }
        assert_eq!(direct_scanout_blocker(&scene, Some(&window()), (0, 0), FORMATS), Some(Blocker::SizeMismatch));
        assert_eq!(direct_scanout_blocker(&scene, Some(&window()), SIZE, &[]), Some(Blocker::IncompatibleFormat));
    }

    #[test]
    fn modified_plane_format_is_accepted() {
        let window = WindowFacts { dmabuf: Some(DmabufFacts { fourcc: XRGB, modifier: 0x0100_0000_0000_0001 }), ..window() };
        assert!(evaluate_direct_scanout(&SceneFacts::default(), Some(&window), SIZE, FORMATS).is_some());
    }
}
