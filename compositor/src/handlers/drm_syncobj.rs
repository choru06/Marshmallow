// SPDX-License-Identifier: GPL-3.0-or-later
//! Explicit sync: `wp_linux_drm_syncobj_manager_v1`.
//!
//! Smithay 0.7 implements the protocol objects, the per-commit point checks
//! and the release side: the renderer's `Buffer` signals the release point
//! when its last reference is dropped (`on_commit_buffer_handler` replaces it
//! or the surface goes away). This module only decides whether to advertise
//! the global. The acquire side is the pre-commit blocker in
//! `handlers/compositor.rs`, which holds a commit until its acquire point has
//! signalled, so the renderer never samples a buffer the client is still
//! writing.
//!
//! The global is created only when the GLES renderer's DRM render node
//! supports timeline syncobjs and `DRM_IOCTL_SYNCOBJ_EVENTFD` (Linux 6.6+).
//! Without the eventfd ioctl the acquire blocker cannot be built, and a
//! client that was offered the global could then hang on a commit.
//
// The advertise check follows Smithay's anvil `udev.rs` (MIT); see
// PROVENANCE.md.

use std::{fs::OpenOptions, io, os::fd::OwnedFd, path::PathBuf};

use smithay::{
    backend::drm::{DrmDeviceFd, DrmNode, NodeType},
    delegate_drm_syncobj,
    reexports::drm::{Device as _, DriverCapability},
    utils::DeviceFd,
    wayland::drm_syncobj::{supports_syncobj_eventfd, DrmSyncobjHandler, DrmSyncobjState},
};
use tracing::{info, warn};

use crate::state::State;

/// Why the render node can or cannot back explicit sync.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Support {
    Supported,
    /// `DRM_CAP_SYNCOBJ_TIMELINE` is missing, zero or unreadable.
    NoTimeline,
    /// The kernel or driver has no `DRM_IOCTL_SYNCOBJ_EVENTFD`.
    NoEventfd,
}

/// Combines the two device checks. The eventfd probe runs only when the
/// timeline capability is present, matching the order a client would need.
pub(crate) fn decide(timeline_cap: io::Result<u64>, eventfd: impl FnOnce() -> bool) -> Support {
    match timeline_cap {
        Ok(value) if value != 0 => {}
        _ => return Support::NoTimeline,
    }
    if eventfd() {
        Support::Supported
    } else {
        Support::NoEventfd
    }
}

fn probe(device: &DrmDeviceFd) -> Support {
    decide(device.get_driver_capability(DriverCapability::TimelineSyncObj), || {
        supports_syncobj_eventfd(device)
    })
}

/// The render node path for `node`; syncobj ioctls are allowed on render
/// nodes, so no DRM master or primary node is needed.
fn render_path(node: &DrmNode) -> Option<PathBuf> {
    if node.ty() == NodeType::Render {
        node.dev_path()
    } else {
        node.dev_path_with_type(NodeType::Render)
    }
}

fn open_import_device(node: &DrmNode) -> io::Result<DrmDeviceFd> {
    let path = render_path(node)
        .ok_or_else(|| io::Error::new(io::ErrorKind::NotFound, "no render node path"))?;
    // std opens with O_CLOEXEC on Linux.
    let file = OpenOptions::new().read(true).write(true).open(path)?;
    Ok(DrmDeviceFd::new(DeviceFd::from(OwnedFd::from(file))))
}

impl State {
    /// Advertises explicit sync if the renderer's DRM node supports it.
    /// Called once by each GLES backend after its dmabuf global; a second
    /// call (another output's renderer) keeps the first device.
    pub(crate) fn advertise_drm_syncobj(&mut self, node: Option<DrmNode>) {
        if self.drm_syncobj_state.is_some() {
            return;
        }
        let Some(node) = node else {
            info!("explicit sync not advertised: the renderer has no DRM render node");
            return;
        };
        let device = match open_import_device(&node) {
            Ok(device) => device,
            Err(err) => {
                warn!(%err, "explicit sync not advertised: cannot open the render node");
                return;
            }
        };
        match probe(&device) {
            Support::Supported => {
                self.drm_syncobj_state =
                    Some(DrmSyncobjState::new::<State>(&self.display_handle, device));
                info!("explicit sync (linux-drm-syncobj-v1) advertised");
            }
            support => info!(?support, "explicit sync not advertised: render node lacks syncobj support"),
        }
    }
}

impl DrmSyncobjHandler for State {
    fn drm_syncobj_state(&mut self) -> Option<&mut DrmSyncobjState> {
        self.drm_syncobj_state.as_mut()
    }
}
delegate_drm_syncobj!(State);

#[cfg(test)]
mod tests {
    use super::{decide, Support};
    use crate::test_support::TestServer;
    use std::io;

    #[test]
    fn advertises_only_with_timeline_and_eventfd() {
        assert_eq!(decide(Ok(1), || true), Support::Supported);
        assert_eq!(decide(Ok(1), || false), Support::NoEventfd);
        assert_eq!(decide(Ok(0), || true), Support::NoTimeline);
        assert_eq!(
            decide(Err(io::Error::from(io::ErrorKind::InvalidInput)), || true),
            Support::NoTimeline
        );
    }

    #[test]
    fn eventfd_probe_is_skipped_without_timeline() {
        let mut probed = false;
        assert_eq!(decide(Ok(0), || { probed = true; true }), Support::NoTimeline);
        assert!(!probed);
    }

    #[test]
    fn pixman_headless_does_not_advertise_syncobj() {
        let mut server = TestServer::new();
        let client = server.connect();
        assert!(server.state.drm_syncobj_state.is_none());
        assert!(client.data.registry_interfaces.iter().any(|name| name == "wl_compositor"));
        assert!(!client
            .data
            .registry_interfaces
            .iter()
            .any(|name| name == "wp_linux_drm_syncobj_manager_v1"));
    }

    #[test]
    fn no_render_node_keeps_syncobj_off() {
        let mut server = TestServer::new();
        server.state.advertise_drm_syncobj(None);
        assert!(server.state.drm_syncobj_state.is_none());
    }
}
