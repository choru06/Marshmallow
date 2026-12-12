// SPDX-License-Identifier: GPL-3.0-or-later
use std::{
    fs,
    path::{Path, PathBuf},
};

use smithay::backend::{
    drm::{DrmNode, NodeType},
    udev::UdevBackend,
};

pub(super) fn automatic(path: &Path, render: &Path, single_connector: Option<&str>) -> bool {
    path == Path::new("auto") && render == Path::new("auto") && single_connector == Some("auto")
}

pub(super) fn preferred<'a>(
    monitor: &'a UdevBackend,
    default: Option<&'a Path>,
) -> Option<&'a Path> {
    let Ok(entries) = fs::read_dir("/sys/class/drm") else {
        return default;
    };
    let cards = monitor.device_list().map(|(id, path)| {
        let renderable = DrmNode::from_path(path).is_ok_and(|node| {
            node.ty() == NodeType::Primary
                && node.dev_id() == id
                && matches!(node.node_with_type(NodeType::Render), Some(Ok(render)) if render.ty() == NodeType::Render)
        });
        (path, renderable)
    });
    select(
        default,
        cards,
        entries.flatten().map(|entry| entry.path()),
        |path| fs::read_to_string(path).ok(),
    )
}

fn select<'a>(
    default: Option<&'a Path>,
    cards: impl IntoIterator<Item = (&'a Path, bool)>,
    connectors: impl IntoIterator<Item = PathBuf>,
    status: impl Fn(&Path) -> Option<String>,
) -> Option<&'a Path> {
    let cards: Vec<_> = cards
        .into_iter()
        .filter_map(|(path, renderable)| renderable.then_some(path))
        .collect();
    let mut probes = Vec::new();
    for entry in connectors {
        let Some((card, port)) = entry
            .file_name()
            .and_then(|s| s.to_str())
            .and_then(|s| s.split_once('-'))
        else {
            continue;
        };
        let Some((kind, index)) = port.rsplit_once('-') else {
            continue;
        };
        if kind.is_empty() || index.is_empty() || !index.bytes().all(|b| b.is_ascii_digit()) {
            continue;
        }
        let Some(&path) = cards
            .iter()
            .find(|path| path.file_name() == Some(card.as_ref()))
        else {
            continue;
        };
        let panel = crate::input_mapping::is_builtin_panel(port);
        probes.push((!panel, Some(path) != default, path, entry));
    }

    // Read cached panel status first. A confirmed panel needs no external
    // port queries or DRM opens on the other GPU. Paths break non-boot ties.
    probes.sort_unstable();
    for (_, _, path, entry) in probes {
        if matches!(
            status(&entry.join("status")).as_deref(),
            Some("connected" | "connected\n")
        ) {
            return Some(path);
        }
    }
    default
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_fully_automatic_login_can_reselect_the_gpu() {
        let auto = Path::new("auto");
        assert!(automatic(auto, auto, Some("auto")));
        assert!(!automatic(Path::new("/dev/dri/card0"), auto, Some("auto")));
        assert!(!automatic(
            auto,
            Path::new("/dev/dri/renderD128"),
            Some("auto")
        ));
        assert!(!automatic(auto, auto, Some("DP-1")));
        // Multi-connector login and VT resume have no single connector request.
        assert!(!automatic(auto, auto, None));
    }

    #[test]
    fn connected_panel_beats_the_boot_gpu_without_reading_external_ports() {
        let boot = Path::new("/dev/dri/card0");
        let other = Path::new("/dev/dri/card1");
        for panel in ["eDP-1", "LVDS-1", "DSI-1"] {
            let internal = PathBuf::from(format!("card1-{panel}"));
            let selected = select(
                Some(boot),
                [(boot, true), (other, true)],
                [PathBuf::from("card0-HDMI-A-1"), internal.clone()],
                |path| {
                    assert_eq!(path, internal.join("status"));
                    Some("connected\n".into())
                },
            );
            assert_eq!(selected, Some(other), "{panel}");
        }
    }

    #[test]
    fn connected_render_gpu_replaces_renderless_boot_device() {
        let boot = Path::new("/dev/dri/card0");
        let other = Path::new("/dev/dri/card1");
        let selected = select(
            Some(boot),
            [(boot, false), (other, true)],
            ["card0-eDP-1", "card1-DP-1"].map(PathBuf::from),
            |_| Some("connected".into()),
        );
        assert_eq!(selected, Some(other));
    }

    #[test]
    fn disconnected_panel_yields_to_a_connected_external_display() {
        let boot = Path::new("/dev/dri/card0");
        let other = Path::new("/dev/dri/card1");
        let selected = select(
            Some(boot),
            [(boot, true), (other, true)],
            ["card0-eDP-1", "card1-HDMI-A-1"].map(PathBuf::from),
            |path| match path.to_str()? {
                "card0-eDP-1/status" => Some("disconnected".into()),
                "card1-HDMI-A-1/status" => Some("connected".into()),
                _ => None,
            },
        );
        assert_eq!(selected, Some(other));
    }

    #[test]
    fn default_wins_ties_regardless_of_device_order() {
        let boot = Path::new("/dev/dri/card1");
        let other = Path::new("/dev/dri/card0");
        for ports in [
            ["card0-DP-1", "card1-HDMI-A-1"],
            ["card0-eDP-1", "card1-DSI-1"],
        ] {
            let selected = select(
                Some(boot),
                [(other, true), (boot, true)],
                ports.map(PathBuf::from),
                |_| Some("connected".into()),
            );
            assert_eq!(selected, Some(boot));
        }
    }

    #[test]
    fn inconclusive_status_or_another_seats_panel_keeps_the_default() {
        let boot = Path::new("/dev/dri/card0");
        let other = Path::new("/dev/dri/card1");
        for status in [
            None,
            Some("unknown"),
            Some("disconnected"),
            Some("connected?"),
        ] {
            let selected = select(
                Some(boot),
                [(boot, true), (other, true)],
                ["card10-eDP-1", "card1-eDP-1"].map(PathBuf::from),
                |path| {
                    assert_eq!(path, Path::new("card1-eDP-1/status"));
                    status.map(str::to_owned)
                },
            );
            assert_eq!(selected, Some(boot));
        }
    }

    #[test]
    fn incomplete_connector_names_are_not_evidence_of_a_panel() {
        let boot = Path::new("/dev/dri/card0");
        let other = Path::new("/dev/dri/card1");
        let selected = select(
            Some(boot),
            [(boot, true), (other, true)],
            ["card1-eDP", "card1-eDP-", "card1-eDP-unknown"].map(PathBuf::from),
            |_| Some("connected".into()),
        );
        assert_eq!(selected, Some(boot));
    }
}
