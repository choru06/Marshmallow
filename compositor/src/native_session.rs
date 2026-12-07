// SPDX-License-Identifier: GPL-3.0-or-later
//! Experimental native session. Device access is mediated by libseat, not
//! direct opens of privileged primary DRM or input nodes.
use std::{collections::HashSet, fs::File, os::fd::{AsFd, OwnedFd}, path::{Path, PathBuf}};

use smithay::{
    backend::{
        drm::{DrmNode, NodeType},
        libinput::{LibinputInputBackend, LibinputSessionInterface},
        session::{libseat::{LibSeatSession, LibSeatSessionNotifier}, Event, Session},
    },
    reexports::{calloop::LoopHandle, input::Libinput, rustix::fs::OFlags},
};

use crate::{backend::Backend, state::State};

/// Keep the broker's original fd alive until all KMS operations have stopped.
/// The DRM renderer uses a duplicate of the same open file description.
pub struct SeatDevice {
    session: LibSeatSession,
    fd: Option<OwnedFd>,
}

impl SeatDevice {
    pub fn open(session: &LibSeatSession, path: &Path) -> Result<(Self, File), String> {
        let path = path.canonicalize().map_err(|err| format!("DRM device {}: {err}", path.display()))?;
        let node = DrmNode::from_path(&path).map_err(|err| err.to_string())?;
        if node.ty() != NodeType::Primary {
            return Err("native output requires a DRM primary node".into());
        }
        if !session.is_active() {
            return Err("libseat session is not active; start from an active dedicated VT".into());
        }
        let mut session = session.clone();
        let fd = session.open(&path, OFlags::RDWR | OFlags::CLOEXEC | OFlags::NONBLOCK)
            .map_err(|err| err.to_string())?;
        let guard = Self { session, fd: Some(fd) };
        let file = guard.fd.as_ref().ok_or("missing seat device")?.as_fd()
            .try_clone_to_owned().map(File::from).map_err(|err| err.to_string())?;
        let flags = smithay::reexports::rustix::fs::fcntl_getfl(&file).map_err(|err| err.to_string())?;
        smithay::reexports::rustix::fs::fcntl_setfl(&file, flags | OFlags::NONBLOCK)
            .map_err(|err| err.to_string())?;
        Ok((guard, file))
    }

    pub fn is_active(&self) -> bool {
        self.session.is_active()
    }
}

impl Drop for SeatDevice {
    fn drop(&mut self) {
        if let Some(fd) = self.fd.take() {
            if let Err(err) = self.session.close(fd) {
                tracing::warn!(%err, "libseat DRM device release failed");
            }
        }
    }
}

pub fn open() -> Result<(LibSeatSession, LibSeatSessionNotifier), String> {
    let (session, notifier) = LibSeatSession::new().map_err(|err| err.to_string())?;
    if !session.is_active() {
        return Err("libseat session is not active; use an active dedicated VT".into());
    }
    Ok((session, notifier))
}

/// Explicit device paths for now: no auto-discovery or hotplug policy.
/// Libinput opens each device through the same libseat session.
pub fn input(session: &LibSeatSession, paths: &[PathBuf]) -> Result<Option<LibinputInputBackend>, String> {
    if paths.is_empty() {
        return Ok(None);
    }
    let mut context = Libinput::new_from_path(LibinputSessionInterface::from(session.clone()));
    let mut seen = HashSet::new();
    for path in paths {
        let path = path.canonicalize().map_err(|err| format!("input device {}: {err}", path.display()))?;
        let path_str = path.to_str().ok_or("input device path is not UTF-8")?;
        if !path.starts_with("/dev/input") || !path.file_name().and_then(|name| name.to_str())
            .is_some_and(|name| name.strip_prefix("event").is_some_and(|suffix| !suffix.is_empty() && suffix.bytes().all(|byte| byte.is_ascii_digit())))
        {
            return Err(format!("not an evdev device: {}", path.display()));
        }
        if !seen.insert(path.clone()) {
            return Err(format!("duplicate input device: {}", path.display()));
        }
        context.path_add_device(path_str).ok_or_else(|| format!("libinput could not open {path_str}"))?;
    }
    Ok(Some(LibinputInputBackend::new(context)))
}

pub fn register(
    handle: &LoopHandle<'static, State>,
    session: LibSeatSession,
    notifier: LibSeatSessionNotifier,
    input: Option<LibinputInputBackend>,
) -> Result<(), String> {
    // Smithay 0.7 acknowledges PauseSession before notifying us. The first
    // implementation deliberately terminates instead of attempting a resume
    // using stale KMS buffers/permissions. Never submit a disable after pause.
    handle.insert_source(notifier, |event, _, state| {
        if matches!(event, Event::PauseSession) {
            if let Backend::Headless(backend) = &mut state.backend {
                backend.pause_native();
            }
            state.fail_kms("libseat session paused; native session must be restarted");
        }
    }).map_err(|err| err.to_string())?;
    if let Some(input) = input {
        handle.insert_source(input, move |event, _, state| {
            if session.is_active() && matches!(&state.backend, Backend::Headless(backend) if !backend.failed()) {
                state.process_input_event(event);
            }
        }).map_err(|err| err.to_string())?;
    }
    Ok(())
}
