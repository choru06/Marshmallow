// SPDX-License-Identifier: GPL-3.0-or-later
//! Obtain an explicitly offered connector from a trusted host Wayland
//! compositor. No opening a primary DRM node or acquiring master ourselves.
use std::{fs::File, os::{fd::{AsFd, OwnedFd}, unix::net::UnixStream}, path::Path, time::{Duration, Instant}};

use smithay::reexports::rustix::event::{poll, PollFd, PollFlags, Timespec};
use wayland_client::{
    event_created_child,
    protocol::{wl_callback::{self, WlCallback}, wl_registry::{self, WlRegistry}},
    Connection, Dispatch, EventQueue, QueueHandle,
};
use wayland_protocols::wp::drm_lease::v1::client::{
    wp_drm_lease_device_v1::{self, WpDrmLeaseDeviceV1},
    wp_drm_lease_connector_v1::{self, WpDrmLeaseConnectorV1},
    wp_drm_lease_request_v1::WpDrmLeaseRequestV1,
    wp_drm_lease_v1::{self, WpDrmLeaseV1},
};

struct Device {
    global: u32,
    proxy: WpDrmLeaseDeviceV1,
    done: bool,
}

struct Offer {
    device: WpDrmLeaseDeviceV1,
    proxy: WpDrmLeaseConnectorV1,
    name: Option<String>,
    id: Option<u32>,
    done: bool,
}

#[derive(Default)]
struct Client {
    devices: Vec<Device>,
    offers: Vec<Offer>,
    registry_done: bool,
    selected_global: Option<u32>,
    fd: Option<OwnedFd>,
    finished: bool,
}

impl Dispatch<WlRegistry, ()> for Client {
    fn event(state: &mut Self, registry: &WlRegistry, event: wl_registry::Event, _: &(), _: &Connection, qh: &QueueHandle<Self>) {
        match event {
            wl_registry::Event::Global { name, interface, .. } if interface == "wp_drm_lease_device_v1" => {
                state.devices.push(Device { global: name, proxy: registry.bind(name, 1, qh, ()), done: false });
            }
            wl_registry::Event::GlobalRemove { name } => {
                if state.selected_global == Some(name) {
                    state.finished = true;
                }
                state.devices.retain(|device| {
                    if device.global == name {
                        device.proxy.release();
                        false
                    } else {
                        true
                    }
                });
                state.offers.retain(|offer| state.devices.iter().any(|device| device.proxy == offer.device));
            }
            _ => {}
        }
    }
}

impl Dispatch<WlCallback, ()> for Client {
    fn event(state: &mut Self, _: &WlCallback, event: wl_callback::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let wl_callback::Event::Done { .. } = event {
            state.registry_done = true;
        }
    }
}

impl Dispatch<WpDrmLeaseDeviceV1, ()> for Client {
    fn event(state: &mut Self, device: &WpDrmLeaseDeviceV1, event: wp_drm_lease_device_v1::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            // This is only an enumeration fd, not permission to modeset.
            wp_drm_lease_device_v1::Event::DrmFd { fd } => drop(fd),
            wp_drm_lease_device_v1::Event::Connector { id } => {
                if state.devices.iter().any(|entry| entry.proxy == *device) {
                    state.offers.push(Offer { device: device.clone(), proxy: id, name: None, id: None, done: false });
                } else {
                    id.destroy();
                }
            }
            wp_drm_lease_device_v1::Event::Done => {
                if let Some(entry) = state.devices.iter_mut().find(|entry| entry.proxy == *device) {
                    entry.done = true;
                }
            }
            _ => {}
        }
    }

    event_created_child!(Client, WpDrmLeaseDeviceV1, [
        wp_drm_lease_device_v1::EVT_CONNECTOR_OPCODE => (WpDrmLeaseConnectorV1, ())
    ]);
}

impl Dispatch<WpDrmLeaseConnectorV1, ()> for Client {
    fn event(state: &mut Self, connector: &WpDrmLeaseConnectorV1, event: wp_drm_lease_connector_v1::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if matches!(event, wp_drm_lease_connector_v1::Event::Withdrawn) {
            state.offers.retain(|offer| offer.proxy != *connector);
            connector.destroy();
            return;
        }
        let Some(offer) = state.offers.iter_mut().find(|offer| offer.proxy == *connector) else { return };
        match event {
            wp_drm_lease_connector_v1::Event::Name { name } => offer.name = Some(name),
            wp_drm_lease_connector_v1::Event::ConnectorId { connector_id } => offer.id = Some(connector_id),
            wp_drm_lease_connector_v1::Event::Done => offer.done = true,
            _ => {}
        }
    }
}

wayland_client::delegate_noop!(Client: ignore WpDrmLeaseRequestV1);

