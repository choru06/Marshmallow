// SPDX-License-Identifier: GPL-3.0-or-later
//! Per-output KMS features driven from compositor state: variable refresh
//! (VRR), the hardware cursor plane and the direct-scanout planner. Every
//! feature fails closed to the plain GLES composition path.

use std::hash::{Hash, Hasher};

use smithay::{
    backend::{
        allocator::{Buffer as _, Fourcc},
        renderer::utils::with_renderer_surface_state,
    },
    desktop::layer_map_for_output,
    input::pointer::CursorImageStatus,
    output::Output,
    utils::Transform,
    wayland::{dmabuf::get_dmabuf, seat::WaylandFocus, shell::wlr_layer::Layer},
};
use tracing::{debug, warn};

use super::{headless::HeadlessBackend, Backend};
use crate::{
    drm_probe::{
        cursor_plane::{can_use_hardware_cursor, plane_position, CursorRequest},
        scanout::{evaluate_direct_scanout, DirectScanoutCandidate, DmabufFacts, SceneFacts, WindowFacts},
    },
    output_config::{match_output_config, AdaptiveSyncMode},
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

    /// `(vrr_capable, vrr_enabled)` as observed on the KMS output.
    pub(crate) fn output_vrr(&self, output: &Output) -> (bool, bool) {
        self.output_backend(output)
            .map_or((false, false), |backend| (backend.vrr_capable(), backend.vrr_enabled()))
    }

    /// Runtime choice first, then `[[output]] adaptive_sync`, then `off`.
    pub(crate) fn adaptive_sync_mode(&self, name: &str) -> AdaptiveSyncMode {
        self.adaptive_sync_overrides.get(name).copied().unwrap_or_else(|| {
            match_output_config(&self.config.outputs, name)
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
        let outputs: Vec<Output> = self.outputs().cloned().collect();
        if !outputs.iter().any(|output| self.output_backend(output).is_some_and(HeadlessBackend::vrr_capable)) {
            return;
        }
        let fullscreen = self.top_fullscreen_window();
        let locked = self.lock.is_locked();
        let mut changed = false;
        for output in outputs {
            let name = output.name();
            if self.vrr_failed.contains(&name) {
                continue;
            }
            let active = fullscreen.as_ref().is_some_and(|window| self.space.outputs_for_element(window).contains(&output));
            let mode = self.adaptive_sync_mode(&name);
            let Some(backend) = self.output_backend_mut(&output).filter(|backend| backend.vrr_capable()) else { continue };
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
                    || crate::zoom::is_zoomed(self.zoom_factor),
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
    let overlay_layers = layer_map_for_output(scene.output).layers()
        .filter(|layer| matches!(layer.layer(), Layer::Top | Layer::Overlay)).count();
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
    let window = scene.fullscreen.first().and_then(|window| {
        let surface = window.wl_surface()?;
        let (buffer, size, transform, buffer_scale) = with_renderer_surface_state(&surface, |state| {
            (state.buffer().cloned(), state.buffer_size(), state.buffer_transform(), state.buffer_scale())
        })?;
        let dmabuf = buffer.as_ref().and_then(|buffer| get_dmabuf(buffer).ok()).map(|dmabuf| DmabufFacts {
            fourcc: dmabuf.format().code as u32,
            modifier: u64::from(dmabuf.format().modifier),
        });
        let output_scale = scene.output.current_scale();
        let covers = scene.space.element_geometry(window).zip(scene.space.output_geometry(scene.output))
            .is_some_and(|(window, output)| window.contains_rect(output));
        let size = size?;
        Some(WindowFacts {
            fullscreen: true,
            opacity: 1.0,
            opaque: dmabuf.is_some_and(|dmabuf| is_opaque_format(dmabuf.fourcc)),
            covers_output: covers,
            buffer_size: (size.w.saturating_mul(buffer_scale), size.h.saturating_mul(buffer_scale)),
            transform_matches: transform == Transform::Normal
                && scene.output.current_transform() == Transform::Normal
                && f64::from(buffer_scale) == output_scale.fractional_scale(),
            dmabuf,
        })
    });
    (facts, window)
}

/// Planner verdict for the frame about to be composited. The KMS client
/// buffer commit is not wired yet, so this is telemetry and a regression
/// guard: composition remains the only presentation path.
pub(crate) fn direct_scanout_verdict(
    scene: &Scene<'_>,
    plane_formats: &[(u32, u64)],
) -> Option<DirectScanoutCandidate> {
    let mode = scene.output.current_mode()?;
    let (facts, window) = scanout_facts(scene);
    evaluate_direct_scanout(&facts, window.as_ref(), (mode.size.w, mode.size.h), plane_formats)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{ipc::IpcRequest, output_config::OutputConfig, test_support::TestServer};

    fn config(name: &str, mode: Option<AdaptiveSyncMode>) -> OutputConfig {
        OutputConfig { name: name.into(), scale: None, transform: None, position: None, mode: None, adaptive_sync: mode }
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
