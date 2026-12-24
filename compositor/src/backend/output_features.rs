// SPDX-License-Identifier: GPL-3.0-or-later
//! Per-output KMS features driven from compositor state: variable refresh
//! (VRR), the hardware cursor plane and the direct-scanout planner. Every
//! feature fails closed to the plain GLES composition path.

use std::hash::{Hash, Hasher};

use smithay::{
    backend::{
        allocator::{dmabuf::Dmabuf, format::FormatSet, Buffer as _, Format, Fourcc, Modifier},
        drm::DrmNode,
        renderer::utils::{with_renderer_surface_state, Buffer as RendererBuffer, RendererSurfaceStateUserData},
    },
    desktop::{layer_map_for_output, Window},
    input::pointer::CursorImageStatus,
    output::Output,
    utils::{Rectangle, Transform},
    reexports::wayland_server::Resource,
    reexports::wayland_protocols::wp::linux_dmabuf::zv1::server::zwp_linux_dmabuf_feedback_v1::TrancheFlags,
    wayland::{
        dmabuf::{get_dmabuf, DmabufFeedback, DmabufFeedbackBuilder},
        seat::WaylandFocus,
        shell::wlr_layer::Layer,
    },
};
use tracing::{debug, warn};

use super::{headless::HeadlessBackend, Backend};
use crate::{
    drm_probe::{
        cursor_plane::{can_use_hardware_cursor, plane_position, CursorRequest},
        scanout::{evaluate_direct_scanout, DirectScanoutCandidate, DmabufFacts, SceneFacts, WindowFacts},
    },
    output_config::AdaptiveSyncMode,
    render::Scene,
    state::State,
};

impl State {
    fn slot_output(&self, slot: usize) -> Option<Output> {
        match slot {
            0 => Some(self.output.clone()),
            index => self.extra_outputs.get(index - 1).map(|extra| extra.output.clone()),
        }
    }

    pub(crate) fn output_backend(&self, output: &Output) -> Option<&HeadlessBackend> {
        if output == &self.output {
            return match &self.backend {
                Backend::Headless(backend) => Some(backend),
                Backend::Winit(_) => None,
            };
        }
        self.extra_outputs.iter().find(|extra| &extra.output == output).map(|extra| &extra.backend)
    }

    fn output_backend_mut(&mut self, output: &Output) -> Option<&mut HeadlessBackend> {
        if output == &self.output {
            return match &mut self.backend {
                Backend::Headless(backend) => Some(backend),
                Backend::Winit(_) => None,
            };
        }
        self.extra_outputs.iter_mut().find(|extra| &extra.output == output).map(|extra| &mut extra.backend)
    }

    /// Make, model and serial of the monitor on `output`. A display whose
    /// EDID was read again after a hotplug (another monitor on the same
    /// connector) shows up with its new identity here, even though the
    /// wl_output keeps the make and model it was created with.
    pub(crate) fn output_identity(&self, output: &Output) -> crate::edid::MonitorIdentity {
        let live = self.output_backend(output).and_then(HeadlessBackend::monitor_identity);
        crate::edid::remember(output, live);
        crate::edid::identity(output)
    }

    /// `(vrr_capable, vrr_enabled)` as observed on the KMS output.
    pub(crate) fn output_vrr(&self, output: &Output) -> (bool, bool) {
        self.output_backend(output)
            .map_or((false, false), |backend| (backend.vrr_capable(), backend.vrr_enabled()))
    }

    /// Runtime choice first, then `[[output]] adaptive_sync`, then `off`.
    pub(crate) fn adaptive_sync_mode(&self, name: &str) -> AdaptiveSyncMode {
        self.adaptive_sync_overrides.get(name).copied().unwrap_or_else(|| {
            self.output_preference(name)
                .and_then(|config| config.adaptive_sync)
                .unwrap_or_default()
        })
    }

    pub(crate) fn set_adaptive_sync_override(&mut self, name: &str, mode: AdaptiveSyncMode) {
        self.adaptive_sync_overrides.insert(name.to_owned(), mode);
        self.vrr_failed.remove(name);
    }

