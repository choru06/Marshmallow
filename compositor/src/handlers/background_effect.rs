// SPDX-License-Identifier: GPL-3.0-or-later
//! Staging ext-background-effect-v1 with surface-commit synchronized regions.

use std::{sync::Mutex, time::Duration};

use smithay::{
    reexports::{
        calloop::timer::{TimeoutAction, Timer},
        wayland_server::{
            backend::{ClientId, ObjectId},
            protocol::wl_surface::WlSurface,
            Client, DataInit, Dispatch, DisplayHandle, GlobalDispatch, New, Resource, Weak,
        },
    },
    utils::{Logical, Rectangle},
    wayland::compositor::{
        get_region_attributes, with_states, Cacheable, RectangleKind, RegionAttributes,
    },
};

use crate::state::State;

// Smithay already enables the official staging server bindings. Reuse their
// scanner-generated code: generating it locally would require a new direct
// bitflags dependency. The vendored MIT XML is byte-identical to that source.
use smithay::reexports::wayland_protocols::ext::background_effect::v1::server as protocol;

pub use protocol::ext_background_effect_manager_v1::ExtBackgroundEffectManagerV1 as Manager;
use protocol::{
    ext_background_effect_manager_v1::{self as manager, Capability},
    ext_background_effect_surface_v1::{self as effect, ExtBackgroundEffectSurfaceV1 as Effect},
};

/// Committed `None` permits compositor policy; `Some([])` explicitly disables it.
#[derive(Clone, Debug, Default)]
struct BlurCachedState {
    region: Option<Vec<Rectangle<i32, Logical>>>,
}

impl Cacheable for BlurCachedState {
    fn commit(&mut self, _: &DisplayHandle) -> Self {
        self.clone()
    }

    fn merge_into(self, into: &mut Self, _: &DisplayHandle) {
        *into = self;
    }
}

/// Ownership changes immediately, independently of synchronized surface commits.
#[derive(Default)]
struct EffectOwner(Mutex<Option<ObjectId>>);

/// A weak reference avoids keeping a destroyed wl_surface and its cache alive.
pub struct EffectData(Weak<WlSurface>);

fn region_rects(region: &RegionAttributes) -> Vec<Rectangle<i32, Logical>> {
    // Effect algorithms are compositor policy. Refuse pathological regions
    // altogether instead of partially blurring an incorrect region or allowing
    // unbounded rectangle decomposition to stall the display thread.
    const MAX_RECTS: usize = 4096;
    if region.rects.len() > MAX_RECTS {
        return Vec::new();
    }
    let mut rects = Vec::new();
    for (kind, rect) in &region.rects {
        if rect.is_empty() {
            continue;
        }
        // Removing the new rectangle before adding it also eliminates overlaps
        // from unions. Apply each operation in wl_region request order.
        rects = Rectangle::subtract_rects_many_in_place(rects, [*rect]);
        if matches!(kind, RectangleKind::Add) {
            rects.push(*rect);
        }
        if rects.len() > MAX_RECTS {
            return Vec::new();
        }
    }
    rects
}

/// Surface-local committed rectangles; the renderer must clip to surface size.
pub fn surface_blur_rects(surface: &WlSurface) -> Option<Vec<Rectangle<i32, Logical>>> {
    if !surface.is_alive() {
        return None;
    }
    with_states(surface, |states| {
        states
            .cached_state
            .get::<BlurCachedState>()
            .current()
            .region
            .clone()
    })
}

/// The marker is inserted before any pending or committed region. It stays
/// after role destruction until the surface dies, so a delayed parent commit
/// can never be skipped by the renderer's negative check.
pub(crate) fn ever_had_effect(states: &smithay::wayland::compositor::SurfaceData) -> bool {
    states.data_map.get::<EffectOwner>().is_some()
}

/// Whether an effect object currently owns the surface, including pending state.
/// This changes immediately on get/destroy; use the committed override query for
/// automatic blur policy so effect removal waits for the next surface commit.
pub fn surface_has_background_effect(surface: &WlSurface) -> bool {
    if !surface.is_alive() {
        return false;
    }
    with_states(surface, |states| {
        states.data_map.get::<EffectOwner>().is_some_and(|owner| {
            owner
                .0
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner)
                .is_some()
        })
    })
}

