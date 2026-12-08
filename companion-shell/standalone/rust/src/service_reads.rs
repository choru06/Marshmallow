// SPDX-License-Identifier: MIT
//! Bounded, independently polled read-only device observations.
use std::{future::{poll_fn, Future}, pin::Pin, task::Poll};

struct Slot<F> {
    future: Option<Pin<Box<F>>>,
    dirty: bool,
}

pub(super) struct ServiceReads<F, const N: usize> {
    names: [&'static str; N],
    slots: [Slot<F>; N],
    cursor: usize,
}

impl<F: Future, const N: usize> ServiceReads<F, N> {
    pub(super) fn new(names: [&'static str; N]) -> Self {
        Self {
            names,
            slots: std::array::from_fn(|_| Slot { future: None, dirty: false }),
            cursor: 0,
        }
    }

    pub(super) fn pending(&self, service: &str) -> bool {
        self.names.iter().position(|s| *s == service)
            .is_some_and(|i| self.slots[i].future.is_some())
    }

    // A signal received while a snapshot is in flight may describe a newer
    // state. Keep one trailing read, not one future per signal.
    pub(super) fn request(&mut self, service: &str, read: impl FnOnce() -> F) {
        let Some(i) = self.names.iter().position(|s| *s == service) else { return; };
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
        if let Some(i) = self.names.iter().position(|s| *s == service) {
            self.slots[i].future = None;
            self.slots[i].dirty = false;
        }
    }

    pub(super) async fn next(&mut self) -> (&'static str, F::Output, bool) {
        poll_fn(|cx| {
            for offset in 0..N {
                let i = (self.cursor + offset) % N;
                let slot = &mut self.slots[i];
                let Some(future) = slot.future.as_mut() else { continue; };
                if let Poll::Ready(result) = future.as_mut().poll(cx) {
                    slot.future = None;
                    let dirty = std::mem::take(&mut slot.dirty);
                    self.cursor = (i + 1) % N;
                    return Poll::Ready((self.names[i], result, dirty));
                }
            }
            Poll::Pending
        }).await
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use super::super::{SERVICES, DIAGNOSTIC_SERVICES};
    use std::{future::ready, time::Duration};
    use tokio::sync::oneshot;

    async fn read(rx: oneshot::Receiver<u32>) -> u32 {
        rx.await.unwrap()
    }

    #[tokio::test(flavor = "current_thread")]
    async fn slow_service_does_not_delay_another_service() {
        let mut reads = ServiceReads::new(SERVICES);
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
    async fn diagnostic_session_observation_survives_slow_and_replaced_logind() {
        let mut reads = ServiceReads::new(DIAGNOSTIC_SERVICES);
        let (power, session) = (DIAGNOSTIC_SERVICES[0], DIAGNOSTIC_SERVICES[1]);
        let (power_tx, power_rx) = oneshot::channel();
        let (session_tx, session_rx) = oneshot::channel();
        reads.request(power, || read(power_rx));
        reads.request(session, || read(session_rx));
        session_tx.send(1).unwrap();
        assert_eq!(tokio::time::timeout(Duration::from_secs(1), reads.next()).await.unwrap(),
                   (session, 1, false));
        assert!(reads.pending(power));

        let (next_session_tx, next_session_rx) = oneshot::channel();
        reads.request(session, || read(next_session_rx));
        reads.cancel(power);
        assert!(power_tx.send(2).is_err());
        let (new_power_tx, new_power_rx) = oneshot::channel();
        reads.request(power, || read(new_power_rx));
        next_session_tx.send(3).unwrap();
        assert_eq!(tokio::time::timeout(Duration::from_secs(1), reads.next()).await.unwrap(),
                   (session, 3, false));
        new_power_tx.send(4).unwrap();
        assert_eq!(reads.next().await, (power, 4, false));
    }

    #[tokio::test(flavor = "current_thread")]
    async fn burst_requests_are_coalesced_into_one_trailing_read() {
        let mut reads = ServiceReads::new(SERVICES);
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
        let mut reads = ServiceReads::new(SERVICES);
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
        let mut reads = ServiceReads::new(SERVICES);
        let (tx, rx) = oneshot::channel();
        reads.request(SERVICES[0], || read(rx));
        assert!(tokio::time::timeout(Duration::from_millis(10), reads.next()).await.is_err());
        tx.send(1).unwrap();
        assert_eq!(reads.next().await, (SERVICES[0], 1, false));
        let mut reads = ServiceReads::new(SERVICES);
        reads.request(SERVICES[0], || ready(1));
        reads.request(SERVICES[1], || ready(2));
        assert_eq!(reads.next().await, (SERVICES[0], 1, false));
        reads.request(SERVICES[0], || ready(3));
        assert_eq!(reads.next().await, (SERVICES[1], 2, false));
        assert_eq!(reads.next().await, (SERVICES[0], 3, false));
    }
}