    /// Reconcile each capable output's CRTC `VRR_ENABLED` with its policy.
    pub(crate) fn refresh_adaptive_sync(&mut self) {
        let outputs: Vec<Output> = self.outputs()
            .filter(|output| self.output_backend(output).is_some_and(HeadlessBackend::vrr_capable))
            .cloned().collect();
        let locked = self.lock.is_locked();
        let mut changed = false;
        for output in outputs {
            let name = output.name();
            if self.vrr_failed.contains(&name) {
                continue;
            }
            let mode = self.adaptive_sync_mode(&name);
            let active = mode == AdaptiveSyncMode::Fullscreen && self.fullscreen_window_on(&output)
                .is_some_and(|window| self.space.outputs_for_element(&window).contains(&output));
            let Some(backend) = self.output_backend_mut(&output) else { continue };
            let want = crate::drm_probe::effective_vrr(mode, true, active, locked);
            if backend.vrr_enabled() == want || backend.busy() || backend.failed() || backend.is_suspended() {
                continue;
            }
            match backend.set_vrr(want) {
                Ok(()) => {
                    debug!(output = %name, enabled = want, "adaptive sync updated");
                    changed = true;
                }
                Err(err) => {
                    warn!(output = %name, %err, "adaptive sync toggle failed; leaving it as is");
                    self.vrr_failed.insert(name);
                }
            }
        }
        if changed {
            crate::handlers::output_management::sync_outputs(self);
        }
    }

    fn hide_hw_cursor(&mut self, slot: usize) {
        if let Some(output) = self.slot_output(slot) {
            if let Some(backend) = self.output_backend_mut(&output) {
                backend.hide_hw_cursor();
            }
        }
    }

    /// Place the hardware cursor for this output slot (0 = primary) and
    /// report whether it is now showing the pointer. `false` always means the
    /// caller must draw the software cursor; `true` means it must not, so the
    /// cursor is never drawn twice.
    pub(crate) fn drive_hw_cursor(&mut self, slot: usize) -> bool {
        let Some(output) = self.slot_output(slot) else { return false };
        let Some(caps) = self.output_backend(&output).and_then(HeadlessBackend::hw_cursor_caps) else { return false };
        let icon = match self.effective_cursor_status() {
            CursorImageStatus::Named(icon) => Some(icon),
            _ => None,
        };
        let pointer = self.seat.get_pointer().map(|pointer| pointer.current_location());
        let geometry = self.space.output_geometry(&output);
        let blocked = self.lock.is_locked() || self.overview.is_some() || self.overview_exit.is_some();
        let (Some(icon), Some(pointer), Some(geometry), false) = (icon, pointer, geometry, blocked) else {
            self.hide_hw_cursor(slot);
            return false;
        };
        if !geometry.to_f64().contains(pointer) {
            self.hide_hw_cursor(slot);
            return false;
        }
        let scale = output.current_scale().fractional_scale();
        let size = (f64::from(self.config.cursor.software_size()) * scale.clamp(1.0, 4.0)).round() as u32;
        let Some(size) = caps.preferred_size(size) else {
            self.hide_hw_cursor(slot);
            return false;
        };
        let theme = self.config.cursor.theme.clone().or_else(|| self.inherited_cursor_theme.clone());
        let key = {
            let mut hasher = std::collections::hash_map::DefaultHasher::new();
            (format!("{icon:?}"), &theme, size).hash(&mut hasher);
            hasher.finish()
        };
        if self.hw_cursor_images.get(&slot).map_or(true, |(cached, _)| *cached != key) {
            let image = crate::xcursor::load_cursor_for_icon(theme.as_deref(), icon, size);
            self.hw_cursor_images.insert(slot, (key, image));
        }
        let eligible = self.hw_cursor_images.get(&slot).and_then(|(_, image)| image.as_ref()).filter(|image| {
            can_use_hardware_cursor(caps, CursorRequest {
                size: (image.width, image.height),
                transformed: output.current_transform() != Transform::Normal,
                confined_or_zoomed: self.pointer_constrained() || self.pointer_locked()
                    || self.zoom_scene_on(&output).is_some(),
                forced_software: std::env::var_os("MARSHMALLOW_SOFTWARE_CURSOR").is_some_and(|value| value != "0"),
            })
        });
        let Some(image) = eligible else {
            self.hide_hw_cursor(slot);
            return false;
        };
        let position = plane_position(
            ((pointer.x - f64::from(geometry.loc.x)) * scale, (pointer.y - f64::from(geometry.loc.y)) * scale),
            (image.xhot, image.yhot),
        );
        let backend = match slot {
            0 => match &mut self.backend {
                Backend::Headless(backend) => Some(backend),
                Backend::Winit(_) => None,
            },
            index => self.extra_outputs.get_mut(index - 1).map(|extra| &mut extra.backend),
        };
        // A failure already disabled the hardware cursor permanently.
        backend.is_some_and(|backend| {
            backend.show_hw_cursor(key, &image.pixels, (image.width, image.height), (image.xhot, image.yhot), position).is_ok()
        })
    }
}

