// SPDX-License-Identifier: GPL-3.0-or-later
//! Experimental native session. Device access is mediated by libseat, not
//! direct opens of privileged primary DRM or input nodes.
use std::{cell::RefCell, rc::Rc, collections::{BTreeSet, HashMap, HashSet}, hash::Hash, fs::File, os::fd::{AsFd, OwnedFd}, path::{Path, PathBuf}};

use smithay::{
    backend::{
        drm::{DrmNode, NodeType},
        input::{ButtonState, Device, Event as InputEventTrait, InputEvent, KeyState, KeyboardKeyEvent, PointerButtonEvent},
        udev::{self, UdevBackend, UdevEvent},
        libinput::{LibinputInputBackend, LibinputSessionInterface},
        session::{libseat::{LibSeatSession, LibSeatSessionNotifier}, Event, Session},
    },
    input::keyboard::Keycode,
    reexports::{calloop::{LoopHandle, RegistrationToken}, input::Libinput, rustix::fs::OFlags},
    utils::SERIAL_COUNTER,
};

use crate::{backend::Backend, state::State};

mod gpu;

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

/// Only choose GPUs assigned to the active seat. The render node is a
/// sibling of the selected primary node when auto selection is requested.
/// Multi-output requests and VT revalidation pass no single connector.
pub fn discover(session: &LibSeatSession, path: &Path, render: &Path, single_connector: Option<&str>)
    -> Result<(PathBuf, PathBuf, UdevBackend, u64), String> {
    let seat = session.seat();
    let monitor = UdevBackend::new(&seat).map_err(|err| err.to_string())?;
    let default = if path == Path::new("auto") {
        udev::primary_gpu(&seat).map_err(|err| err.to_string())?
    } else {
        Some(path.to_path_buf())
    };
    let primary = if gpu::automatic(path, render, single_connector) {
        gpu::preferred(&monitor, default.as_deref())
    } else {
        default.as_deref()
    }.ok_or("no DRM primary GPU assigned to this seat")?
        .canonicalize().map_err(|err| err.to_string())?;
    let node = DrmNode::from_path(&primary).map_err(|err| err.to_string())?;
    if node.ty() != NodeType::Primary || !monitor.device_list().any(|(id, _)| id == node.dev_id()) {
        return Err("DRM primary device is not assigned to the active seat".into());
    }
    let render = if render == Path::new("auto") {
        node.dev_path_with_type(NodeType::Render).ok_or("selected GPU has no render node")?
    } else {
        render.to_path_buf()
    }.canonicalize().map_err(|err| err.to_string())?;
    if DrmNode::from_path(&render).map_err(|err| err.to_string())?.ty() != NodeType::Render {
        return Err("render device is not a DRM render node".into());
    }
    tracing::info!(%seat, primary = %primary.display(), render = %render.display(), "native DRM devices selected");
    Ok((primary, render, monitor, node.dev_id() as u64))
}

