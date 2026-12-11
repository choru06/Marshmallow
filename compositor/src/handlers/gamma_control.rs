// SPDX-License-Identifier: GPL-3.0-or-later
//! `zwlr_gamma_control_manager_v1` (Night Light) for trusted clients.
//!
//! `State::gamma_control` holds the ownership/ramp state. The backend reports each
//! CRTC's ramp size via `set_output_gamma_size`; `State::apply_pending_gamma`
//! drains `take_dirty_outputs()` to program the hardware (`None` means identity).
//! `State::handle_output_removed` calls `output_removed`, and a resumed VT calls
//! `reapply_all` so Night Light survives a VT switch or suspend.

use std::{collections::HashMap, io, os::unix::fs::FileExt};

use smithay::{
    output::Output,
    reexports::{
        wayland_protocols_wlr::gamma_control::v1::server::{
            zwlr_gamma_control_manager_v1::{self, ZwlrGammaControlManagerV1},
            zwlr_gamma_control_v1::{self, ZwlrGammaControlV1},
        },
        wayland_server::{
            backend::ClientId, Client, DataInit, Dispatch, DisplayHandle, GlobalDispatch, New,
            Resource,
        },
    },
};

use crate::state::State;

pub const MAX_GAMMA_SIZE: usize = 4096;
const MIN_GAMMA_SIZE: usize = 2;

pub(crate) fn supported_size(size: usize) -> bool {
    (MIN_GAMMA_SIZE..=MAX_GAMMA_SIZE).contains(&size)
}

/// Per-channel 16-bit lookup tables, `size` entries each.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct GammaRamp {
    pub red: Vec<u16>,
    pub green: Vec<u16>,
    pub blue: Vec<u16>,
}

impl GammaRamp {
    /// A linear (no-op) ramp.
    pub fn identity(size: usize) -> Self {
        let last = size.saturating_sub(1) as u64;
        let channel: Vec<u16> = (0..size as u64)
            .map(|i| {
                if last == 0 {
                    u16::MAX
                } else {
                    (i * u64::from(u16::MAX) / last) as u16
                }
            })
            .collect();
        Self {
            red: channel.clone(),
            green: channel.clone(),
            blue: channel,
        }
    }

    /// Parses the protocol layout: native-endian `u16` tables `[R..., G..., B...]`.
    pub fn from_bytes(bytes: &[u8], size: usize) -> Result<Self, &'static str> {
        if size == 0 {
            return Err("gamma size must not be zero");
        }
        let expected = size
            .checked_mul(6)
            .ok_or("gamma size overflows the byte count")?;
        if bytes.len() != expected {
            return Err("gamma table has the wrong byte length");
        }
        let mut values = bytes
            .chunks_exact(2)
            .map(|pair| u16::from_ne_bytes([pair[0], pair[1]]));
        let mut take = |count: usize| values.by_ref().take(count).collect::<Vec<u16>>();
        let red = take(size);
        let green = take(size);
        let blue = take(size);
        Ok(Self { red, green, blue })
    }
}

/// The exclusive controller of an output; implemented by the protocol resource.
pub trait Controller: Clone + PartialEq {
    fn is_alive(&self) -> bool;
    fn send_gamma_size(&self, size: u32);
    fn send_failed(&self);
}

impl Controller for ZwlrGammaControlV1 {
    fn is_alive(&self) -> bool {
        Resource::is_alive(self)
    }

    fn send_gamma_size(&self, size: u32) {
        self.gamma_size(size);
    }

    fn send_failed(&self) {
        self.failed();
    }
}

/// Active exclusive lease on one output.
pub struct GammaEntry<C = ZwlrGammaControlV1> {
    pub controller: C,
    pub gamma_size: usize,
    pub ramp: Option<GammaRamp>,
}

/// Result of applying a `set_gamma` payload.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SetGamma {
    /// Not the current owner; ignored.
    Ignored,
    Applied,
    /// Wrong length/format; ownership was released and the output reset.
    Invalid,
}

pub struct GammaControlState<C = ZwlrGammaControlV1> {
    entries: HashMap<String, GammaEntry<C>>,
    sizes: HashMap<String, usize>,
    dirty_outputs: Vec<String>,
}

impl<C> Default for GammaControlState<C> {
    fn default() -> Self {
        Self {
            entries: HashMap::new(),
            sizes: HashMap::new(),
            dirty_outputs: Vec::new(),
        }
    }
}