fn is_opaque_format(fourcc: u32) -> bool {
    Fourcc::try_from(fourcc).is_ok_and(|format| matches!(format,
        Fourcc::Xrgb8888 | Fourcc::Xbgr8888 | Fourcc::Rgbx8888 | Fourcc::Bgrx8888
        | Fourcc::Xrgb2101010 | Fourcc::Xbgr2101010 | Fourcc::Rgb565 | Fourcc::Rgb888 | Fourcc::Bgr888))
}

/// Collect the planner's inputs from the scene that would be composited.
pub(crate) fn scanout_facts(scene: &Scene<'_>) -> (SceneFacts, Option<WindowFacts>) {
    // Top layers (panels) are drawn below fullscreen windows; only the
    // Overlay layer can show above a fullscreen window.
    let overlay_layers = layer_map_for_output(scene.output).layers()
        .filter(|layer| layer.layer() == Layer::Overlay).count();
    let fades = &scene.window_fades;
    let facts = SceneFacts {
        locked: scene.lock.is_some(),
        overview_open: scene.overview.is_some() || scene.overview_exit.is_some(),
        switcher_open: scene.switcher.is_some(),
        osd_active: scene.osd.is_some(),
        drag_snap_preview: scene.drop_preview.is_some()
            || scene.previews.iter().any(Option::is_some)
            || !scene.assist_cards.is_empty(),
        visible_overlay_layers: overlay_layers,
        active_animations: fades.entering.len() + fades.leaving.len() + usize::from(fades.workspace.is_some())
            + scene.close_frames.len() + scene.strip_settle_offsets.len() + usize::from(scene.strip_preview.is_some()),
        modal_scrim: fades.modal_dim.is_some(),
        software_cursor_on_primary: scene.named_cursor.is_some() || scene.cursor.is_some() || scene.dnd_icon.is_some(),
        zoomed: scene.zoom.is_some_and(|(factor, _)| crate::zoom::is_zoomed(factor)),
    };
    let window = scene.fullscreen.first().and_then(|window| window_facts(scene, window));
    (facts, window)
}

fn window_facts(scene: &Scene<'_>, window: &Window) -> Option<WindowFacts> {
    let surface = window.wl_surface()?;
    let (buffer, size, transform, buffer_scale, view) = with_renderer_surface_state(&surface, |state| {
        (state.buffer().cloned(), state.buffer_size(), state.buffer_transform(), state.buffer_scale(), state.view())
    })?;
    let dmabuf = buffer.as_ref().and_then(|buffer| get_dmabuf(buffer).ok()).map(|dmabuf| DmabufFacts {
        fourcc: dmabuf.format().code as u32,
        modifier: u64::from(dmabuf.format().modifier),
    });
    let size = size?;
    let output_scale = scene.output.current_scale();
    // The root buffer must start exactly at the output's corner; with the
    // size check below it then covers every pixel and nothing more.
    let covers = scene.space.output_geometry(scene.output)
        .zip(crate::render::scene_window_root_origin(scene, window))
        .is_some_and(|(output, origin)| origin == output.loc);
    // Any other surface with content (subsurface, popup, dialog) would be
    // drawn over or beside the root buffer, which KMS cannot show.
    let mut drawn_surfaces = 0usize;
    window.with_surfaces(|_, data| {
        // The traversal already holds this surface's state; read it from
        // `data` rather than locking it a second time.
        let has_buffer = data.data_map.get::<RendererSurfaceStateUserData>()
            .and_then(|state| state.lock().ok().map(|state| state.buffer().is_some()))
            .unwrap_or(false);
        if has_buffer { drawn_surfaces += 1; }
    });
    // `buffer_size` is already the logical size after scale and transform.
    let logical_buffer = size;
    // A viewport that crops or scales the buffer changes the picture.
    let plain_view = view.is_some_and(|view| view.offset.x == 0 && view.offset.y == 0
        && view.dst == logical_buffer
        && view.src == Rectangle::from_size(logical_buffer.to_f64()));
    Some(WindowFacts {
        fullscreen: true,
        opacity: crate::shell::window_rule_opacity(window),
        opaque: dmabuf.is_some_and(|dmabuf| is_opaque_format(dmabuf.fourcc)),
        covers_output: covers,
        extra_surfaces: scene.fullscreen.len() > 1 || drawn_surfaces != 1,
        decorated: crate::ssd::window_has_ssd(window, true) || !plain_view,
        buffer_size: (size.w.saturating_mul(buffer_scale), size.h.saturating_mul(buffer_scale)),
        transform_matches: transform == Transform::Normal
            && scene.output.current_transform() == Transform::Normal
            && f64::from(buffer_scale) == output_scale.fractional_scale(),
        dmabuf,
    })
}

