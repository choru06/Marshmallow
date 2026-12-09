// SPDX-License-Identifier: MIT
//! Keep compositor mutations single-flight without blocking device ingress.
use marshmallow_daemon::{session_action_reply, WindowBackend};
use serde_json::{json, Value};
use std::{io, sync::{Arc, atomic::{AtomicBool, AtomicU32, Ordering}, mpsc}, thread};

// A permit covers both admission and execution. Dropping a queued request or
// unwinding the worker releases it too; there is no unbounded mutation queue.
struct Permit(Arc<AtomicBool>);
impl Drop for Permit {
    fn drop(&mut self) {
        self.0.store(false, Ordering::Release);
    }
}

struct Request {
    value: Value,
    permit: Permit,
}

pub(super) struct WindowActions {
    sender: mpsc::SyncSender<Request>,
    busy: Arc<AtomicBool>,
    backend: &'static str,
}

fn rejection(backend: &str, request: &Value, error: &str) -> Value {
    let valid_id = |key: &str| request[key].as_u64().filter(|n| (1..=2_147_483_647).contains(n));
    json!({"version":1,"kind":"action","backend":backend,
        "requestId":valid_id("requestId"),"sessionEpoch":valid_id("sessionEpoch"),
        "ok":false,"error":error,"completed":0})
}

impl WindowActions {
    pub(super) fn start(
        backend: Arc<dyn WindowBackend>,
        epoch: Arc<AtomicU32>,
        publish: fn(&Value) -> io::Result<()>,
    ) -> io::Result<Self> {
        let name = backend.name();
        let (sender, receiver) = mpsc::sync_channel::<Request>(1);
        thread::Builder::new().name("window-actions".into()).spawn(move || {
            while let Ok(Request { value, permit }) = receiver.recv() {
                // Keep the existing fresh identity/capability/session checks
                // on the worker, not a stale snapshot taken at admission.
                let reply = session_action_reply(backend.as_ref(), &value,
                    || epoch.load(Ordering::SeqCst));
                // The UI may submit the next command immediately on receipt.
                // Release only after mutation/verification, but before reply.
                drop(permit);
                if publish(&reply).is_err() { std::process::exit(0); }
            }
        })?;
        Ok(Self { sender, busy: Arc::new(AtomicBool::new(false)), backend: name })
    }

    pub(super) fn submit(&self, value: Value) -> Result<(), Value> {
        // The QML client already permits only one pending window operation.
        // Reject overlap rather than queue a late destructive operation.
        if self.busy.compare_exchange(false, true, Ordering::AcqRel, Ordering::Acquire).is_err() {
            return Err(rejection(self.backend, &value, "busy"));
        }
        let request = Request { value, permit: Permit(Arc::clone(&self.busy)) };
        match self.sender.try_send(request) {
            Ok(()) => Ok(()),
            Err(mpsc::TrySendError::Full(request)) =>
                Err(rejection(self.backend, &request.value, "busy")),
            Err(mpsc::TrySendError::Disconnected(request)) =>
                Err(rejection(self.backend, &request.value, "worker-unavailable")),
        }
    }
}