/// Libinput opens each device through the same libseat session. Udev mode
/// lets libinput discover and monitor devices on this seat automatically.
pub fn input(session: &LibSeatSession, paths: &[PathBuf], automatic: bool) -> Result<Option<LibinputInputBackend>, String> {
    if automatic {
        let mut context = Libinput::new_with_udev::<LibinputSessionInterface<LibSeatSession>>(session.clone().into());
        context.udev_assign_seat(&session.seat()).map_err(|_| "libinput could not assign the active seat")?;
        return Ok(Some(LibinputInputBackend::new(context)));
    }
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

pub struct ResumeConfig {
    pub primary: PathBuf,
    pub render: PathBuf,
    pub connector: String,
    pub gbm: bool,
    pub input_paths: Vec<PathBuf>,
    pub input_auto: bool,
}

use smithay::reexports::calloop::{self, EventIterator, EventSource, Poll, PostAction, Readiness, Token, TokenFactory};

/// Takes out the events libinput queued while its context was set up. Both
/// `udev_assign_seat` and `path_add_device` queue a device-added event per
/// device, but the libinput fd only turns readable with the next real input
/// or udev event, so calloop would not call the source until then and the
/// `[input]` settings would wait for that first input. No dispatch has run
/// yet, so only what libinput posts while adding a device can be queued: the
/// device, the initial switch state and a tablet tool already in proximity.
/// They are forwarded unchanged, as Smithay's own backend forwards them.
fn queued_input_events(context: &mut Libinput) -> std::collections::VecDeque<InputEvent<LibinputInputBackend>> {
    use smithay::reexports::input::event::{DeviceEvent, Event as LibinputEvent, EventTrait, SwitchEvent, TabletToolEvent};
    let mut queued = std::collections::VecDeque::new();
    for event in context {
        queued.push_back(match event {
            LibinputEvent::Device(DeviceEvent::Added(event)) => InputEvent::DeviceAdded { device: EventTrait::device(&event) },
            LibinputEvent::Device(DeviceEvent::Removed(event)) => InputEvent::DeviceRemoved { device: EventTrait::device(&event) },
            LibinputEvent::Switch(SwitchEvent::Toggle(event)) => InputEvent::SwitchToggle { event },
            LibinputEvent::Tablet(TabletToolEvent::Axis(event)) => InputEvent::TabletToolAxis { event },
            LibinputEvent::Tablet(TabletToolEvent::Proximity(event)) => InputEvent::TabletToolProximity { event },
            LibinputEvent::Tablet(TabletToolEvent::Tip(event)) => InputEvent::TabletToolTip { event },
            LibinputEvent::Tablet(TabletToolEvent::Button(event)) => InputEvent::TabletToolButton { event },
            other => {
                tracing::debug!(event = ?other, "libinput event queued before the first dispatch is not forwarded");
                continue;
            }
        });
    }
    queued
}

/// An event source that first hands out events taken before it was
/// inserted, then behaves exactly like `inner`. Calloop calls a source only
/// when its fd turns readable, so while anything is still queued
/// `before_sleep` reports a synthetic event under this wrapper's own token.
/// That also makes the loop poll without waiting. Once the queue is empty
/// it reports nothing, so the loop sleeps as before.
struct Primed<S: EventSource> {
    inner: S,
    queued: std::collections::VecDeque<S::Event>,
    token: Option<Token>,
}

impl<S: EventSource> Primed<S> {
    fn new(inner: S, queued: impl IntoIterator<Item = S::Event>) -> Self {
        Self { inner, queued: queued.into_iter().collect(), token: None }
    }
}

impl<S: EventSource<Metadata = (), Ret = ()>> EventSource for Primed<S> {
    type Event = S::Event;
    type Metadata = ();
    type Ret = ();
    type Error = S::Error;

    const NEEDS_EXTRA_LIFECYCLE_EVENTS: bool = true;

    fn process_events<F>(&mut self, readiness: Readiness, token: Token, mut callback: F) -> Result<PostAction, Self::Error>
    where
        F: FnMut(Self::Event, &mut Self::Metadata) -> Self::Ret,
    {
        if Some(token) == self.token {
            while let Some(event) = self.queued.pop_front() {
                callback(event, &mut ());
            }
            return Ok(PostAction::Continue);
        }
        self.inner.process_events(readiness, token, callback)
    }

    fn register(&mut self, poll: &mut Poll, token_factory: &mut TokenFactory) -> calloop::Result<()> {
        self.token = Some(token_factory.token());
        self.inner.register(poll, token_factory)
    }

    fn reregister(&mut self, poll: &mut Poll, token_factory: &mut TokenFactory) -> calloop::Result<()> {
        self.token = Some(token_factory.token());
        self.inner.reregister(poll, token_factory)
    }

    fn unregister(&mut self, poll: &mut Poll) -> calloop::Result<()> {
        self.token = None;
        self.inner.unregister(poll)
    }

    fn before_sleep(&mut self) -> calloop::Result<Option<(Readiness, Token)>> {
        match self.token {
            Some(token) if !self.queued.is_empty() => Ok(Some((Readiness::EMPTY, token))),
            _ => self.inner.before_sleep(),
        }
    }

    fn before_handle_events(&mut self, events: EventIterator<'_>) {
        self.inner.before_handle_events(events);
    }
}

fn install_input(handle: &LoopHandle<'static, State>, session: LibSeatSession,
    source: Option<LibinputInputBackend>, tracker: Rc<RefCell<InputTracker>>) -> Result<Option<RegistrationToken>, String> {
    let Some(source) = source else { return Ok(None); };
    let generation = tracker.borrow().generation;
    // The context is shared, so draining a clone empties the backend's queue.
    let queued = queued_input_events(&mut source.context().clone());
    handle.insert_source(Primed::new(source, queued), move |event, _, state| {
        if session.is_active() && matches!(&state.backend, Backend::Headless(backend) if !backend.failed() && !backend.is_suspended()) {
            let mut tracker = tracker.borrow_mut();
            if tracker.generation == generation { tracker.route(event, state); }
        }
    }).map(Some).map_err(|err| err.to_string())
}

pub fn vt_switcher(session: &LibSeatSession) -> Box<dyn FnMut(i32) -> Result<(), String>> {
    let mut session = session.clone();
    Box::new(move |vt| session.change_vt(vt).map_err(|err| err.to_string()))
}

pub fn register(
    handle: &LoopHandle<'static, State>,
    session: LibSeatSession,
    notifier: LibSeatSessionNotifier,
    input: Option<LibinputInputBackend>,
    monitor: UdevBackend,
    device_id: u64,
    resume: Option<ResumeConfig>,
    controller: Option<crate::controller_device::Config>,
    hotplug: Rc<RefCell<Hotplug>>,
) -> Result<Box<dyn FnMut(&crate::input_config::InputDeviceConfig)>, String> {
    let resume_hotplug = hotplug.clone();
    let tracker = Rc::new(RefCell::new(InputTracker::default()));
    let reload_tracker = tracker.clone();
    let sleep_tracker = tracker.clone();
    let mut input_token = install_input(handle, session.clone(), input, tracker.clone())?;
    let mut controller_token = crate::controller_device::install(handle, session.clone(), controller.as_ref());
    // Smithay acknowledges PauseSession before notifying us. Never issue KMS
    // ioctls after pause. Resume is explicitly opt-in while device support
    // is being validated; do not retain an old scanout fd across the boundary.
    handle.insert_source(notifier, move |event, _, state| {
        if matches!(&state.backend, Backend::Headless(backend) if backend.failed()) { return; }
        let handle = state.loop_handle.clone();
        match event {
            Event::PauseSession => {
                if let Some(token) = input_token.take() { handle.remove(token); }
                if let Some(token) = controller_token.take() { handle.remove(token); }
                tracker.borrow_mut().reset(state);
                if resume.is_none() {
                    if let Backend::Headless(backend) = &mut state.backend { backend.pause_native(); }
                    for extra in &mut state.extra_outputs { extra.backend.pause_native(); }
                    state.fail_kms("libseat session paused; native session must be restarted");
                    return;
                }
                let result = match &mut state.backend {
                    Backend::Headless(backend) => backend.suspend_native(&handle),
                    _ => return,
                };
                match result {
                    Ok(()) => {
                        state.suspend_native_extras();
                        tracing::info!("native session suspended");
                    }
                    Err(err) => state.fail_kms(&err),
                }
            }
            Event::ActivateSession => {
                let Some(config) = &resume else { return; };
                if !matches!(&state.backend, Backend::Headless(backend) if backend.is_suspended()) { return; }
                let result: Result<(), String> = (|| {
                    // Revalidate the same seat, primary node and render node.
                    // Do not fall back to a different GPU or change wl_output.
                    let (primary, render, _, id) = discover(&session, &config.primary, &config.render, None)?;
                    if id != device_id || primary != config.primary || render != config.render {
                        return Err("native device identity changed during suspend".into());
                    }
                    let source = crate::native_session::input(&session, &config.input_paths, config.input_auto)?;
                    let Backend::Headless(backend) = &mut state.backend else { return Err("missing native backend".into()); };
                    backend.resume_native(&session, &primary, &config.connector, config.gbm, &state.output, &handle)?;
                    // Secondary outputs share the primary's new DRM file.
                    state.resume_native_extras();
                    input_token = install_input(&handle, session.clone(), source, tracker.clone())?;
                    controller_token = crate::controller_device::install(&handle, session.clone(), controller.as_ref());
                    // Force a new keyboard focus calculation after clearing grabs.
                    state.focus = None;
                    state.update_focus();
                    state.refresh_workspace_pointer();
                    state.reapply_gamma_after_resume();
                    state.needs_redraw = true;
                    Ok(())
                })();
                match result {
                    Ok(()) => {
                        tracing::info!("native session resumed with fresh KMS buffers");
                        // Displays may have been plugged in or out meanwhile.
                        state.reconcile_primary_connector();
                        if !matches!(&state.backend, Backend::Headless(backend) if backend.failed()) {
                            reconcile_hotplug(state, &mut resume_hotplug.borrow_mut());
                        }
                    }
                    Err(err) => state.fail_kms(&err),
                }
            }
        }
    }).map_err(|err| err.to_string())?;
    install_sleep_watch(handle, sleep_tracker, hotplug.clone());
    handle.insert_source(monitor, move |event, _, state| {
        if !matches!(&state.backend, Backend::Headless(backend) if !backend.failed()) {
            return;
        }
        match event {
            UdevEvent::Removed { device_id: id } if id as u64 == device_id => {
                if let Backend::Headless(backend) = &mut state.backend {
                    backend.pause_native();
                }
                for extra in &mut state.extra_outputs { extra.backend.pause_native(); }
                state.fail_kms("native DRM device removed");
            }
            UdevEvent::Changed { device_id: id } if id as u64 == device_id => {
                // Revalidate on activation instead of querying a paused device.
                if matches!(&state.backend, Backend::Headless(backend) if backend.is_suspended()) { return; }
                // The primary output owns the seat's event queue and has no
                // promotion path. Losing its display turns it off but keeps
                // the session; the same display coming back turns it on.
                state.reconcile_primary_connector();
                if matches!(&state.backend, Backend::Headless(backend) if backend.failed()) { return; }
                reconcile_hotplug(state, &mut hotplug.borrow_mut());
            }
            _ => {}
        }
    }).map_err(|err| err.to_string())?;
    let reloader: Box<dyn FnMut(&crate::input_config::InputDeviceConfig)> = Box::new(move |cfg| {
        let mut tracker = reload_tracker.borrow_mut();
        for device in &mut tracker.devices {
            crate::input_config::apply_libinput_device(device, cfg);
        }
    });
    Ok(reloader)
}

/// Follows system sleep (see [`crate::sleep_watch`]). Before the system
/// sleeps, every held key and button is released, so nothing stays pressed
/// for the clients until the machine wakes. When it wakes, every lit output
/// gets a full modeset and a fresh frame, and the connectors are probed
/// again, because displays may have been plugged in or out meanwhile.
fn install_sleep_watch(handle: &LoopHandle<'static, State>, tracker: Rc<RefCell<InputTracker>>, hotplug: Rc<RefCell<Hotplug>>) {
    use crate::sleep_watch::{self, SleepEvent};
    use smithay::reexports::calloop::channel::Event as ChannelEvent;
    let address = std::env::var(sleep_watch::BUS_ADDRESS_ENV).ok().filter(|address| !address.is_empty());
    let source = match sleep_watch::start(address) {
        Ok(source) => source,
        Err(err) => {
            tracing::warn!(%err, "cannot follow system sleep; outputs are not refreshed after resume");
            return;
        }
    };
    let inserted = handle.insert_source(source, move |event, _, state| {
        let ChannelEvent::Msg(event) = event else { return };
        if !matches!(&state.backend, Backend::Headless(backend) if !backend.failed() && !backend.is_suspended()) {
            return;
        }
        match event {
            SleepEvent::Entering => {
                tracing::info!("system is going to sleep");
                tracker.borrow_mut().release_all(state);
            }
            SleepEvent::Woke => {
                let refreshed = state.refresh_after_sleep();
                tracing::info!(outputs = refreshed, "outputs refreshed after system sleep");
                state.reconcile_primary_connector();
                if !matches!(&state.backend, Backend::Headless(backend) if backend.failed()) {
                    reconcile_hotplug(state, &mut hotplug.borrow_mut());
                }
            }
        }
    });
    if let Err(err) = inserted {
        tracing::warn!(%err, "cannot follow system sleep; outputs are not refreshed after resume");
    }
}

/// Which displays this session lights up beyond the primary one.
pub struct Hotplug {
    /// Adopt every connected display, at startup and whenever one is
    /// plugged in. Off when a single connector was named explicitly.
    adopt_new: bool,
    /// Displays that failed to come up. They are not tried again until they
    /// are unplugged, so a GPU without a free CRTC is not asked for a full
    /// modeset on every udev event.
    rejected: BTreeSet<String>,
}

impl Hotplug {
    pub fn shared(adopt_new: bool) -> Rc<RefCell<Self>> {
        Rc::new(RefCell::new(Self { adopt_new, rejected: BTreeSet::new() }))
    }
}

/// Light up the displays that are already connected when the session
/// starts, next to the one the primary output took.
pub fn adopt_connected_displays(state: &mut State, hotplug: &RefCell<Hotplug>) {
    reconcile_hotplug(state, &mut hotplug.borrow_mut());
}

/// Re-probe after a connector change: retire disconnected secondary outputs
/// (rescuing their windows and dropping gamma, power, VRR and cursor state),
/// then light up newly connected displays when the session adopts them.
/// Nothing here may panic or fail the whole session: a display that cannot
/// be driven is skipped and reported.
fn reconcile_hotplug(state: &mut State, hotplug: &mut Hotplug) {
    use crate::backend::KmsTarget;
    use crate::drm_probe::plan::{forget_unplugged, plan_hotplug, unowned_connected, ConnectorStatus, OwnedConnector};
    if !matches!(&state.backend, Backend::Headless(primary) if !primary.failed() && !primary.is_suspended()) { return; }
    // A secondary display that came back with other timings keeps its
    // wl_output, position and windows: light it with the closest mode it
    // offers now. Only when that fails is it retired and adopted again below.
    let mut ready = std::collections::BTreeMap::new();
    let mut refit = Vec::new();
    for extra in &mut state.extra_outputs {
        if extra.backend.is_suspended() { continue; }
        // A probe error does not prove the monitor was unplugged. Fall back
        // to the device-wide scan for both lit and parked outputs.
        let Ok(status) = extra.backend.reprobe_native_connector() else { continue };
        if status == ConnectorStatus::ModeMissing {
            refit.push(extra.output.name());
        }
        ready.insert(extra.output.name(), status == ConnectorStatus::Ready);
    }
    for name in refit {
        let keep = state.refit_output_mode(&KmsTarget::Extra(name.clone()));
        ready.insert(name, keep);
        if matches!(&state.backend, Backend::Headless(backend) if backend.failed()) { return; }
    }
    let Backend::Headless(primary) = &state.backend else { return };
    let inventory = match primary.connector_inventory() {
        Ok(inventory) => Some(inventory),
        Err(err) => {
            tracing::warn!(%err, "cannot enumerate connectors after hotplug");
            None
        }
    };
    let mut owned = Vec::new();
    if let Some(name) = primary.connector_name() {
        owned.push(OwnedConnector { name: name.to_owned(), primary: true, ready: true, crtc: primary.crtc_id() });
    }
    for extra in &state.extra_outputs {
        let name = extra.backend.connector_name().map_or_else(|| extra.output.name(), str::to_owned);
        let ready = extra.backend.is_suspended() || ready.get(&extra.output.name()).copied()
            .unwrap_or_else(|| !inventory.as_ref().is_some_and(|scan| scan.disconnected(&name)));
        owned.push(OwnedConnector {
            name,
            primary: false,
            ready,
            crtc: extra.backend.crtc_id(),
        });
    }
    if let Some(inventory) = &inventory {
        forget_unplugged(&mut hotplug.rejected, |name| inventory.disconnected(name));
    }
    let connected = inventory.as_ref().map(|scan| scan.connected_names());
    let plan = plan_hotplug(&owned, connected.as_deref(), hotplug.adopt_new, &hotplug.rejected);
    for name in &plan.retire {
        let Some(index) = state.extra_outputs.iter().position(|extra| {
            extra.backend.connector_name().map_or_else(|| extra.output.name() == *name, |connector| connector == name.as_str())
        }) else { continue };
        tracing::info!(output = %name, crtcs = ?plan.reclaimed_crtcs, "connector disconnected; removing output");
        state.retire_extra_output(index);
    }
    if !hotplug.adopt_new {
        if let Some(connected) = &connected {
            for name in unowned_connected(&owned, connected) {
                tracing::info!(connector = %name, "display connected; not adopted because a single connector was chosen");
            }
        }
    }
    for name in plan.adopt {
        if let Err(err) = state.adopt_native_output(&name) {
            tracing::warn!(connector = %name, %err, "cannot light up the connected display; it stays off until it is plugged in again");
            hotplug.rejected.insert(name);
        }
        if matches!(&state.backend, Backend::Headless(backend) if backend.failed()) { return; }
    }
    // The same outputs may now be usable after a resume or a fresh mode probe.
    // A panel restore that exhausted its retries gets a new opportunity here.
    state.apply_lid_policy();
}

// Track ownership per physical device, not merely by aggregate seat count.
// A duplicate press is ignored; only the last owner's release is forwarded.
struct Held<K> {
    devices: HashMap<String, HashSet<K>>,
    counts: HashMap<K, usize>,
}

impl<K> Default for Held<K> {
    fn default() -> Self {
        Self { devices: HashMap::new(), counts: HashMap::new() }
    }
}

impl<K: Copy + Eq + Hash> Held<K> {
    fn update(&mut self, device: String, key: K, pressed: bool) -> bool {
        if pressed {
            if !self.devices.entry(device).or_default().insert(key) { return false; }
            let count = self.counts.entry(key).or_default();
            *count += 1;
            *count == 1
        } else {
            let Some(keys) = self.devices.get_mut(&device) else { return false };
            if !keys.remove(&key) { return false; }
            if keys.is_empty() { self.devices.remove(&device); }
            self.release(key)
        }
    }

    fn release(&mut self, key: K) -> bool {
        let Some(count) = self.counts.get_mut(&key) else { return false };
        *count -= 1;
        if *count == 0 {
            self.counts.remove(&key);
            true
        } else { false }
    }

    fn clear(&mut self) -> Vec<K> {
        self.devices.clear();
        std::mem::take(&mut self.counts).into_keys().collect()
    }

    fn remove(&mut self, device: &str) -> Vec<K> {
        self.devices.remove(device).into_iter().flatten().filter(|key| self.release(*key)).collect()
    }
}

#[derive(Default)]
struct InputTracker {
    generation: u64,
    keys: Held<Keycode>,
    buttons: Held<u32>,
    devices: Vec<smithay::reexports::input::Device>,
}

impl InputTracker {
    fn reset(&mut self, state: &mut State) {
        self.generation = self.generation.wrapping_add(1);
        self.devices.clear();
        self.release_all(state);
    }

    /// Release every held key and button and end every grab, keeping the
    /// devices. A release that arrives later for one of them is dropped.
    fn release_all(&mut self, state: &mut State) {
        let time = std::time::Duration::from(state.clock.now()).as_millis() as u32;
        let mut keys = self.keys.clear();
        let buttons = self.buttons.clear();
        // The seat can also contain virtual-keyboard presses that are not
        // owned by libinput. Release the union once so no depressed modifier
        // survives the session boundary, even if device tracking fell behind.
        if let Some(keyboard) = state.seat.get_keyboard() {
            for key in keyboard.pressed_keys() {
                if !keys.contains(&key) { keys.push(key); }
            }
        }
        // A reorder grab commits on its final button release. Retire the
        // preview first, before common recovery synthesizes that release.
        state.cancel_strip_reorder();
        // Common recovery disarms Super taps, snap/Overview selections and
        // touch/tablet contacts before balancing ordinary client presses.
        state.recover_host_input(&keys, &buttons, time);
        // Unsetting the seat grabs alone leaves the popup manager's tree
        // alive. Dismiss it after balancing presses through its original grab.
        state.dismiss_popup_grab();
        let serial = SERIAL_COUNTER.next_serial();
        if let Some(pointer) = state.seat.get_pointer() {
            if pointer.is_grabbed() { pointer.unset_grab(state, serial, time); }
        }
        if let Some(keyboard) = state.seat.get_keyboard() {
            if keyboard.is_grabbed() { keyboard.unset_grab(state); }
        }
        state.dnd_icon = None;
    }

    // The seat sees one press per keycode, but a Super tap requires a
    // single physical press. Retire authorization even for filtered presses.
    fn accept_key(&mut self, state: &mut State, device: String, key: Keycode, edge: KeyState) -> bool {
        let forward = self.keys.update(device, key, edge == KeyState::Pressed);
        if !forward && edge == KeyState::Pressed { state.super_tap_armed = None; }
        forward
    }

    fn retire_key_device(&mut self, state: &mut State, id: &str, keyboard: bool) -> Vec<Keycode> {
        // DeviceRemoved reaches the common dispatcher only AFTER synthetic
        // releases. Disarm here, before an unplug can launch the tap command.
        if keyboard || self.keys.devices.contains_key(id) { state.super_tap_armed = None; }
        self.keys.remove(id)
    }

    fn route(&mut self, event: InputEvent<LibinputInputBackend>, state: &mut State) {
        match &event {
            InputEvent::Keyboard { event } => {
                if !self.accept_key(state, event.device().id(), event.key_code(), event.state()) {
                    return;
                }
            }
            InputEvent::PointerButton { event } => {
                if !self.buttons.update(event.device().id(), event.button_code(), event.state() == ButtonState::Pressed) {
                    return;
                }
            }
            InputEvent::DeviceRemoved { device } => {
                let id = device.id();
                self.devices.retain(|existing| existing.id() != id);
                let time = std::time::Duration::from(state.clock.now()).as_millis() as u32;
                for key in self.retire_key_device(state, &id, Device::has_capability(device, smithay::backend::input::DeviceCapability::Keyboard)) {
                    state.on_key(key, KeyState::Released, time);
                }
                state.release_removed_buttons(&self.buttons.remove(&id), time);
                // Fall through to the common dispatcher: it owns touch
                // lifetime and device-specific viewport swipe cancellation.
            }
            InputEvent::DeviceAdded { device } => {
                tracing::info!(device = %device.id(), "native input device connected");
                let mut dev = device.clone();
                crate::input_config::apply_libinput_device(&mut dev, &state.config.input);
                self.devices.retain(|existing| existing.id() != dev.id());
                self.devices.push(dev);
                // Forward topology so tablet-v2 clients see the actual device.
            }
            _ => {}
        }
        state.process_input_event(event);
    }
}

#[cfg(test)]
mod tests {
    use super::{Held, InputTracker};
    use smithay::{backend::input::{ButtonState, KeyState}, input::keyboard::Keycode};
    use wayland_client::{protocol::{wl_keyboard, wl_pointer}, WEnum};
    use crate::test_support::TestServer;

    #[test]
    fn lit_extra_keeps_its_windows_and_global_after_an_inconclusive_probe() {
        let mut server = TestServer::new();
        let extra = crate::backend::headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)]).unwrap();
        server.state.add_extra_outputs(extra);
        let output = server.state.extra_outputs[0].output.clone();
        let area = server.state.space.output_geometry(&output).unwrap();
        let mut app = server.connect();
        let window = server.window(&mut app, 200, 150);
        let location = area.loc + smithay::utils::Point::from((50, 70));
        server.state.space.map_element(window.window.clone(), location, false);

        super::reconcile_hotplug(&mut server.state, &mut super::Hotplug::shared(true).borrow_mut());
        server.roundtrip(&mut app);
        assert_eq!(server.state.space.output_geometry(&output), Some(area));
        assert!(server.state.output_globals.contains_key(&output.name()));
        assert_eq!(server.state.space.element_location(&window.window), Some(location));
    }

    #[test]
    fn disabled_extra_survives_an_inconclusive_hotplug_probe() {
        let mut server = TestServer::new();
        let state = &mut server.state;
        let extra = crate::backend::headless::virtual_outputs(&state.output, &[((640, 480), 60_000)]).unwrap();
        state.add_extra_outputs(extra);
        let output = state.extra_outputs[0].output.clone();
        state.take_output_out_of_layout(&output);

        // Neither the per-output probe nor device enumeration has DRM in this fixture.
        super::reconcile_hotplug(state, &mut super::Hotplug::shared(true).borrow_mut());
        assert!(state.extra_outputs.iter().any(|extra| extra.output == output));
        assert!(state.space.output_geometry(&output).is_none());
    }

    #[test]
    fn unplug_retires_tap_before_balancing_client_key_release() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let _window = server.window(&mut client, 300, 200);
        let mut tracker = InputTracker::default();
        let super_key = 133u32.into();
        server.state.config.super_tap_command = Some(vec!["true".into()]);
        assert!(tracker.accept_key(&mut server.state, "a".into(), super_key, KeyState::Pressed));
        server.state.on_key(super_key, KeyState::Pressed, 1);
        assert_eq!(server.state.super_tap_armed, Some(super_key));
        // An unrelated pointer unplug must not retire a lone keyboard tap.
        assert!(tracker.retire_key_device(&mut server.state, "mouse", false).is_empty());
        assert_eq!(server.state.super_tap_armed, Some(super_key));
        let released = tracker.retire_key_device(&mut server.state, "a", true);
        assert_eq!(released, vec![super_key]);
        assert!(server.state.super_tap_armed.is_none(), "must cancel before synthetic release");
        for key in released { server.state.on_key(key, KeyState::Released, 2); }
        assert!(server.state.seat.get_keyboard().unwrap().pressed_keys().is_empty());
        server.roundtrip(&mut client);
        assert_eq!(client.data.keyboard_keys.len(), 2);
        assert!(tracker.accept_key(&mut server.state, "a".into(), super_key, KeyState::Pressed));
        server.state.on_key(super_key, KeyState::Pressed, 3);
        assert_eq!(server.state.super_tap_armed, Some(super_key));
        server.state.super_tap_armed = None;
        assert!(tracker.accept_key(&mut server.state, "a".into(), super_key, KeyState::Released));
        server.state.on_key(super_key, KeyState::Released, 4);
    }

    #[test]
    fn duplicate_physical_press_cannot_turn_two_owners_into_a_lone_tap() {
        let mut server = TestServer::new();
        let mut tracker = InputTracker::default();
        let super_key = 133u32.into();
        server.state.config.super_tap_command = Some(vec!["true".into()]);
        for second in ["a", "b"] {
            assert!(tracker.accept_key(&mut server.state, "a".into(), super_key, KeyState::Pressed));
            server.state.on_key(super_key, KeyState::Pressed, 1);
            assert_eq!(server.state.super_tap_armed, Some(super_key));
            assert!(!tracker.accept_key(&mut server.state, second.into(), super_key, KeyState::Pressed));
            assert!(server.state.super_tap_armed.is_none());
            if second == "b" {
                assert!(!tracker.accept_key(&mut server.state, "b".into(), super_key, KeyState::Released));
                assert_eq!(server.state.seat.get_keyboard().unwrap().pressed_keys().len(), 1);
            }
            assert!(tracker.accept_key(&mut server.state, "a".into(), super_key, KeyState::Released));
            server.state.on_key(super_key, KeyState::Released, 2);
            assert!(server.state.seat.get_keyboard().unwrap().pressed_keys().is_empty());
        }
    }

    #[test]
    fn sleep_releases_held_keys_but_keeps_listening_to_the_same_devices() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let _window = server.window(&mut client, 240, 160);
        let mut tracker = InputTracker::default();
        let shift = Keycode::new(50);
        assert!(tracker.accept_key(&mut server.state, "keyboard".into(), shift, KeyState::Pressed));
        server.state.on_key(shift, KeyState::Pressed, 1);
        server.roundtrip(&mut client);
        client.data.keyboard_keys.clear();

        tracker.release_all(&mut server.state);
        server.roundtrip(&mut client);

        assert!(server.state.seat.get_keyboard().unwrap().pressed_keys().is_empty());
        assert_eq!(client.data.keyboard_keys.iter().map(|(_, key, _)| *key).collect::<Vec<_>>(), [42]);
        // The libinput source stays installed: its generation did not change,
        // and the key's late physical release is dropped, not forwarded.
        assert_eq!(tracker.generation, 0);
        assert!(!tracker.accept_key(&mut server.state, "keyboard".into(), shift, KeyState::Released));
        // A fresh press after the wake is forwarded again.
        assert!(tracker.accept_key(&mut server.state, "keyboard".into(), shift, KeyState::Pressed));
    }

    #[test]
    fn pause_releases_seat_keys_missing_from_the_physical_tracker() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let _window = server.window(&mut client, 240, 160);
        let mut tracker = InputTracker::default();
        // A seat can also hold keys injected through a virtual keyboard.
        for code in [37, 64, 133] {
            server.state.on_key(Keycode::new(code), KeyState::Pressed, 1);
        }
        tracker.keys.update("keyboard".into(), Keycode::new(37), true);
        server.roundtrip(&mut client);
        client.data.keyboard_keys.clear();

        tracker.reset(&mut server.state);
        server.roundtrip(&mut client);

        let keyboard = server.state.seat.get_keyboard().unwrap();
        assert!(keyboard.pressed_keys().is_empty());
        let modifiers = keyboard.modifier_state();
        assert!(!modifiers.ctrl && !modifiers.alt && !modifiers.logo);
        let mut released: Vec<_> = client.data.keyboard_keys.iter().map(|(_, key, state)| {
            assert_eq!(*state, WEnum::Value(wl_keyboard::KeyState::Released));
            *key
        }).collect();
        released.sort_unstable();
        assert_eq!(released, [29, 56, 125]);
        assert!(tracker.keys.clear().is_empty());
        assert_eq!(tracker.generation, 1);
    }

    #[test]
    fn pause_balances_shared_client_buttons_once_and_allows_fresh_presses() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 240, 160);
        let mut tracker = InputTracker::default();
        let left = 0x110;
        tracker.buttons.update("mouse-a".into(), left, true);
        tracker.buttons.update("mouse-b".into(), left, true);
        server.pointer_press(&window.server_surface, left);

        tracker.reset(&mut server.state);
        tracker.reset(&mut server.state);
        server.roundtrip(&mut client);

        let states: Vec<_> = client.data.pointer_buttons.iter().map(|(_, _, state)| *state).collect();
        assert_eq!(states, [WEnum::Value(wl_pointer::ButtonState::Pressed), WEnum::Value(wl_pointer::ButtonState::Released)]);
        assert!(!server.state.seat.get_pointer().unwrap().is_grabbed());
        assert!(!tracker.buttons.update("mouse-a".into(), left, false));
        assert!(tracker.buttons.update("mouse-a".into(), left, true));
    }

    #[test]
    fn pause_cancels_strip_reorder_before_releasing_its_button() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let first = server.window(&mut client, 240, 160);
        let second = server.window(&mut client, 240, 160);
        server.state.config.strip_pointer_reorder = true;
        server.state.config.viewport_animation_ms = 0;
        server.state.toggle_strip();
        server.state.refresh_auto_layout();
        server.roundtrip(&mut client);
        let before = server.state.stack.layout_candidates().unwrap();
        let point = server.state.space.element_geometry(&second.window).unwrap().loc.to_f64()
            + smithay::utils::Point::from((50.0, 50.0));
        server.pointer_motion(point);
        server.state.on_key(Keycode::new(133), KeyState::Pressed, 2);
        server.state.on_key(Keycode::new(50), KeyState::Pressed, 3);
        server.state.on_pointer_button(0x110, ButtonState::Pressed, 4);
        assert!(server.state.strip_reorder_drag.is_some());
        let target = server.state.space.element_geometry(&first.window).unwrap().loc.to_f64()
            + smithay::utils::Point::from((25.0, 50.0));
        server.pointer_motion(target);
        assert!(server.state.strip_reorder_preview().unwrap().geometry.marker.is_some(),
            "the preview must propose a different slot before pausing");
        let mut tracker = InputTracker::default();
        tracker.keys.update("keyboard".into(), Keycode::new(133), true);
        tracker.keys.update("keyboard".into(), Keycode::new(50), true);
        tracker.buttons.update("mouse".into(), 0x110, true);

        tracker.reset(&mut server.state);

        assert!(server.state.strip_reorder_drag.is_none());
        assert_eq!(server.state.stack.layout_candidates().unwrap(), before,
            "VT pause must cancel the preview instead of committing the drop");
        assert!(!server.state.seat.get_pointer().unwrap().is_grabbed());
    }

    #[test]
    fn pause_dismisses_the_popup_tree_and_clears_both_seat_grabs() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let parent = server.window(&mut client, 240, 160);
        let serial = server.pointer_press(&parent.server_surface, 0x110);
        let qh = client.queue.handle();
        let wm = client.data.wm_base.as_ref().unwrap();
        let positioner = wm.create_positioner(&qh, ());
        positioner.set_size(80, 60);
        positioner.set_anchor_rect(10, 10, 10, 10);
        let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
        let xdg = wm.get_xdg_surface(&surface, &qh, ());
        let popup = xdg.get_popup(Some(&parent.xdg), &positioner, &qh, ());
        popup.grab(client.data.seat.as_ref().unwrap(), serial.into());
        positioner.destroy();
        surface.commit();
        server.roundtrip(&mut client);
        xdg.ack_configure(client.latest_configure(&xdg));
        let buffer = server.buffer(&client, 80, 60);
        surface.attach(Some(&buffer), 0, 0);
        surface.commit();
        server.roundtrip(&mut client);
        assert!(server.state.seat.get_keyboard().unwrap().is_grabbed());
        assert!(server.state.popup_grab.is_some());
        let mut tracker = InputTracker::default();
        tracker.buttons.update("mouse".into(), 0x110, true);

        tracker.reset(&mut server.state);
        server.roundtrip(&mut client);

        assert!(server.state.popup_grab.is_none());
        assert!(!server.state.seat.get_keyboard().unwrap().is_grabbed());
        assert!(!server.state.seat.get_pointer().unwrap().is_grabbed());
        assert!(client.data.dismissed_popups.contains(&popup));
    }

    #[test]
    fn shared_keys_release_only_after_last_owner() {
        let mut held = Held::default();
        assert!(held.update("a".into(), 42, true));
        assert!(!held.update("a".into(), 42, true));
        assert!(!held.update("b".into(), 42, true));
        assert!(held.remove("a").is_empty());
        assert!(held.update("b".into(), 42, false));
        assert!(!held.update("a".into(), 42, false));
        assert!(held.counts.is_empty());
    }

    #[test]
    fn pause_clears_all_owners_once_and_ignores_old_releases() {
        let mut held = Held::default();
        assert!(held.update("a".into(), 42, true));
        assert!(!held.update("b".into(), 42, true));
        assert!(held.update("b".into(), 10, true));
        let mut released = held.clear();
        released.sort_unstable();
        assert_eq!(released, vec![10, 42]);
        assert!(held.clear().is_empty());
        assert!(!held.update("a".into(), 42, false));
        assert!(held.update("a".into(), 42, true));
    }

    #[test]
    fn removal_releases_only_unshared_controls_and_allows_reused_id() {
        let mut held = Held::default();
        assert!(held.update("a".into(), 1, true));
        assert!(held.update("a".into(), 2, true));
        assert!(!held.update("b".into(), 2, true));
        assert_eq!(held.remove("a"), vec![1]);
        assert!(held.update("a".into(), 1, true));
        assert_eq!(held.remove("b"), vec![2]);
        assert_eq!(held.remove("a"), vec![1]);
    }

    #[test]
    fn primed_source_hands_out_its_queue_once_without_fd_activity() {
        use smithay::reexports::calloop::{ping::make_ping, EventLoop};
        use std::time::{Duration, Instant};
        let mut event_loop = EventLoop::<usize>::try_new().unwrap();
        let (ping, source) = make_ping().unwrap();
        event_loop.handle().insert_source(super::Primed::new(source, [(), ()]), |(), _, seen: &mut usize| *seen += 1).unwrap();
        let mut seen = 0;
        // Nothing made the ping readable: the queue alone must wake the loop.
        let started = Instant::now();
        event_loop.dispatch(Duration::from_secs(5), &mut seen).unwrap();
        assert_eq!(seen, 2);
        assert!(started.elapsed() < Duration::from_secs(4), "queued events must not wait for the timeout");
        // An empty queue lets the loop sleep again instead of spinning.
        let started = Instant::now();
        event_loop.dispatch(Duration::from_millis(50), &mut seen).unwrap();
        assert_eq!(seen, 2);
        assert!(started.elapsed() >= Duration::from_millis(40));
        // Real readiness still reaches the wrapped source.
        ping.ping();
        event_loop.dispatch(Duration::from_millis(500), &mut seen).unwrap();
        assert_eq!(seen, 3);
    }
}