/// Planner verdict for the frame about to be presented: `Some` means the
/// fullscreen window's own buffer may be shown by KMS without composition.
pub(crate) fn direct_scanout_verdict(
    scene: &Scene<'_>,
    plane_formats: &[(u32, u64)],
) -> Option<DirectScanoutCandidate> {
    let mode = scene.output.current_mode()?;
    let (facts, window) = scanout_facts(scene);
    evaluate_direct_scanout(&facts, window.as_ref(), (mode.size.w, mode.size.h), plane_formats)
}

/// Dmabuf feedback for the primary output of a native KMS session. Every
/// surface gets `render` (the render node's formats). The fullscreen window
/// gets `scanout`, which first offers the formats the primary plane can show
/// so the client allocates a buffer the planner can hand to KMS.
pub(crate) struct ScanoutFeedback {
    pub(crate) render: DmabufFeedback,
    pub(crate) scanout: DmabufFeedback,
}

/// Primary-plane formats the renderer can also import. A client buffer in
/// the scanout tranche has to work on both paths, because any frame with an
/// overlay is composited from it.
pub(crate) fn scanout_tranche(plane_formats: &[(u32, u64)], renderer_accepts: impl Fn(&Format) -> bool) -> Vec<Format> {
    let mut tranche: Vec<Format> = Vec::new();
    for &(code, modifier) in plane_formats {
        let Ok(code) = Fourcc::try_from(code) else { continue };
        let format = Format { code, modifier: Modifier::from(modifier) };
        if renderer_accepts(&format) && !tranche.contains(&format) {
            tranche.push(format);
        }
    }
    tranche
}

/// Build both feedbacks. `None` when the plane shares no format with the
/// renderer, so clients keep the default feedback alone.
pub(crate) fn scanout_feedback(render_node: &DrmNode, kms_node: &DrmNode, renderer_formats: &FormatSet, plane_formats: &[(u32, u64)]) -> Option<ScanoutFeedback> {
    let tranche = scanout_tranche(plane_formats, |format| renderer_formats.indexset().contains(format));
    if tranche.is_empty() {
        return None;
    }
    let render = DmabufFeedbackBuilder::new(render_node.dev_id(), renderer_formats.clone()).build().ok()?;
    let scanout = DmabufFeedbackBuilder::new(render_node.dev_id(), renderer_formats.clone())
        .add_preference_tranche(kms_node.dev_id(), Some(TrancheFlags::Scanout), tranche)
        .build()
        .ok()?;
    Some(ScanoutFeedback { render, scanout })
}

/// A value built from a key, rebuilt only when the key changes. A missing
/// key drops the value, for example when the output stops being native.
pub(crate) struct FeedbackCache<K, V> {
    key: Option<K>,
    value: Option<V>,
}

impl<K, V> Default for FeedbackCache<K, V> {
    fn default() -> Self {
        Self { key: None, value: None }
    }
}

impl<K: PartialEq, V> FeedbackCache<K, V> {
    pub(crate) fn refresh(&mut self, key: Option<K>, build: impl FnOnce(&K) -> Option<V>) -> Option<&V> {
        match key {
            None => {
                self.key = None;
                self.value = None;
            }
            Some(key) if self.key.as_ref() != Some(&key) => {
                self.value = build(&key);
                self.key = Some(key);
            }
            Some(_) => {}
        }
        self.value.as_ref()
    }
}