impl GammaControlState<ZwlrGammaControlV1> {
    /// Publish version 1 to trusted clients only (see `GlobalDispatch::can_view`).
    pub fn register(dh: &DisplayHandle) {
        dh.create_global::<State, ZwlrGammaControlManagerV1, _>(1, ());
    }
}

/// Free-function form of [`GammaControlState::register`], matching the other handlers.
pub fn register(dh: &DisplayHandle) {
    GammaControlState::<ZwlrGammaControlV1>::register(dh);
}

impl<C: Controller> GammaControlState<C> {
    /// The wire size is the exact supported hardware size, never a guess
    /// or a clamp. Changing it invalidates the previous controller contract.
    pub fn set_output_gamma_size(&mut self, output_name: &str, size: usize) {
        let next = supported_size(size).then_some(size);
        if self.gamma_size(output_name) != next {
            self.fail_output(output_name);
        }
        if let Some(size) = next {
            self.sizes.insert(output_name.to_owned(), size);
        } else {
            self.sizes.remove(output_name);
        }
    }

    pub fn gamma_size(&self, output_name: &str) -> Option<usize> {
        self.sizes.get(output_name).copied()
    }

    /// Hardware rejection retires ownership and queues one identity reset.
    /// A failed reset without an owner must not create an infinite retry.
    pub fn fail_output(&mut self, output_name: &str) {
        if let Some(entry) = self.entries.remove(output_name) {
            if entry.controller.is_alive() {
                entry.controller.send_failed();
            }
            self.mark_dirty(output_name);
        }
    }

    pub fn ramp_for(&self, output_name: &str) -> Option<&GammaRamp> {
        self.entries
            .get(output_name)
            .and_then(|entry| entry.ramp.as_ref())
    }

    /// Pending hardware updates: `Some(ramp)` to program, `None` to reset to identity.
    pub fn take_dirty_outputs(&mut self) -> Vec<(String, Option<GammaRamp>)> {
        std::mem::take(&mut self.dirty_outputs)
            .into_iter()
            .map(|name| {
                let ramp = self.ramp_for(&name).cloned();
                (name, ramp)
            })
            .collect()
    }

    fn mark_dirty(&mut self, output_name: &str) {
        if !self.dirty_outputs.iter().any(|name| name == output_name) {
            self.dirty_outputs.push(output_name.to_owned());
        }
    }

    /// Exclusive acquisition. A rejected controller receives `failed`; an
    /// acquired one receives `gamma_size`. Returns whether it became the owner.
    pub fn acquire(&mut self, output_name: &str, controller: C) -> bool {
        if self
            .entries
            .get(output_name)
            .is_some_and(|entry| entry.controller.is_alive())
        {
            controller.send_failed();
            return false;
        }
        // A dead owner never ran `destroyed`: its ramp must not outlive it.
        if self.entries.remove(output_name).is_some() {
            self.mark_dirty(output_name);
        }
        let Some(gamma_size) = self.gamma_size(output_name) else {
            controller.send_failed();
            return false;
        };
        controller.send_gamma_size(gamma_size as u32);
        self.entries.insert(
            output_name.to_owned(),
            GammaEntry {
                controller,
                gamma_size,
                ramp: None,
            },
        );
        true
    }

    /// Ramp byte length `controller` must send for `output_name`, if it owns it.
    pub fn expected_bytes(&self, output_name: &str, controller: &C) -> Option<usize> {
        self.entries
            .get(output_name)
            .filter(|entry| &entry.controller == controller)
            .map(|entry| entry.gamma_size * 3 * 2)
    }

    /// Apply the bytes read from a `set_gamma` fd.
    pub fn apply_bytes(&mut self, output_name: &str, controller: &C, bytes: &[u8]) -> SetGamma {
        let Some(entry) = self
            .entries
            .get_mut(output_name)
            .filter(|entry| &entry.controller == controller)
        else {
            return SetGamma::Ignored;
        };
        match GammaRamp::from_bytes(bytes, entry.gamma_size) {
            Ok(ramp) => {
                entry.ramp = Some(ramp);
                self.mark_dirty(output_name);
                SetGamma::Applied
            }
            Err(_) => {
                self.entries.remove(output_name);
                self.mark_dirty(output_name);
                SetGamma::Invalid
            }
        }
    }

