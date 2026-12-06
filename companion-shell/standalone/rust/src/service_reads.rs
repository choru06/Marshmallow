// SPDX-License-Identifier: MIT
//! Bounded, independently polled read-only device observations.
use super::SERVICES;
use std::{future::{poll_fn, Future}, pin::Pin, task::Poll};

struct Slot<F> {
    future: Option<Pin<Box<F>>>,
    dirty: bool,
}

pub(super) struct ServiceReads<F> {
    slots: [Slot<F>; SERVICES.len()],
    cursor: usize,
}

impl<F: Future> ServiceReads<F> {
    pub(super) fn new() -> Self {
        Self {
            slots: std::array::from_fn(|_| Slot { future: None, dirty: false }),
            cursor: 0,
        }
    }

    pub(super) fn pending(&self, service: &str) -> bool {
        SERVICES.iter().position(|s| *s == service)
            .is_some_and(|i| self.slots[i].future.is_some())
    }

    // A signal received while a snapshot is in flight may describe a newer
    // state. Keep one trailing read, not one future per signal.
    pub(super) fn request(&mut self, service: &str, read: impl FnOnce() -> F) {
        let Some(i) = SERVICES.iter().position(|s| *s == service) else { return; };
        let slot = &mut self.slots[i];
        if slot.future.is_some() {
            slot.dirty = true;
        } else {
            slot.future = Some(Box::pin(read()));
        }
    }

    // Owner changes and writes invalidate the preceding observation, including
    // its trailing signal. Dropping a read never cancels or retries a write.
    pub(super) fn cancel(&mut self, service: &str) {
        if let Some(i) = SERVICES.iter().position(|s| *s == service) {
            self.slots[i].future = None;
            self.slots[i].dirty = false;
        }
    }

    pub(super) async fn next(&mut self) -> (&'static str, F::Output, bool) {
        poll_fn(|cx| {
            for offset in 0..SERVICES.len() {
                let i = (self.cursor + offset) % SERVICES.len();
                let slot = &mut self.slots[i];
                let Some(future) = slot.future.as_mut() else { continue; };
                if let Poll::Ready(result) = future.as_mut().poll(cx) {
                    slot.future = None;
                    let dirty = std::mem::take(&mut slot.dirty);
                    self.cursor = (i + 1) % SERVICES.len();
                    return Poll::Ready((SERVICES[i], result, dirty));
                }
            }
            Poll::Pending
        }).await
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{future::ready, time::Duration};
    use tokio::sync::oneshot;

    async fn read(rx: oneshot::Receiver<u32>) -> u32 {
        rx.await.unwrap()
    }

    #[tokio::test(flavor = "current_thread")]
    async fn slow_service_does_not_delay_another_service() {
        let mut reads = ServiceReads::new();
        let (slow_tx, slow_rx) = oneshot::channel();
        let (fast_tx, fast_rx) = oneshot::channel();
        reads.request(SERVICES[0], || read(slow_rx));
        reads.request(SERVICES[1], || read(fast_rx));
        fast_tx.send(2).unwrap();
        let result = tokio::time::timeout(Duration::from_secs(1), reads.next()).await.unwrap();
        assert_eq!(result, (SERVICES[1], 2, false));
        assert!(reads.pending(SERVICES[0]));
        slow_tx.send(1).unwrap();
        assert_eq!(reads.next().await, (SERVICES[0], 1, false));
    }

    #[tokio::test(flavor = "current_thread")]
    async fn burst_requests_are_coalesced_into_one_trailing_read() {
        let mut reads = ServiceReads::new();
        let service = SERVICES[0];
        reads.request(service, || ready(1));
        for _ in 0..128 {
            reads.request(service, || panic!("duplicate read started during pending snapshot"));
        }
        assert_eq!(reads.next().await, (service, 1, true));
        assert!(!reads.pending(service));
        reads.request(service, || ready(2));
        assert_eq!(reads.next().await, (service, 2, false));
        assert!(!reads.pending(service));
    }

    #[tokio::test(flavor = "current_thread")]
    async fn cancellation_discards_old_owner_and_pending_signals() {
        let mut reads = ServiceReads::new();
        let service = SERVICES[0];
        let (old_tx, old_rx) = oneshot::channel();
        reads.request(service, || read(old_rx));
        reads.request(service, || panic!("duplicate read started"));
        reads.cancel(service);
        assert!(old_tx.send(1).is_err());
        assert!(!reads.pending(service));
        let (new_tx, new_rx) = oneshot::channel();
        reads.request(service, || read(new_rx));
        new_tx.send(2).unwrap();
        assert_eq!(reads.next().await, (service, 2, false));
    }

    #[tokio::test(flavor = "current_thread")]
    async fn dropping_wait_keeps_read_in_flight_and_ready_services_rotate() {
        let mut reads = ServiceReads::new();
        let (tx, rx) = oneshot::channel();
        reads.request(SERVICES[0], || read(rx));
        assert!(tokio::time::timeout(Duration::from_millis(10), reads.next()).await.is_err());
        tx.send(1).unwrap();
        assert_eq!(reads.next().await, (SERVICES[0], 1, false));
        let mut reads = ServiceReads::new();
        reads.request(SERVICES[0], || ready(1));
        reads.request(SERVICES[1], || ready(2));
        assert_eq!(reads.next().await, (SERVICES[0], 1, false));
        reads.request(SERVICES[0], || ready(3));
        assert_eq!(reads.next().await, (SERVICES[1], 2, false));
        assert_eq!(reads.next().await, (SERVICES[0], 3, false));
    }
}