/// What the feedback of a secondary output is built from: its own KMS
/// device, its mode and the formats its primary plane still shows.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct ScanoutFeedbackKey {
    pub(crate) kms_node: DrmNode,
    pub(crate) mode: ((i32, i32), i32),
    pub(crate) plane_formats: u64,
}

/// Fingerprint of a plane format list. A format the plane gave up on leaves
/// the list, which changes the fingerprint and rebuilds the feedback.
pub(crate) fn plane_formats_key(plane_formats: &[(u32, u64)]) -> u64 {
    let mut hasher = std::collections::hash_map::DefaultHasher::new();
    plane_formats.hash(&mut hasher);
    hasher.finish()
}

/// Scanout feedback of one secondary output, built from that output's own
/// render node, KMS device and primary plane formats. It lives in the
/// output's backend, so it goes away with the output.
#[derive(Default)]
pub(crate) struct OutputScanoutFeedback {
    /// The renderer's render node, looked up once.
    render_node: Option<Option<DrmNode>>,
    cache: FeedbackCache<ScanoutFeedbackKey, ScanoutFeedback>,
}

impl OutputScanoutFeedback {
    /// `key` is `None` while the output has no native KMS plane.
    pub(crate) fn get(
        &mut self,
        key: Option<ScanoutFeedbackKey>,
        render_node: impl FnOnce() -> Option<DrmNode>,
        renderer_formats: impl FnOnce() -> Option<FormatSet>,
        plane_formats: &[(u32, u64)],
    ) -> Option<&ScanoutFeedback> {
        let render_node = match key {
            Some(_) => self.render_node.get_or_insert_with(render_node).as_ref(),
            None => None,
        };
        let key = key.filter(|_| render_node.is_some());
        self.cache.refresh(key, |key| scanout_feedback(render_node?, &key.kms_node, &renderer_formats()?, plane_formats))
    }
}

/// The feedback a secondary output sends, as (every other window, its
/// fullscreen window). Its own scanout feedback when it has one. Otherwise
/// the primary's default feedback for every window, so a window that left a
/// fullscreen on the primary does not keep the primary's scanout tranche.
pub(crate) fn secondary_output_feedback<'a, F>(own: Option<(&'a F, &'a F)>, primary_default: Option<&'a F>) -> Option<(&'a F, &'a F)> {
    own.or_else(|| primary_default.map(|default| (default, default)))
}

/// Identity of a client buffer. The object id includes the protocol
/// object's serial, so a destroyed buffer whose number is reused differs.
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) fn buffer_key(buffer: &RendererBuffer) -> u64 {
    let mut hasher = std::collections::hash_map::DefaultHasher::new();
    buffer.id().hash(&mut hasher);
    hasher.finish()
}