/// Whether a committed client blur region is nonempty, irrespective of capability.
#[cfg(test)]
pub fn surface_has_blur(surface: &WlSurface) -> bool {
    if !surface.is_alive() {
        return false;
    }
    with_states(surface, |states| {
        states
            .cached_state
            .get::<BlurCachedState>()
            .current()
            .region
            .as_ref()
            .is_some_and(|region| !region.is_empty())
    })
}

/// Whether committed protocol state overrides automatic compositor blur policy.
/// Both explicit NULL and empty regions override policy until effect destruction
/// is committed. Pending requests never affect this answer.
#[cfg(test)]
pub fn surface_has_blur_override(surface: &WlSurface) -> bool {
    if !surface.is_alive() {
        return false;
    }
    with_states(surface, |states| {
        states
            .cached_state
            .get::<BlurCachedState>()
            .current()
            .region
            .is_some()
    })
}

fn release_effect(effect: &Effect, data: &EffectData) {
    let Ok(surface) = data.0.upgrade() else {
        return;
    };
    with_states(&surface, |states| {
        let Some(owner) = states.data_map.get::<EffectOwner>() else {
            return;
        };
        let mut owner = owner
            .0
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        // Destroy request and resource cleanup can both run, including after
        // the client has already created a replacement effect in the same batch.
        if owner.as_ref() == Some(&effect.id()) {
            *owner = None;
            states
                .cached_state
                .get::<BlurCachedState>()
                .pending()
                .region = None;
        }
    });
}

impl State {
    /// Reconcile advertisement and capabilities after assigning the new config.
    /// Call once at initialization, and after each successful configuration reload.
    pub fn sync_background_effects(&mut self) {
        self.background_effect_managers.retain(Resource::is_alive);
        let enabled = self.config.appearance.blur_enabled;
        if enabled == self.background_effect_global.is_some() {
            return;
        }
        if enabled {
            self.background_effect_global =
                Some(self.display_handle.create_global::<Self, Manager, _>(1, ()));
        } else if let Some(global) = self.background_effect_global.take() {
            self.display_handle.disable_global::<Self>(global.clone());
            // Let clients process global_remove before freeing the global, so
            // an already queued bind receives empty capabilities instead of dying.
            if let Err(error) = self.loop_handle.insert_source(
                Timer::from_duration(Duration::from_secs(5)),
                move |_, _, state| {
                    state.display_handle.remove_global::<Self>(global.clone());
                    TimeoutAction::Drop
                },
            ) {
                tracing::warn!(%error, "cannot schedule background-effect global cleanup");
            }
        }
        let flags = if enabled {
            Capability::Blur
        } else {
            Capability::empty()
        };
        for manager in &self.background_effect_managers {
            manager.capabilities(flags);
        }
        self.needs_redraw = true;
    }
}

impl GlobalDispatch<Manager, ()> for State {
    fn bind(
        state: &mut Self,
        _: &DisplayHandle,
        _: &Client,
        resource: New<Manager>,
        _: &(),
        init: &mut DataInit<'_, Self>,
    ) {
        let manager = init.init(resource, ());
        manager.capabilities(if state.config.appearance.blur_enabled {
            Capability::Blur
        } else {
            Capability::empty()
        });
        state.background_effect_managers.retain(Resource::is_alive);
        state.background_effect_managers.push(manager);
    }
}

impl Dispatch<Manager, ()> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        resource: &Manager,
        request: manager::Request,
        _: &(),
        _: &DisplayHandle,
        init: &mut DataInit<'_, Self>,
    ) {
        match request {
            manager::Request::Destroy => state
                .background_effect_managers
                .retain(|manager| manager != resource),
            manager::Request::GetBackgroundEffect { id, surface } => {
                let effect = init.init(id, EffectData(surface.downgrade()));
                if surface_has_background_effect(&surface) {
                    resource.post_error(
                        manager::Error::BackgroundEffectExists,
                        "wl_surface already has a background effect object",
                    );
                    return;
                }
                let duplicate = with_states(&surface, |states| {
                    states
                        .data_map
                        .insert_if_missing_threadsafe(EffectOwner::default);
                    let Some(owner) = states.data_map.get::<EffectOwner>() else {
                        return true;
                    };
                    let mut owner = owner
                        .0
                        .lock()
                        .unwrap_or_else(std::sync::PoisonError::into_inner);
                    if owner.is_some() {
                        return true;
                    }
                    *owner = Some(effect.id());
                    // The protocol's initial empty region takes effect on commit.
                    states
                        .cached_state
                        .get::<BlurCachedState>()
                        .pending()
                        .region = Some(Vec::new());
                    false
                });
                if duplicate {
                    resource.post_error(
                        manager::Error::BackgroundEffectExists,
                        "wl_surface already has a background effect object",
                    );
                }
            }
            _ => {}
        }
    }

    fn destroyed(state: &mut Self, _: ClientId, resource: &Manager, _: &()) {
        state
            .background_effect_managers
            .retain(|manager| manager != resource && manager.is_alive());
    }
}

