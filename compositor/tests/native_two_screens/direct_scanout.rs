// SPDX-License-Identifier: GPL-3.0-or-later
//! Output-sized client DMA-BUFs on the guest's two live KMS heads. A
//! successful import, fullscreen state, IPC flag or framebuffer owner does
//! not establish direct scanout: use the feedback for this exact commit.

use std::{
    cell::RefCell,
    sync::{atomic::AtomicBool, Arc, Mutex},
};

use smithay::reexports::gbm::BufferObjectFlags;
use wayland_client::protocol::wl_pointer::{self, WlPointer};
use wayland_protocols::wp::linux_dmabuf::zv1::client::zwp_linux_dmabuf_v1::ZwpLinuxDmabufV1;

use super::explicit_sync::{DmabufClient, Extras};
use super::wp_presentation_feedback::Kind;
use super::*;

#[derive(Clone, Copy, PartialEq)]
pub(super) enum Policy {
    Observe,
    RequireDirect,
}

#[derive(Debug, PartialEq)]
enum Route {
    Composed,
    Direct,
}

#[derive(Debug, Default)]
struct Receipt {
    outputs: Vec<u32>,
    terminal: Option<Terminal>,
}

#[derive(Debug)]
enum Terminal {
    Presented(Kind),
    Discarded,
}

impl Receipt {
    fn route(&self, output: u32, policy: Policy) -> Option<Route> {
        if self.outputs != [output] {
            return None;
        }
        match self.terminal {
            Some(Terminal::Presented(flags)) if flags.contains(Kind::Vsync) => {
                if flags.contains(Kind::ZeroCopy) {
                    Some(Route::Direct)
                } else if policy == Policy::Observe {
                    Some(Route::Composed)
                } else {
                    None
                }
            }
            _ => None,
        }
    }

    fn discarded_only(&self) -> bool {
        self.outputs.is_empty() && matches!(self.terminal, Some(Terminal::Discarded))
    }
}

// Separate user data per feedback object, never a surface counter: late
// feedback must not qualify as a replacement commit or the same output name.
impl Dispatch<WpPresentationFeedback, Arc<Mutex<Receipt>>> for Client {
    fn event(
        _: &mut Self,
        _: &WpPresentationFeedback,
        event: wp_presentation_feedback::Event,
        receipt: &Arc<Mutex<Receipt>>,
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let mut entry = receipt.lock().unwrap();
        assert!(entry.terminal.is_none(), "event after terminal feedback");
        match event {
            wp_presentation_feedback::Event::SyncOutput { output } => {
                entry.outputs.push(output.id().protocol_id());
            }
            wp_presentation_feedback::Event::Presented {
                flags: WEnum::Value(flags),
                ..
            } => {
                entry.terminal = Some(Terminal::Presented(flags));
            }
            wp_presentation_feedback::Event::Discarded => {
                entry.terminal = Some(Terminal::Discarded)
            }
            _ => panic!("unknown presentation feedback {event:?}"),
        }
    }
}

// A fullscreen app can hide the cursor on enter. Don't force pointer focus
// or disable the compositor's software cursor gate on an ineligible scene.
impl Dispatch<WlPointer, ()> for Client {
    fn event(
        _: &mut Self,
        pointer: &WlPointer,
        event: wl_pointer::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let wl_pointer::Event::Enter { serial, .. } = event {
            pointer.set_cursor(serial, None, 0, 0);
        }
    }
}

#[derive(Debug, PartialEq)]
pub(super) enum Phase {
    First,
    Replacement,
}

pub(super) struct Probe {
    allocator: DmabufClient,
    dmabuf: ZwpLinuxDmabufV1,
    policy: Policy,
    _pointer: WlPointer,
    _background: (WlSurface, ZwlrLayerSurfaceV1),
    // Leave a DMA-BUF attached, including over the hotplug boundary.
    current: RefCell<Option<WlBuffer>>,
}

impl Probe {
    pub(super) fn new(
        connection: &Connection,
        queue: &mut EventQueue<Client>,
        client: &mut Client,
        render: &str,
        primary: u32,
        policy: Policy,
    ) -> Self {
        let qh = queue.handle();
        let extras = Extras::new(connection, queue, client);
        let pointer = Client::global(&client.draft.seat, "wl_seat").get_pointer(&qh, ());
        // When the window is on the other head the guest pointer can be
        // over an empty desktop. A private background below the application
        // can still receive enter and request a hidden cursor there.
        let (w, h, _) = client.output_modes[&primary];
        let background = explicit_sync::layer_on(
            queue,
            client,
            primary,
            (w.try_into().unwrap(), h.try_into().unwrap()),
            zwlr_layer_surface_v1::Anchor::Top | zwlr_layer_surface_v1::Anchor::Left,
            zwlr_layer_shell_v1::Layer::Background,
            "gbm-background",
        );
        present_on(
            queue,
            client,
            &background.0,
            (w, h),
            0xff_21_26_32,
            primary,
            "GBM background",
        );
        Self {
            allocator: DmabufClient::new(render),
            dmabuf: extras.bind(&qh, 3).expect("zwp_linux_dmabuf_v1"),
            policy,
            current: RefCell::default(),
            _pointer: pointer,
            _background: background,
        }
    }

