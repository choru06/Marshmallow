// SPDX-License-Identifier: GPL-3.0-or-later
//! Client-provided window icons (xdg-toplevel-icon-v1).
//!
//! Smithay stores the committed icon in the toplevel surface's
//! `ToplevelIconCachedState`. A second, compositor-owned cached state is
//! written next to it whenever the client calls `set_icon` (with an icon or
//! without one), so both become current on the same commit. Its generation
//! is unique per call and keys the shared [`AppIcons`] cache: a new or
//! removed icon is never answered from an older decode, even when the client
//! reuses the same wl_buffer objects with new contents.
//!
//! [`AppIcons`]: crate::app_icons::AppIcons

use std::sync::atomic::{AtomicU64, Ordering};

use smithay::{
    desktop::Window,
    reexports::wayland_server::{
        protocol::{wl_buffer::WlBuffer, wl_shm, wl_surface::WlSurface},
        DisplayHandle, Resource,
    },
    wayland::{
        compositor::{with_states, Cacheable},
        shm::with_buffer_contents,
        xdg_toplevel_icon::ToplevelIconCachedState,
    },
};

use crate::app_icons::{self, ClientIcon, ClientIconKey, ClientIconSource, ShmLayout};

/// Buffers of one icon whose size is even looked at. Smithay replaces a
/// buffer of the same size and scale, so real icons have a handful.
const MAX_CANDIDATES: usize = 64;

/// Zero is never handed out: it means "no client icon was ever set".
static NEXT_SERIAL: AtomicU64 = AtomicU64::new(1);

fn next_serial() -> u64 {
    NEXT_SERIAL.fetch_add(1, Ordering::Relaxed)
}

/// Double-buffered like the icon itself; see the module documentation.
#[derive(Debug, Clone, Copy, Default)]
struct IconSerial {
    surface: u64,
    generation: u64,
}

impl Cacheable for IconSerial {
    fn commit(&mut self, _: &DisplayHandle) -> Self {
        *self
    }

    fn merge_into(self, into: &mut Self, _: &DisplayHandle) {
        *into = self;
    }
}

/// Called from `XdgToplevelIconHandler::set_icon`, after Smithay stored the
/// new (or cleared) icon as pending state of `surface`.
pub fn icon_set(surface: &WlSurface) {
    if !surface.is_alive() {
        return;
    }
    with_states(surface, |states| {
        let mut serial = states.cached_state.get::<IconSerial>();
        let pending = serial.pending();
        if pending.surface == 0 {
            pending.surface = next_serial();
        }
        pending.generation = next_serial();
    });
}

fn shm_layout(format: wl_shm::Format) -> Option<ShmLayout> {
    match format {
        wl_shm::Format::Argb8888 => Some(ShmLayout::Bgra),
        wl_shm::Format::Xrgb8888 => Some(ShmLayout::Bgrx),
        wl_shm::Format::Abgr8888 => Some(ShmLayout::Rgba),
        wl_shm::Format::Xbgr8888 => Some(ShmLayout::Rgbx),
        _ => None,
    }
}

/// Pixel edge of an shm buffer, or 0 when it is not one Smithay manages.
fn buffer_edge(buffer: &WlBuffer) -> u32 {
    with_buffer_contents(buffer, |_, _, spec| u32::try_from(spec.width.max(spec.height)).unwrap_or(0))
        .unwrap_or(0)
}

#[allow(unsafe_code)]
fn copy_from_pool(ptr: *const u8, offset: usize, dst: &mut [u8]) {
    // SAFETY: The caller checked `offset + dst.len() <= pool_len` with
    // `shm_span` inside Smithay's `with_buffer_contents`, which keeps the
    // mapping alive and guards against SIGBUS from a truncated client pool.
    // A raw copy avoids forming a Rust reference to memory the client may
    // change concurrently; torn pixels are harmless.
    unsafe {
        std::ptr::copy_nonoverlapping(ptr.add(offset), dst.as_mut_ptr(), dst.len());
    }
}

/// Copy and convert one buffer. Unknown formats, inconsistent sizes and
/// buffers Smithay does not manage are skipped, never trusted.
fn read_buffer(buffer: &WlBuffer) -> Option<app_icons::Image> {
    with_buffer_contents(buffer, |ptr, len, spec| {
        let layout = shm_layout(spec.format)?;
        let (offset, span) = app_icons::shm_span(spec.offset, spec.width, spec.height, spec.stride, len)?;
        let mut bytes = vec![0u8; span];
        copy_from_pool(ptr, offset, &mut bytes);
        let stride = usize::try_from(spec.stride).ok()?;
        app_icons::shm_image(&bytes, u32::try_from(spec.width).ok()?, u32::try_from(spec.height).ok()?, stride, layout)
    })
    .ok()
    .flatten()
}

fn surface_icon_key(surface: &WlSurface) -> Option<ClientIconKey> {
    if !surface.is_alive() {
        return None;
    }
    with_states(surface, |states| {
        if !states.cached_state.has::<IconSerial>() {
            return None;
        }
        let serial = *states.cached_state.get::<IconSerial>().current();
        (serial.generation != 0).then_some(ClientIconKey { surface: serial.surface, generation: serial.generation })
    })
}

fn read_surface_icon(surface: &WlSurface) -> ClientIcon {
    if !surface.is_alive() {
        return ClientIcon::default();
    }
    let (name, buffers) = with_states(surface, |states| {
        let mut cached = states.cached_state.get::<ToplevelIconCachedState>();
        let current = cached.current();
        let buffers: Vec<WlBuffer> =
            current.buffers().iter().take(MAX_CANDIDATES).map(|(buffer, _scale)| buffer.clone()).collect();
        let name = current.icon_name().map(str::to_owned);
        (name, buffers)
    });
    let edges: Vec<u32> = buffers.iter().map(buffer_edge).collect();
    let buffers = app_icons::client_buffers_to_read(&edges)
        .into_iter()
        .filter_map(|index| Some((edges[index], read_buffer(buffers.get(index)?)?)))
        .collect();
    ClientIcon { name, buffers }
}

impl ClientIconSource for Window {
    fn client_icon_key(&self) -> Option<ClientIconKey> {
        surface_icon_key(self.toplevel()?.wl_surface())
    }

    fn read_client_icon(&self) -> ClientIcon {
        self.toplevel().map(|toplevel| read_surface_icon(toplevel.wl_surface())).unwrap_or_default()
    }
}
