// SPDX-License-Identifier: MIT
//! Bounded mutation lanes. Never drop a started operation: secure Wi-Fi
//! activation may still need to remove a profile on failure.
use super::ACTION_SERVICES;
#[cfg(test)]
use super::{NM, BLUEZ, PPD, BACKLIGHT};
use futures_util::{stream::FuturesUnordered, StreamExt};
use std::{cell::Cell, collections::BTreeMap, future::Future, rc::Rc};

struct Lane<R> {
    queued: Option<R>,
    invalidated: Rc<Cell<bool>>,
    dirty: bool,
}

pub(super) struct Completed<R> {
    pub(super) queued: Option<R>,
    pub(super) invalidated: bool,
    pub(super) dirty: bool,
}

pub(super) struct ServiceActions<R, F> {
    lanes: BTreeMap<&'static str, Lane<R>>,
    running: FuturesUnordered<F>,
}

impl<R, F: Future> ServiceActions<R, F> {
    pub(super) fn new() -> Self {
        Self { lanes: BTreeMap::new(), running: FuturesUnordered::new() }
    }

    pub(super) fn active(&self, service: &str) -> bool {
        self.lanes.contains_key(service)
    }

    pub(super) fn is_empty(&self) -> bool {
        self.running.is_empty()
    }

    pub(super) fn submit(&mut self, service: &'static str, request: R,
                         execute: impl FnOnce(R, Rc<Cell<bool>>) -> F) -> Result<(), R> {
        if !ACTION_SERVICES.contains(&service) { return Err(request); }
        if let Some(lane) = self.lanes.get_mut(service) {
            if lane.invalidated.get() || lane.queued.is_some() { return Err(request); }
            lane.queued = Some(request);
        } else {
            let invalidated = Rc::new(Cell::new(false));
            self.lanes.insert(service, Lane { queued: None, invalidated: invalidated.clone(), dirty: false });
            self.running.push(execute(request, invalidated));
        }
        Ok(())
    }

    pub(super) fn mark_dirty(&mut self, service: &str) -> bool {
        if let Some(lane) = self.lanes.get_mut(service) {
            lane.dirty = true;
            true
        } else { false }
    }

    // Reject queued writes on owner replacement. The running future can
    // check invalidation before it starts, but is not cancelled mid-write.
    pub(super) fn invalidate(&mut self, service: &str) -> Option<R> {
        let lane = self.lanes.get_mut(service)?;
        lane.invalidated.set(true);
        lane.dirty = true;
        lane.queued.take()
    }

    pub(super) fn complete(&mut self, service: &str) -> Option<Completed<R>> {
        let lane = self.lanes.remove(service)?;
        Some(Completed { queued: lane.queued, invalidated: lane.invalidated.get(), dirty: lane.dirty })
    }

    pub(super) async fn next(&mut self) -> Option<F::Output> {
        self.running.next().await
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Duration;
    use tokio::sync::oneshot;

    async fn execute(rx: oneshot::Receiver<u32>, _: Rc<Cell<bool>>) -> u32 { rx.await.unwrap() }

    #[tokio::test(flavor = "current_thread")]
    async fn separate_service_completes_during_pending_wifi_and_fifo_is_bounded() {
        let mut actions = ServiceActions::new();
        let (slow, wifi) = oneshot::channel();
        let (fast, bluetooth) = oneshot::channel();
        let (queued, next_wifi) = oneshot::channel();
        let (_overflow, extra_wifi) = oneshot::channel();
        assert!(actions.submit(NM, wifi, execute).is_ok());
        assert!(actions.submit(NM, next_wifi, |_,_| panic!("queued command started early")).is_ok());
        assert!(actions.submit(NM, extra_wifi, |_,_| panic!("overflow started")).is_err());
        assert!(actions.submit(BLUEZ, bluetooth, execute).is_ok());
        fast.send(2).unwrap();
        assert_eq!(tokio::time::timeout(Duration::from_secs(1), actions.next()).await.unwrap(), Some(2));
        assert!(actions.complete(BLUEZ).unwrap().queued.is_none());
        assert!(actions.active(NM));
        slow.send(1).unwrap();
        assert_eq!(actions.next().await, Some(1));
        let next = actions.complete(NM).unwrap().queued.unwrap();
        assert!(actions.submit(NM, next, execute).is_ok());
        queued.send(3).unwrap();
        assert_eq!(actions.next().await, Some(3));
        assert!(actions.complete(NM).unwrap().queued.is_none());
        assert!(actions.is_empty());
    }

    #[tokio::test(flavor = "current_thread")]
    async fn owner_replacement_rejects_queue_but_preserves_running_future() {
        let mut actions = ServiceActions::new();
        let (active, rx) = oneshot::channel();
        let (_queued, queued_rx) = oneshot::channel();
        let (_new, new_rx) = oneshot::channel();
        assert!(actions.submit(NM, rx, execute).is_ok());
        assert!(actions.submit(NM, queued_rx, |_,_| panic!("queued command started")).is_ok());
        assert!(tokio::time::timeout(Duration::from_millis(10), actions.next()).await.is_err());
        assert!(actions.invalidate(NM).is_some());
        assert!(actions.submit(NM, new_rx, |_,_| panic!("invalidated lane reused")).is_err());
        active.send(7).unwrap();
        assert_eq!(actions.next().await, Some(7));
        let completed = actions.complete(NM).unwrap();
        assert!(completed.invalidated && completed.dirty);
        assert!(completed.queued.is_none());
    }

    #[tokio::test(flavor = "current_thread")]
    async fn invalidation_before_first_poll_is_visible_to_operation() {
        let mut actions = ServiceActions::new();
        assert!(actions.submit(PPD, (), |_,invalidated| async move { invalidated.get() }).is_ok());
        assert!(actions.invalidate(PPD).is_none());
        assert_eq!(actions.next().await, Some(true));
        assert!(actions.complete(PPD).unwrap().invalidated);
    }

    #[tokio::test(flavor = "current_thread")]
    async fn dropped_select_wait_preserves_mutation_and_dirty_signal() {
        let mut actions = ServiceActions::new();
        let (tx, rx) = oneshot::channel();
        assert!(actions.submit(BACKLIGHT, rx, execute).is_ok());
        assert!(tokio::time::timeout(Duration::from_millis(10), actions.next()).await.is_err());
        for _ in 0..128 { assert!(actions.mark_dirty(BACKLIGHT)); }
        tx.send(1).unwrap();
        assert_eq!(actions.next().await, Some(1));
        let completed = actions.complete(BACKLIGHT).unwrap();
        assert!(completed.dirty && !completed.invalidated);
        assert!(!actions.active(BACKLIGHT));
        assert!(!actions.mark_dirty(BACKLIGHT));
    }
}