/// The fullscreen window and its current client buffer for a frame the
/// planner accepted. The returned `Buffer` keeps the client from reusing the
/// buffer until it is dropped, which must not happen while KMS shows it.
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) fn direct_scanout_buffer(scene: &Scene<'_>) -> Option<(Window, RendererBuffer, Dmabuf)> {
    let window = scene.fullscreen.first()?;
    let surface = window.wl_surface()?;
    let buffer = with_renderer_surface_state(&surface, |state| state.buffer().cloned()).flatten()?;
    let dmabuf = get_dmabuf(&buffer).ok()?.clone();
    Some(((*window).clone(), buffer, dmabuf))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{ipc::IpcRequest, output_config::OutputConfig, test_support::TestServer};

    fn config(name: &str, mode: Option<AdaptiveSyncMode>) -> OutputConfig {
        OutputConfig { name: name.into(), scale: None, transform: None, position: None, mode: None, adaptive_sync: mode }
    }

    #[test]
    fn scanout_tranche_keeps_plane_formats_the_renderer_imports_once() {
        let xrgb = Fourcc::Xrgb8888 as u32;
        let argb = Fourcc::Argb8888 as u32;
        let linear = u64::from(Modifier::Linear);
        let plane = [(xrgb, linear), (argb, linear), (xrgb, linear), (0xdead_beef, linear), (xrgb, 7)];
        // The renderer imports linear buffers only, and not ARGB.
        let tranche = scanout_tranche(&plane, |format| format.modifier == Modifier::Linear && format.code != Fourcc::Argb8888);
        assert_eq!(tranche, vec![Format { code: Fourcc::Xrgb8888, modifier: Modifier::Linear }]);
        assert!(scanout_tranche(&plane, |_| false).is_empty());
        assert!(scanout_tranche(&[], |_| true).is_empty());
    }

    #[test]
    fn secondary_output_uses_its_own_feedback_then_the_primary_default() {
        let (own_default, own_scanout, primary_default) = (1, 2, 3);
        // Its own scanout tranche for the fullscreen window, its own default
        // for every other window.
        let chosen = secondary_output_feedback(Some((&own_default, &own_scanout)), Some(&primary_default)).unwrap();
        assert!(std::ptr::eq(chosen.0, &own_default) && std::ptr::eq(chosen.1, &own_scanout));
        // Without one, even its fullscreen window gets the primary's default,
        // never the primary's scanout tranche.
        let chosen = secondary_output_feedback(None, Some(&primary_default)).unwrap();
        assert!(std::ptr::eq(chosen.0, &primary_default) && std::ptr::eq(chosen.1, &primary_default));
        assert!(secondary_output_feedback(Some((&own_default, &own_scanout)), None).is_some());
        assert!(secondary_output_feedback::<i32>(None, None).is_none());
    }

    #[test]
    fn feedback_cache_rebuilds_only_when_its_key_changes() {
        let mut cache = FeedbackCache::<u32, u32>::default();
        let mut builds = 0;
        assert_eq!(cache.refresh(Some(1), |key| { builds += 1; Some(key * 10) }), Some(&10));
        assert_eq!(cache.refresh(Some(1), |key| { builds += 1; Some(key * 10) }), Some(&10));
        assert_eq!(cache.refresh(Some(2), |key| { builds += 1; Some(key * 10) }), Some(&20));
        // The output went away or stopped being native.
        assert_eq!(cache.refresh(None, |key| { builds += 1; Some(key * 10) }), None);
        assert_eq!(cache.refresh(Some(2), |key| { builds += 1; Some(key * 10) }), Some(&20));
        assert_eq!(builds, 3);
        // A key whose build failed stays without feedback until it changes.
        let mut cache = FeedbackCache::<u32, u32>::default();
        assert_eq!(cache.refresh(Some(1), |_| None), None);
        assert_eq!(cache.refresh(Some(1), |_| Some(1)), None);
        assert_eq!(cache.refresh(Some(2), |_| Some(2)), Some(&2));
    }

    #[test]
    fn plane_formats_key_changes_when_the_plane_gives_up_a_format() {
        let xrgb = Fourcc::Xrgb8888 as u32;
        let linear = u64::from(Modifier::Linear);
        let full = [(xrgb, linear), (xrgb, 7)];
        assert_eq!(plane_formats_key(&full), plane_formats_key(&full.to_vec()));
        assert_ne!(plane_formats_key(&full), plane_formats_key(&full[..1]));
    }

    #[test]
    fn adaptive_sync_mode_prefers_runtime_override_then_exact_then_wildcard() {
        let mut server = TestServer::new();
        server.state.config.outputs = vec![
            config("*", Some(AdaptiveSyncMode::Fullscreen)),
            config("DP-1", Some(AdaptiveSyncMode::On)),
        ];
        assert_eq!(server.state.adaptive_sync_mode("DP-1"), AdaptiveSyncMode::On);
        assert_eq!(server.state.adaptive_sync_mode("HDMI-A-1"), AdaptiveSyncMode::Fullscreen);
        server.state.set_adaptive_sync_override("DP-1", AdaptiveSyncMode::Off);
        assert_eq!(server.state.adaptive_sync_mode("DP-1"), AdaptiveSyncMode::Off);
        server.state.config.outputs.clear();
        assert_eq!(server.state.adaptive_sync_mode("HDMI-A-1"), AdaptiveSyncMode::Off);
    }

    #[test]
    fn headless_outputs_report_no_vrr_and_no_hardware_features() {
        let mut server = TestServer::new();
        server.state.refresh_adaptive_sync();
        assert!(!server.state.drive_hw_cursor(0));
        let json = server.state.handle_ipc_request(IpcRequest::Outputs);
        assert!(json.contains("\"vrr_capable\":false,\"vrr_enabled\":false,\"direct_scanout\":false"), "{json}");
    }
}