    /// Controller destroyed or disconnected: restore identity if it was the owner.
    /// Returns `true` when ownership was released.
    pub fn release(&mut self, controller: &C) -> bool {
        let Some(name) = self
            .entries
            .iter()
            .find(|(_, entry)| &entry.controller == controller)
            .map(|(name, _)| name.clone())
        else {
            return false;
        };
        self.entries.remove(&name);
        self.mark_dirty(&name);
        true
    }

    #[cfg(any(test, feature = "native-session"))]
    /// After a VT switch/suspend the CRTC LUTs are gone: queue every active ramp again.
    pub fn reapply_all(&mut self) {
        let mut names: Vec<String> = self
            .entries
            .iter()
            .filter(|(_, entry)| entry.ramp.is_some())
            .map(|(name, _)| name.clone())
            .collect();
        names.sort();
        for name in names {
            self.mark_dirty(&name);
        }
    }

    /// Whether a client currently holds a ramp for the output.
    pub fn is_active(&self, output_name: &str) -> bool {
        self.ramp_for(output_name).is_some()
    }

    /// The output went away: fail its controller and forget everything about it.
    pub fn output_removed(&mut self, output_name: &str) {
        if let Some(entry) = self.entries.remove(output_name) {
            if entry.controller.is_alive() {
                entry.controller.send_failed();
            }
        }
        self.sizes.remove(output_name);
        self.dirty_outputs.retain(|name| name != output_name);
    }
}

/// Resource data: the output this controller was requested for, if it resolved.
pub struct GammaControlData {
    output_name: Option<String>,
}

impl GlobalDispatch<ZwlrGammaControlManagerV1, ()> for State {
    fn can_view(client: Client, _: &()) -> bool {
        crate::state::is_trusted(&client)
    }

    fn bind(
        _: &mut Self,
        _: &DisplayHandle,
        _: &Client,
        resource: New<ZwlrGammaControlManagerV1>,
        _: &(),
        init: &mut DataInit<'_, Self>,
    ) {
        init.init(resource, ());
    }
}

impl Dispatch<ZwlrGammaControlManagerV1, ()> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        _: &ZwlrGammaControlManagerV1,
        request: zwlr_gamma_control_manager_v1::Request,
        _: &(),
        _: &DisplayHandle,
        init: &mut DataInit<'_, Self>,
    ) {
        match request {
            zwlr_gamma_control_manager_v1::Request::GetGammaControl { id, output } => {
                let target = Output::from_resource(&output).and_then(|output| {
                    let size = state.gamma_output_size(&output)?;
                    Some((output.name(), size))
                });
                let name = target.as_ref().map(|(name, _)| name.clone());
                let control = init.init(
                    id,
                    GammaControlData {
                        output_name: name.clone(),
                    },
                );
                match target {
                    Some((name, size)) => {
                        state.gamma_control.set_output_gamma_size(&name, size);
                        state.gamma_control.acquire(&name, control);
                    }
                    None => control.failed(),
                }
            }
            zwlr_gamma_control_manager_v1::Request::Destroy => {}
            _ => {}
        }
    }
}

/// The protocol describes a memory-mappable table, not a byte stream.
/// Never wait for EOF on a pipe/socket or consume a shared file offset.
fn read_bounded(fd: std::os::fd::OwnedFd, limit: usize) -> io::Result<Vec<u8>> {
    let file = std::fs::File::from(fd);
    let invalid = || io::Error::new(io::ErrorKind::InvalidData, "invalid gamma table descriptor");
    if !(MIN_GAMMA_SIZE * 6..=MAX_GAMMA_SIZE * 6).contains(&limit) {
        return Err(invalid());
    }
    let metadata = file.metadata()?;
    if !metadata.is_file() || metadata.len() != limit as u64 {
        return Err(invalid());
    }
    let mut bytes = vec![0; limit];
    file.read_exact_at(&mut bytes, 0)?;
    // Reject a resized table instead of accepting a prefix of a longer file.
    if file.metadata()?.len() != limit as u64 {
        return Err(invalid());
    }
    Ok(bytes)
}