impl Dispatch<Effect, EffectData> for State {
    fn request(
        _: &mut Self,
        _: &Client,
        resource: &Effect,
        request: effect::Request,
        data: &EffectData,
        _: &DisplayHandle,
        _: &mut DataInit<'_, Self>,
    ) {
        match request {
            effect::Request::Destroy => release_effect(resource, data),
            effect::Request::SetBlurRegion { region } => {
                let Ok(surface) = data.0.upgrade() else {
                    resource.post_error(
                        effect::Error::SurfaceDestroyed,
                        "associated wl_surface was destroyed",
                    );
                    return;
                };
                // Snapshot wl_region now: later edits and destruction must not
                // change the pending state, including across cached child commits.
                let rects = region
                    .as_ref()
                    .map(get_region_attributes)
                    .as_ref()
                    .map(region_rects)
                    .unwrap_or_default();
                with_states(&surface, |states| {
                    states
                        .cached_state
                        .get::<BlurCachedState>()
                        .pending()
                        .region = Some(rects);
                });
            }
            _ => {}
        }
    }

    fn destroyed(_: &mut Self, _: ClientId, resource: &Effect, data: &EffectData) {
        release_effect(resource, data);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_support::{TestClient, TestServer};
    use std::{io, time::Instant};
    use wayland_client::{
        protocol::{
            wl_registry::{self, WlRegistry},
            wl_surface::WlSurface as ClientSurface,
        },
        Connection, Dispatch as ClientDispatch, EventQueue, Proxy, QueueHandle, WEnum,
    };
    // Use the published protocol's client bindings, independently of the local
    // scanner input, so these roundtrips also verify request opcodes and events.
    use wayland_protocols::ext::background_effect::v1::client::{
        ext_background_effect_manager_v1::{
            self as client_manager, ExtBackgroundEffectManagerV1 as ClientManager,
        },
        ext_background_effect_surface_v1::ExtBackgroundEffectSurfaceV1 as ClientEffect,
    };

    #[derive(Default)]
    struct Observer {
        globals: Vec<(WlRegistry, u32)>,
        removed: Vec<u32>,
        capabilities: Vec<u32>,
        syncs: usize,
    }

    impl ClientDispatch<WlRegistry, ()> for Observer {
        fn event(
            state: &mut Self,
            registry: &WlRegistry,
            event: wl_registry::Event,
            _: &(),
            _: &Connection,
            _: &QueueHandle<Self>,
        ) {
            match event {
                wl_registry::Event::Global {
                    name, interface, ..
                } if interface == ClientManager::interface().name => {
                    state.globals.push((registry.clone(), name));
                }
                wl_registry::Event::GlobalRemove { name } => state.removed.push(name),
                _ => {}
            }
        }
    }

    impl ClientDispatch<ClientManager, ()> for Observer {
        fn event(
            state: &mut Self,
            _: &ClientManager,
            event: client_manager::Event,
            _: &(),
            _: &Connection,
            _: &QueueHandle<Self>,
        ) {
            if let client_manager::Event::Capabilities { flags } = event {
                state.capabilities.push(match flags {
                    WEnum::Value(flags) => flags.bits(),
                    WEnum::Unknown(flags) => flags,
                });
            }
        }
    }

    impl ClientDispatch<wayland_client::protocol::wl_callback::WlCallback, ()> for Observer {
        fn event(
            state: &mut Self,
            _: &wayland_client::protocol::wl_callback::WlCallback,
            _: wayland_client::protocol::wl_callback::Event,
            _: &(),
            _: &Connection,
            _: &QueueHandle<Self>,
        ) {
            state.syncs += 1;
        }
    }

    wayland_client::delegate_noop!(Observer: ignore ClientEffect);

    struct Effects {
        queue: EventQueue<Observer>,
        observer: Observer,
    }

    impl Effects {
        fn new(server: &mut TestServer, client: &mut TestClient) -> Self {
            let queue = client.connection.new_event_queue();
            client
                .connection
                .display()
                .get_registry(&queue.handle(), ());
            let mut effects = Self {
                queue,
                observer: Observer::default(),
            };
            effects.roundtrip(server, client);
            effects
        }

        fn roundtrip(&mut self, server: &mut TestServer, client: &TestClient) {
            let target = self.observer.syncs + 1;
            client.connection.display().sync(&self.queue.handle(), ());
            let deadline = Instant::now() + Duration::from_secs(5);
            while self.observer.syncs < target {
                client.connection.flush().unwrap();
                server.pump();
                if let Some(read) = client.connection.prepare_read() {
                    match read.read() {
                        Ok(_) => {}
                        Err(wayland_client::backend::WaylandError::Io(error))
                            if error.kind() == io::ErrorKind::WouldBlock => {}
                        Err(error) => panic!("background-effect read: {error}"),
                    }
                }
                self.queue.dispatch_pending(&mut self.observer).unwrap();
                assert!(
                    Instant::now() < deadline,
                    "background-effect roundtrip timed out"
                );
            }
        }

        fn bind(&self) -> ClientManager {
            let (registry, name) = self.observer.globals.last().unwrap();
            registry.bind(*name, 1, &self.queue.handle(), ())
        }
    }

    fn setup() -> (
        TestServer,
        TestClient,
        Effects,
        ClientManager,
        ClientSurface,
        WlSurface,
    ) {
        let mut server = TestServer::new();
        server.state.config.appearance.blur_enabled = true;
        server.state.sync_background_effects();
        let mut client = server.connect();
        let mut effects = Effects::new(&mut server, &mut client);
        let manager = effects.bind();
        let surface = client
            .data
            .compositor
            .as_ref()
            .unwrap()
            .create_surface(&client.queue.handle(), ());
        effects.roundtrip(&mut server, &client);
        let server_surface = server.surface(&client, &surface);
        (server, client, effects, manager, surface, server_surface)
    }

    fn expect_error(server: &mut TestServer, client: &TestClient, interface: &str, object: u32) {
        let deadline = Instant::now() + Duration::from_secs(5);
        loop {
            let _ = client.connection.flush();
            server.pump();
            if let Some(read) = client.connection.prepare_read() {
                let _ = read.read();
            }
            if let Some(error) = client.connection.protocol_error() {
                assert_eq!(error.object_interface, interface);
                assert_eq!(error.object_id, object);
                assert_eq!(error.code, 0);
                break;
            }
            assert!(Instant::now() < deadline, "expected protocol error");
        }
    }

    #[test]
    fn blur_region_is_copied_and_only_applied_on_commit() {
        let (mut server, client, mut effects, manager, surface, server_surface) = setup();
        assert_eq!(effects.observer.capabilities, vec![1]);
        assert!(!surface_has_background_effect(&server_surface));
        let effect = manager.get_background_effect(&surface, &effects.queue.handle(), ());
        let region = client
            .data
            .compositor
            .as_ref()
            .unwrap()
            .create_region(&client.queue.handle(), ());
        region.add(2, 3, 10, 20);
        effect.set_blur_region(Some(&region));
        region.subtract(2, 3, 10, 20);
        region.destroy();
        effects.roundtrip(&mut server, &client);
        assert!(surface_has_background_effect(&server_surface));
        assert!(!surface_has_blur_override(&server_surface));
        assert_eq!(surface_blur_rects(&server_surface), None);
        surface.commit();
        effects.roundtrip(&mut server, &client);
        assert!(surface_has_blur(&server_surface));
        assert_eq!(
            surface_blur_rects(&server_surface),
            Some(vec![Rectangle::new((2, 3).into(), (10, 20).into())])
        );
        surface.commit();
        effects.roundtrip(&mut server, &client);
        assert!(
            surface_has_blur(&server_surface),
            "unrelated commits retain blur"
        );
    }

    #[test]
    fn null_empty_and_destroy_have_distinct_committed_policy_from_absence() {
        let (mut server, client, mut effects, manager, surface, server_surface) = setup();
        let effect = manager.get_background_effect(&surface, &effects.queue.handle(), ());
        surface.commit();
        effects.roundtrip(&mut server, &client);
        assert!(
            surface_has_blur_override(&server_surface),
            "initial empty region overrides automatic blur"
        );
        assert_eq!(surface_blur_rects(&server_surface), Some(Vec::new()));
        let region = client
            .data
            .compositor
            .as_ref()
            .unwrap()
            .create_region(&client.queue.handle(), ());
        region.add(0, 0, 10, 10);
        effect.set_blur_region(Some(&region));
        surface.commit();
        effects.roundtrip(&mut server, &client);
        assert!(surface_has_blur(&server_surface));
        effect.set_blur_region(None);
        effects.roundtrip(&mut server, &client);
        assert!(surface_has_blur(&server_surface), "NULL is double buffered");
        surface.commit();
        effects.roundtrip(&mut server, &client);
        assert!(surface_has_blur_override(&server_surface));
        assert!(!surface_has_blur(&server_surface));
        assert_eq!(surface_blur_rects(&server_surface), Some(Vec::new()));
        effect.destroy();
        effects.roundtrip(&mut server, &client);
        assert!(!surface_has_background_effect(&server_surface));
        assert!(
            surface_has_blur_override(&server_surface),
            "removal waits for commit"
        );
        surface.commit();
        effects.roundtrip(&mut server, &client);
        assert!(!surface_has_blur_override(&server_surface));
        assert_eq!(surface_blur_rects(&server_surface), None);
    }

    #[test]
    fn destroy_releases_ownership_immediately_and_manager_destroy_preserves_effect() {
        let (mut server, client, mut effects, manager, surface, server_surface) = setup();
        let first = manager.get_background_effect(&surface, &effects.queue.handle(), ());
        let region = client
            .data
            .compositor
            .as_ref()
            .unwrap()
            .create_region(&client.queue.handle(), ());
        region.add(0, 0, 10, 10);
        first.set_blur_region(Some(&region));
        surface.commit();
        effects.roundtrip(&mut server, &client);
        first.destroy();
        effects.roundtrip(&mut server, &client);
        assert!(
            surface_has_blur(&server_surface),
            "destroy must not remove current blur immediately"
        );
        let second = manager.get_background_effect(&surface, &effects.queue.handle(), ());
        manager.destroy();
        second.set_blur_region(Some(&region));
        surface.commit();
        effects.roundtrip(&mut server, &client);
        assert!(surface_has_blur(&server_surface));
        assert!(server.state.background_effect_managers.is_empty());
        second.destroy();
        let next_manager = effects.bind();
        let third = next_manager.get_background_effect(&surface, &effects.queue.handle(), ());
        third.set_blur_region(Some(&region));
        surface.commit();
        effects.roundtrip(&mut server, &client);
        assert!(surface_has_background_effect(&server_surface));
        assert!(surface_has_blur(&server_surface));
    }

    #[test]
    fn duplicate_effect_is_an_error_on_the_manager_even_across_manager_instances() {
        let (mut server, client, mut effects, manager, surface, _) = setup();
        let _first = manager.get_background_effect(&surface, &effects.queue.handle(), ());
        let second_manager = effects.bind();
        effects.roundtrip(&mut server, &client);
        let _duplicate =
            second_manager.get_background_effect(&surface, &effects.queue.handle(), ());
        expect_error(
            &mut server,
            &client,
            ClientManager::interface().name,
            second_manager.id().protocol_id(),
        );
    }

    #[test]
    fn setting_blur_after_surface_destroy_raises_surface_destroyed() {
        let (mut server, client, mut effects, manager, surface, server_surface) = setup();
        let effect = manager.get_background_effect(&surface, &effects.queue.handle(), ());
        surface.destroy();
        effects.roundtrip(&mut server, &client);
        assert_eq!(surface_blur_rects(&server_surface), None);
        effect.set_blur_region(None);
        expect_error(
            &mut server,
            &client,
            ClientEffect::interface().name,
            effect.id().protocol_id(),
        );
    }

    #[test]
    fn destroying_inert_effect_after_surface_destroy_is_allowed() {
        let (mut server, client, mut effects, manager, surface, _) = setup();
        let effect = manager.get_background_effect(&surface, &effects.queue.handle(), ());
        surface.destroy();
        effect.destroy();
        effects.roundtrip(&mut server, &client);
    }

    #[test]
    fn synchronized_subsurface_state_waits_for_parent_commit_including_removal() {
        let (mut server, client, mut effects, manager, parent, _) = setup();
        let qh = client.queue.handle();
        let surface = client
            .data
            .compositor
            .as_ref()
            .unwrap()
            .create_surface(&qh, ());
        let _subsurface =
            client
                .data
                .subcompositor
                .as_ref()
                .unwrap()
                .get_subsurface(&surface, &parent, &qh, ());
        let effect = manager.get_background_effect(&surface, &effects.queue.handle(), ());
        let region = client
            .data
            .compositor
            .as_ref()
            .unwrap()
            .create_region(&qh, ());
        region.add(0, 0, 10, 10);
        effect.set_blur_region(Some(&region));
        surface.commit();
        effects.roundtrip(&mut server, &client);
        let server_surface = server.surface(&client, &surface);
        assert!(!surface_has_blur_override(&server_surface));
        parent.commit();
        effects.roundtrip(&mut server, &client);
        assert!(surface_has_blur(&server_surface));
        effect.destroy();
        surface.commit();
        effects.roundtrip(&mut server, &client);
        assert!(!surface_has_background_effect(&server_surface));
        assert!(surface_has_blur(&server_surface));
        parent.commit();
        effects.roundtrip(&mut server, &client);
        assert!(!surface_has_blur_override(&server_surface));
    }

    #[test]
    fn reload_updates_existing_capabilities_retracts_global_and_allows_late_bind() {
        let (mut server, client, mut effects, _manager, _, _) = setup();
        let old_global = effects.observer.globals[0].1;
        server.state.config.appearance.blur_enabled = false;
        server.state.sync_background_effects();
        let late_manager = effects.bind();
        effects.roundtrip(&mut server, &client);
        assert_eq!(effects.observer.capabilities, vec![1, 0, 0]);
        assert!(effects.observer.removed.contains(&old_global));
        assert!(server.state.background_effect_global.is_none());
        server.state.config.appearance.blur_enabled = true;
        server.state.sync_background_effects();
        effects.roundtrip(&mut server, &client);
        assert_eq!(effects.observer.capabilities, vec![1, 0, 0, 1, 1]);
        assert_eq!(effects.observer.globals.len(), 2);
        assert_ne!(effects.observer.globals[1].1, old_global);
        late_manager.destroy();
        effects.roundtrip(&mut server, &client);
        assert_eq!(server.state.background_effect_managers.len(), 1);
    }

    #[test]
    fn region_operations_preserve_holes_readds_and_union_without_overlap() {
        let rect = |x, y, w, h| Rectangle::new((x, y).into(), (w, h).into());
        let region = RegionAttributes {
            rects: vec![
                (RectangleKind::Add, rect(-2, -2, 12, 12)),
                (RectangleKind::Add, rect(4, 4, 10, 10)),
                (RectangleKind::Subtract, rect(2, 2, 6, 6)),
                (RectangleKind::Add, rect(4, 4, 2, 2)),
                (RectangleKind::Add, rect(0, 0, 0, 5)),
            ],
        };
        let rects = region_rects(&region);
        for y in -4..17 {
            for x in -4..17 {
                let count = rects.iter().filter(|rect| rect.contains((x, y))).count();
                assert_eq!(count, usize::from(region.contains((x, y))), "at {x},{y}");
            }
        }
    }

    #[test]
    fn subtracting_the_entire_region_leaves_no_blur_rectangles() {
        let rect = Rectangle::new((0, 0).into(), (10, 10).into());
        let region = RegionAttributes {
            rects: vec![(RectangleKind::Add, rect), (RectangleKind::Subtract, rect)],
        };
        assert!(region_rects(&region).is_empty());
    }

    #[test]
    fn excessive_region_complexity_disables_blur_without_truncating_the_shape() {
        let region = RegionAttributes {
            rects: (0..4097)
                .map(|x| {
                    (
                        RectangleKind::Add,
                        Rectangle::new((x * 2, 0).into(), (1, 1).into()),
                    )
                })
                .collect(),
        };
        assert!(region_rects(&region).is_empty());
    }
}