impl Dispatch<WpDrmLeaseV1, ()> for Client {
    fn event(state: &mut Self, _: &WpDrmLeaseV1, event: wp_drm_lease_v1::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            wp_drm_lease_v1::Event::LeaseFd { leased_fd } if !state.finished => state.fd = Some(leased_fd),
            wp_drm_lease_v1::Event::Finished => {
                state.finished = true;
                state.fd = None;
            }
            _ => {}
        }
    }
}

/// Retain the host connection for the entire KMS lifetime. The KMS output
/// must be dropped before this guard so the disable commit still has a lease.
pub struct LeaseSession {
    connection: Connection,
    queue: EventQueue<Client>,
    client: Client,
    lease: WpDrmLeaseV1,
}

fn poll_until(queue: &mut EventQueue<Client>, client: &mut Client, ready: impl Fn(&Client) -> bool) -> Result<(), String> {
    let deadline = Instant::now() + Duration::from_secs(5);
    loop {
        queue.dispatch_pending(client).map_err(|err| err.to_string())?;
        if client.finished {
            return Err("host denied or revoked DRM lease".into());
        }
        if ready(client) {
            return Ok(());
        }
        queue.flush().map_err(|err| err.to_string())?;
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return Err("host DRM lease request timed out".into());
        }
        let Some(guard) = queue.prepare_read() else { continue };
        let timeout = Timespec { tv_sec: remaining.as_secs() as _, tv_nsec: remaining.subsec_nanos() as _ };
        let mut fds = [PollFd::new(queue, PollFlags::IN)];
        match poll(&mut fds, Some(&timeout)) {
            Ok(0) => return Err("host DRM lease request timed out".into()),
            Ok(_) => {}
            Err(err) if err == smithay::reexports::rustix::io::Errno::INTR => continue,
            Err(err) => return Err(err.to_string()),
        }
        if fds[0].revents().intersects(PollFlags::ERR | PollFlags::HUP | PollFlags::NVAL) {
            return Err("host Wayland connection lost".into());
        }
        if fds[0].revents().contains(PollFlags::IN) {
            guard.read().map_err(|err| err.to_string())?;
        }
    }
}

impl LeaseSession {
    pub fn acquire(socket: &Path, name: &str) -> Result<(Self, File, u32), String> {
        if !socket.is_absolute() || name.is_empty() {
            return Err("lease requires an absolute trusted host socket and connector name".into());
        }
        let stream = UnixStream::connect(socket).map_err(|err| err.to_string())?;
        let connection = Connection::from_socket(stream).map_err(|err| err.to_string())?;
        let mut queue = connection.new_event_queue();
        let qh = queue.handle();
        let mut client = Client::default();
        let display = connection.display();
        let _registry = display.get_registry(&qh, ());
        let _sync = display.sync(&qh, ());
        poll_until(&mut queue, &mut client, |state| state.registry_done && state.devices.iter().all(|device| device.done))?;
        let mut matches = client.offers.iter().filter(|offer| offer.done && offer.name.as_deref() == Some(name));
        let offer = matches.next().ok_or_else(|| format!("host did not offer connector {name}"))?;
        if matches.next().is_some() {
            return Err(format!("ambiguous connector {name} across host DRM devices"));
        }
        let id = offer.id.ok_or("host connector has no DRM id")?;
        client.selected_global = client.devices.iter().find(|device| device.proxy == offer.device).map(|device| device.global);
        let request = offer.device.create_lease_request(&qh, ());
        request.request_connector(&offer.proxy);
        let lease = request.submit(&qh, ());
        poll_until(&mut queue, &mut client, |state| state.fd.is_some())?;
        let fd = client.fd.take().ok_or("host did not deliver lease fd")?;
        Ok((Self { connection, queue, client, lease }, File::from(fd), id))
    }

    pub fn event_fd(&self) -> Result<OwnedFd, String> {
        self.connection.as_fd().try_clone_to_owned().map_err(|err| err.to_string())
    }

    /// Called on host socket readiness. Lease revocation/disconnect is fatal,
    /// including when the nested Wayland compositor is otherwise idle.
    pub fn dispatch(&mut self) -> Result<(), String> {
        if let Some(guard) = self.queue.prepare_read() {
            guard.read().map_err(|err| err.to_string())?;
        }
        self.queue.dispatch_pending(&mut self.client).map_err(|err| err.to_string())?;
        if self.client.finished {
            return Err("host DRM lease revoked".into());
        }
        self.queue.flush().map_err(|err| err.to_string())
    }
}

impl Drop for LeaseSession {
    fn drop(&mut self) {
        self.lease.destroy();
        let _ = self.connection.flush();
    }
}