impl Dispatch<ZwlrGammaControlV1, GammaControlData> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        resource: &ZwlrGammaControlV1,
        request: zwlr_gamma_control_v1::Request,
        data: &GammaControlData,
        _: &DisplayHandle,
        _: &mut DataInit<'_, Self>,
    ) {
        match request {
            zwlr_gamma_control_v1::Request::SetGamma { fd } => {
                let Some(name) = data.output_name.as_deref() else {
                    return;
                };
                // Stale or failed controllers are inert; their fd is simply dropped.
                let Some(expected) = state.gamma_control.expected_bytes(name, resource) else {
                    return;
                };
                let bytes = read_bounded(fd, expected).unwrap_or_default();
                match state.gamma_control.apply_bytes(name, resource, &bytes) {
                    SetGamma::Applied => state.needs_redraw = true,
                    SetGamma::Invalid => {
                        state.needs_redraw = true;
                        resource.post_error(
                            zwlr_gamma_control_v1::Error::InvalidGamma,
                            "invalid gamma table size",
                        );
                    }
                    SetGamma::Ignored => {}
                }
            }
            zwlr_gamma_control_v1::Request::Destroy => {
                if state.gamma_control.release(resource) {
                    state.needs_redraw = true;
                }
            }
            _ => {}
        }
    }

    fn destroyed(state: &mut Self, _: ClientId, resource: &ZwlrGammaControlV1, _: &GammaControlData) {
        if state.gamma_control.release(resource) {
            state.needs_redraw = true;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{cell::RefCell, rc::Rc};

    #[derive(Clone)]
    struct Mock {
        id: u32,
        alive: Rc<RefCell<bool>>,
        log: Rc<RefCell<Vec<String>>>,
    }

    impl Mock {
        fn new(id: u32) -> Self {
            Self {
                id,
                alive: Rc::new(RefCell::new(true)),
                log: Rc::new(RefCell::new(Vec::new())),
            }
        }

        fn log(&self) -> Vec<String> {
            self.log.borrow().clone()
        }
    }

    impl PartialEq for Mock {
        fn eq(&self, other: &Self) -> bool {
            self.id == other.id
        }
    }

    impl Controller for Mock {
        fn is_alive(&self) -> bool {
            *self.alive.borrow()
        }

        fn send_gamma_size(&self, size: u32) {
            self.log.borrow_mut().push(format!("size {size}"));
        }

        fn send_failed(&self) {
            self.log.borrow_mut().push("failed".into());
        }
    }

    fn bytes_for(red: &[u16], green: &[u16], blue: &[u16]) -> Vec<u8> {
        red.iter()
            .chain(green)
            .chain(blue)
            .flat_map(|value| value.to_ne_bytes())
            .collect()
    }

    #[test]
    fn gamma_fd_uses_table_start_without_changing_shared_offset() {
        use std::io::{Seek, SeekFrom, Write};
        use smithay::reexports::rustix::fs::{memfd_create, MemfdFlags};
        let mut file = std::fs::File::from(memfd_create("gamma-test", MemfdFlags::CLOEXEC).unwrap());
        let bytes = bytes_for(&[0, 65535], &[0, 40000], &[0, 20000]);
        file.write_all(&bytes).unwrap();
        let clone = file.try_clone().unwrap();
        assert_eq!(read_bounded(clone.into(), bytes.len()).unwrap(), bytes);
        assert_eq!(file.stream_position().unwrap(), bytes.len() as u64);
        file.seek(SeekFrom::Start(3)).unwrap();
        assert_eq!(read_bounded(file.try_clone().unwrap().into(), bytes.len()).unwrap(), bytes);
        assert_eq!(file.stream_position().unwrap(), 3);
        for len in [0, 11, 13, 24_577] {
            file.set_len(len).unwrap();
            assert!(read_bounded(file.try_clone().unwrap().into(), 12).is_err());
        }
    }

    #[test]
    fn gamma_fd_rejects_open_streams_without_waiting_for_eof() {
        use std::os::unix::net::UnixStream;
        let (reader, _writer) = UnixStream::pair().unwrap();
        assert!(read_bounded(reader.into(), 12).is_err());
        let (reader, _writer) = smithay::reexports::rustix::pipe::pipe().unwrap();
        assert!(read_bounded(reader, 12).is_err());
    }

    #[test]
    fn from_bytes_parses_rgb_order() {
        let bytes = bytes_for(&[1, 2], &[3, 4], &[5, 6]);
        let ramp = GammaRamp::from_bytes(&bytes, 2);
        assert_eq!(
            ramp,
            Ok(GammaRamp {
                red: vec![1, 2],
                green: vec![3, 4],
                blue: vec![5, 6],
            })
        );
    }

    #[test]
    fn from_bytes_rejects_short_oversized_and_zero_size() {
        let bytes = bytes_for(&[1, 2], &[3, 4], &[5, 6]);
        assert!(GammaRamp::from_bytes(&bytes[..bytes.len() - 1], 2).is_err());
        let mut long = bytes.clone();
        long.push(0);
        assert!(GammaRamp::from_bytes(&long, 2).is_err());
        assert!(GammaRamp::from_bytes(&bytes, 3).is_err());
        assert!(GammaRamp::from_bytes(&[], 0).is_err());
        assert!(GammaRamp::from_bytes(&bytes, usize::MAX).is_err());
    }

    #[test]
    fn identity_is_linear_and_full_range() {
        let ramp = GammaRamp::identity(256);
        assert_eq!(ramp.red.len(), 256);
        assert_eq!(ramp.red[0], 0);
        assert_eq!(ramp.red[255], u16::MAX);
        assert!(ramp.red.windows(2).all(|pair| pair[0] < pair[1]));
        assert_eq!(ramp.red, ramp.green);
        assert_eq!(ramp.green, ramp.blue);
    }

    #[test]
    fn unregistered_output_rejects_controller() {
        let mut state = GammaControlState::<Mock>::default();
        let owner = Mock::new(1);
        assert!(!state.acquire("DP-1", owner.clone()));
        assert_eq!(owner.log(), ["failed"]);
        assert_eq!(state.expected_bytes("DP-1", &owner), None);
        assert!(state.take_dirty_outputs().is_empty());
    }

    #[test]
    fn unsupported_sizes_do_not_advertise_a_fake_gamma_table() {
        let mut state = GammaControlState::<Mock>::default();
        assert_eq!(state.gamma_size("DP-1"), None);
        for size in [0, 1, MAX_GAMMA_SIZE + 1, 1 << 20] {
            state.set_output_gamma_size("DP-1", size);
            assert_eq!(state.gamma_size("DP-1"), None);
            let owner = Mock::new(1);
            assert!(!state.acquire("DP-1", owner.clone()));
            assert_eq!(owner.log(), ["failed"]);
        }
        for size in [2, 256, 1024, MAX_GAMMA_SIZE] {
            state.set_output_gamma_size("DP-1", size);
            assert_eq!(state.gamma_size("DP-1"), Some(size));
        }
    }

    #[test]
    fn hardware_size_change_and_failed_commit_retire_only_the_affected_owner() {
        let mut state = GammaControlState::<Mock>::default();
        state.set_output_gamma_size("DP-1", 2);
        state.set_output_gamma_size("DP-2", 2);
        let first = Mock::new(1);
        let second = Mock::new(2);
        assert!(state.acquire("DP-1", first.clone()));
        assert!(state.acquire("DP-2", second.clone()));
        let bytes = bytes_for(&[0, 9], &[0, 9], &[0, 9]);
        assert_eq!(state.apply_bytes("DP-1", &first, &bytes), SetGamma::Applied);
        state.set_output_gamma_size("DP-1", 2);
        assert_eq!(first.log(), ["size 2"]);
        state.set_output_gamma_size("DP-1", 4);
        assert_eq!(first.log(), ["size 2", "failed"]);
        assert_eq!(state.expected_bytes("DP-1", &first), None);
        assert_eq!(state.expected_bytes("DP-2", &second), Some(12));
        assert_eq!(state.take_dirty_outputs(), [("DP-1".to_owned(), None)]);
        let replacement = Mock::new(3);
        assert!(state.acquire("DP-1", replacement.clone()));
        assert_eq!(replacement.log(), ["size 4"]);
        state.fail_output("DP-1");
        state.fail_output("DP-1");
        assert_eq!(replacement.log(), ["size 4", "failed"]);
        assert_eq!(state.take_dirty_outputs(), [("DP-1".to_owned(), None)]);
        assert!(state.take_dirty_outputs().is_empty());
        assert_eq!(second.log(), ["size 2"]);
    }

    #[test]
    fn second_controller_is_rejected_while_first_is_alive() {
        let mut state = GammaControlState::<Mock>::default();
        state.set_output_gamma_size("DP-1", 2);
        let first = Mock::new(1);
        let second = Mock::new(2);
        assert!(state.acquire("DP-1", first.clone()));
        assert!(!state.acquire("DP-1", second.clone()));
        assert_eq!(first.log(), ["size 2"]);
        assert_eq!(second.log(), ["failed"]);
        // The loser cannot write; the owner can.
        let bytes = bytes_for(&[0, 9], &[0, 9], &[0, 9]);
        assert_eq!(state.apply_bytes("DP-1", &second, &bytes), SetGamma::Ignored);
        assert_eq!(state.apply_bytes("DP-1", &first, &bytes), SetGamma::Applied);
        // A dead owner no longer blocks a new one.
        *first.alive.borrow_mut() = false;
        assert!(state.acquire("DP-1", Mock::new(3)));
        assert!(state.ramp_for("DP-1").is_none());
    }

    #[test]
    fn applied_ramp_is_dirty_then_reset_on_disconnect() {
        let mut state = GammaControlState::<Mock>::default();
        state.set_output_gamma_size("DP-1", 2);
        let owner = Mock::new(1);
        assert!(state.acquire("DP-1", owner.clone()));
        assert_eq!(state.expected_bytes("DP-1", &owner), Some(12));

        let bytes = bytes_for(&[0, 65535], &[0, 40000], &[0, 20000]);
        assert_eq!(state.apply_bytes("DP-1", &owner, &bytes), SetGamma::Applied);
        let dirty = state.take_dirty_outputs();
        assert_eq!(dirty.len(), 1);
        assert_eq!(dirty[0].0, "DP-1");
        assert!(dirty[0].1.is_some());
        assert!(state.take_dirty_outputs().is_empty());

        assert!(state.release(&owner));
        assert!(state.ramp_for("DP-1").is_none());
        assert_eq!(state.take_dirty_outputs(), [("DP-1".to_owned(), None)]);
        assert!(!state.release(&owner));
    }

    #[test]
    fn invalid_length_releases_ownership_and_resets() {
        let mut state = GammaControlState::<Mock>::default();
        state.set_output_gamma_size("DP-1", 2);
        let owner = Mock::new(1);
        state.acquire("DP-1", owner.clone());
        assert_eq!(state.apply_bytes("DP-1", &owner, &[0; 11]), SetGamma::Invalid);
        assert_eq!(state.take_dirty_outputs(), [("DP-1".to_owned(), None)]);
        assert_eq!(state.expected_bytes("DP-1", &owner), None);
        assert!(state.acquire("DP-1", Mock::new(2)));
    }

    #[test]
    fn output_removed_fails_the_owner_and_clears_state() {
        let mut state = GammaControlState::<Mock>::default();
        state.set_output_gamma_size("DP-1", 256);
        let owner = Mock::new(1);
        state.acquire("DP-1", owner.clone());
        state.output_removed("DP-1");
        assert_eq!(owner.log(), ["size 256", "failed"]);
        assert_eq!(state.expected_bytes("DP-1", &owner), None);
        assert_eq!(state.gamma_size("DP-1"), None);
    }

    #[test]
    fn reapply_all_requeues_only_outputs_with_a_ramp() {
        let mut state = GammaControlState::<Mock>::default();
        for name in ["DP-1", "DP-2"] {
            state.set_output_gamma_size(name, 2);
        }
        let first = Mock::new(1);
        let idle = Mock::new(2);
        state.acquire("DP-1", first.clone());
        state.acquire("DP-2", idle);
        let bytes = bytes_for(&[0, 9], &[0, 8], &[0, 7]);
        assert_eq!(state.apply_bytes("DP-1", &first, &bytes), SetGamma::Applied);
        assert!(state.is_active("DP-1") && !state.is_active("DP-2"));
        assert_eq!(state.take_dirty_outputs().len(), 1);
        assert!(state.take_dirty_outputs().is_empty());

        state.reapply_all();
        state.reapply_all();
        let dirty = state.take_dirty_outputs();
        assert_eq!(dirty.len(), 1);
        assert_eq!(dirty[0].0, "DP-1");
        assert_eq!(dirty[0].1.as_ref().unwrap().red, [0, 9]);
    }

    #[test]
    fn output_removed_drops_pending_dirty_state() {
        let mut state = GammaControlState::<Mock>::default();
        state.set_output_gamma_size("DP-1", 2);
        let owner = Mock::new(1);
        state.acquire("DP-1", owner.clone());
        let bytes = bytes_for(&[0, 9], &[0, 9], &[0, 9]);
        state.apply_bytes("DP-1", &owner, &bytes);
        state.output_removed("DP-1");
        assert!(state.take_dirty_outputs().is_empty());
        state.reapply_all();
        assert!(state.take_dirty_outputs().is_empty());
        assert!(!state.is_active("DP-1"));
    }
}