    pub(super) fn frame(
        &self,
        queue: &mut EventQueue<Client>,
        client: &mut Client,
        surface: &WlSurface,
        target: u32,
        step: &str,
        phase: Phase,
    ) {
        let qh = queue.handle();
        let (width, height, _) = client.output_modes[&target];
        let size = (width.try_into().unwrap(), height.try_into().unwrap());
        let bo = self.allocator.allocate_size(
            size,
            BufferObjectFlags::RENDERING | BufferObjectFlags::SCANOUT,
        );
        let fresh = DmabufClient::wrap(&bo, &self.dmabuf, &qh);
        assert_ne!(self.current.borrow().as_ref(), Some(&fresh));
        let mut submit = |buffer: Option<&WlBuffer>, feedback: bool, phase: &str| {
            if let Some(buffer) = buffer {
                surface.attach(Some(buffer), 0, 0);
                surface.damage_buffer(0, 0, width, height);
            }
            let done = Arc::new(AtomicBool::new(false));
            let _callback = surface.frame(&qh, done.clone());
            let receipt = Arc::new(Mutex::new(Receipt::default()));
            let _feedback = feedback.then(|| {
                Client::global(&client.presentation, "wp_presentation").feedback(
                    surface,
                    &qh,
                    receipt.clone(),
                )
            });
            surface.commit();
            wait_until(queue, client, &format!("{step}: {phase}"), |_| {
                done.load(Ordering::SeqCst)
                    && (!feedback || receipt.lock().unwrap().terminal.is_some())
            });
            assert_eq!(
                client.configured_fullscreen,
                Some((width, height)),
                "{step}: {phase}"
            );
            let mut entry = receipt.lock().unwrap();
            std::mem::take(&mut *entry)
        };
        let entry = submit(Some(&fresh), true, &format!("{phase:?}"));
        let route = entry
            .route(target, self.policy)
            .unwrap_or_else(|| panic!("{step}: {phase:?} on output {target}: {entry:?}"));
        eprintln!("PASS DMA-BUF {step} {phase:?}: {route:?}, callback + {entry:?}");
        if let Some(previous) = self.current.replace(Some(fresh)) {
            previous.destroy();
        }
        if phase == Phase::Replacement {
            return;
        }
        let direct = route == Route::Direct;
        // No re-attach, no damage, no wake-up from a new key or another
        // commit. A direct front buffer needs no new flip, so require its
        // exact discard *before* committing the replacement. In composition
        // a no-damage update is a callback-only control instead.
        let repeated = submit(None, direct, "same buffer");
        if direct {
            assert!(repeated.discarded_only(), "{step}: {repeated:?}");
            eprintln!("PASS DMA-BUF {step} same buffer: callback + discard, no sync_output");
        } else {
            eprintln!("PASS DMA-BUF {step} same buffer: callback only; direct path NOT verified");
        }
    }
}

#[test]
fn only_the_target_flip_and_zero_copy_prove_direct_scanout() {
    let mut receipt = Receipt {
        outputs: vec![7],
        terminal: Some(Terminal::Presented(Kind::Vsync | Kind::ZeroCopy)),
    };
    assert_eq!(receipt.route(7, Policy::RequireDirect), Some(Route::Direct));
    assert_eq!(receipt.route(9, Policy::Observe), None);
    receipt.outputs.push(9);
    assert_eq!(receipt.route(9, Policy::Observe), None);
    receipt.outputs = vec![9];
    receipt.terminal = Some(Terminal::Presented(Kind::ZeroCopy));
    assert_eq!(receipt.route(9, Policy::Observe), None);
    receipt.terminal = Some(Terminal::Presented(Kind::Vsync));
    assert_eq!(receipt.route(9, Policy::Observe), Some(Route::Composed));
    assert_eq!(receipt.route(9, Policy::RequireDirect), None);
    receipt.terminal = Some(Terminal::Discarded);
    assert_eq!(receipt.route(9, Policy::Observe), None);
    assert!(!receipt.discarded_only());
    receipt.outputs.clear();
    assert!(receipt.discarded_only());
    assert!(!Receipt::default().discarded_only());
}
