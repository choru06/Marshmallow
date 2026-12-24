// SPDX-License-Identifier: GPL-3.0-or-later
//! Explicit sync (`wp_linux_drm_syncobj_v1`) with a real client in a native
//! session: GBM dmabufs from the render node, timeline syncobjs created on
//! the same node and signalled or waited on from the CPU.
//!
//! The commit whose acquire point has not signalled must not be applied
//! while a second client keeps getting frames presented on the same
//! display, and must be applied once the test signals the point. A buffer's
//! release point must stay unsignalled while the buffer is on screen and be
//! signalled once a later commit replaced it. Two protocol errors close the
//! list. CI runs it in the QEMU guest of `native-two-screens-vm.sh`; see
//! `compositor/NATIVE-TWO-SCREENS-VM.ko.md` for what virgl cannot show.
//!
//! [`DmabufClient`] is the reusable part: it allocates GBM buffer objects on
//! a render node and wraps them as `zwp_linux_dmabuf_v1` buffers, which is
//! also what a direct-scanout test needs.

use std::{
    fs::{self, File},
    os::fd::{AsFd, BorrowedFd, OwnedFd},
    path::Path,
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, Mutex,
    },
    time::{Duration, Instant},
};

use smithay::reexports::{
    drm::{self, control::syncobj, control::Device as _},
    gbm::{self, BufferObjectFlags, Format as GbmFormat},
};
use wayland_client::{
    delegate_noop,
    protocol::{
        wl_buffer::WlBuffer,
        wl_callback::{self, WlCallback},
        wl_registry::{self, WlRegistry},
        wl_surface::WlSurface,
    },
    Connection, Dispatch, EventQueue, Proxy, QueueHandle,
};
use wayland_protocols::wp::{
    linux_dmabuf::zv1::client::{
        zwp_linux_buffer_params_v1::{self, ZwpLinuxBufferParamsV1},
        zwp_linux_dmabuf_v1::ZwpLinuxDmabufV1,
    },
    linux_drm_syncobj::v1::client::{
        wp_linux_drm_syncobj_manager_v1::WpLinuxDrmSyncobjManagerV1,
        wp_linux_drm_syncobj_surface_v1::{self, WpLinuxDrmSyncobjSurfaceV1},
        wp_linux_drm_syncobj_timeline_v1::WpLinuxDrmSyncobjTimelineV1,
    },
};
use wayland_protocols_wlr::layer_shell::v1::client::{
    zwlr_layer_shell_v1,
    zwlr_layer_surface_v1::{self, ZwlrLayerSurfaceV1},
};

use super::{ipc_primary_output, present_on, wait_until, Client, Compositor, LogOnPanic, TIMEOUT};

const ADVERTISED: &str = "explicit sync (linux-drm-syncobj-v1) advertised";
const NOT_ADVERTISED: &str = "explicit sync not advertised";
const SIZE: (u32, u32) = (256, 256);

/// The render node, as a DRM device for the syncobj ioctls (allowed on
/// render nodes, no DRM master needed).
struct RenderNode(File);

impl AsFd for RenderNode {
    fn as_fd(&self) -> BorrowedFd<'_> {
        self.0.as_fd()
    }
}

impl drm::Device for RenderNode {}
impl drm::control::Device for RenderNode {}

/// A timeline syncobj the test owns on the render node.
struct Timeline {
    handle: syncobj::Handle,
}

impl Timeline {
    fn new(node: &RenderNode) -> Self {
        let handle = node.create_syncobj(false).expect("create timeline syncobj");
        Self { handle }
    }

    /// A new file descriptor for `wp_linux_drm_syncobj_manager_v1.import_timeline`.
    fn export(&self, node: &RenderNode) -> OwnedFd {
        node.syncobj_to_fd(self.handle, false)
            .expect("export timeline syncobj")
    }

    /// The highest signalled point (the timeline's payload).
    fn value(&self, node: &RenderNode) -> u64 {
        let mut points = [0_u64];
        node.syncobj_timeline_query(&[self.handle], &mut points, false)
            .expect("query timeline syncobj");
        points[0]
    }

    /// Signals `point` from the CPU (`DRM_IOCTL_SYNCOBJ_TIMELINE_SIGNAL`).
    fn signal(&self, node: &RenderNode, point: u64) {
        node.syncobj_timeline_signal(&[self.handle], &[point])
            .expect("signal timeline point");
    }

    /// Waits until `point` has signalled, at most `timeout`. The point may
    /// not even have a fence yet, hence WAIT_FOR_SUBMIT.
    fn wait(&self, node: &RenderNode, point: u64, timeout: Duration) -> bool {
        let now = rustix::time::clock_gettime(rustix::time::ClockId::Monotonic);
        let deadline = (now.tv_sec as i64)
            .saturating_mul(1_000_000_000)
            .saturating_add(now.tv_nsec as i64)
            .saturating_add(timeout.as_nanos() as i64);
        node.syncobj_timeline_wait(&[self.handle], &[point], deadline, true, true, false)
            .is_ok()
    }
}

fn split(point: u64) -> (u32, u32) {
    ((point >> 32) as u32, point as u32)
}

/// GBM buffer objects on the render node, wrapped as linux-dmabuf
/// `wl_buffer`s. Reusable by any test that needs a client dmabuf (a later
/// direct-scanout test can allocate with `BufferObjectFlags::SCANOUT`).
pub(super) struct DmabufClient {
    gbm: gbm::Device<File>,
}

impl DmabufClient {
    pub(super) fn new(render: &str) -> Self {
        let file = File::options()
            .read(true)
            .write(true)
            .open(render)
            .expect("open render node for GBM");
        Self {
            gbm: gbm::Device::new(file).expect("GBM device on the render node"),
        }
    }

    /// An XRGB8888 buffer object, linear if the driver allows it.
    fn allocate(&self, flags: BufferObjectFlags) -> gbm::BufferObject<()> {
        self.allocate_size(SIZE, flags)
    }

    pub(super) fn allocate_size(
        &self,
        size: (u32, u32),
        flags: BufferObjectFlags,
    ) -> gbm::BufferObject<()> {
        self.gbm
            .create_buffer_object::<()>(
                size.0,
                size.1,
                GbmFormat::Xrgb8888,
                flags | BufferObjectFlags::LINEAR,
            )
            .or_else(|_| {
                self.gbm
                    .create_buffer_object::<()>(size.0, size.1, GbmFormat::Xrgb8888, flags)
            })
            .expect("allocate a GBM buffer object")
    }

    /// Imports `bo` through `zwp_linux_dmabuf_v1.create_immed`; an import
    /// the compositor rejects is a protocol error on the connection.
    pub(super) fn wrap(
        bo: &gbm::BufferObject<()>,
        dmabuf: &ZwpLinuxDmabufV1,
        qh: &QueueHandle<Client>,
    ) -> WlBuffer {
        let params = dmabuf.create_params(qh, ());
        let modifier = u64::from(bo.modifier());
        let planes = bo.plane_count();
        let mut fds = Vec::new();
        for plane in 0..planes as i32 {
            let fd = bo.fd_for_plane(plane).expect("export dmabuf plane");
            params.add(
                fd.as_fd(),
                plane as u32,
                bo.offset(plane),
                bo.stride_for_plane(plane),
                (modifier >> 32) as u32,
                modifier as u32,
            );
            fds.push(fd);
        }
        let buffer = params.create_immed(
            bo.width() as i32,
            bo.height() as i32,
            GbmFormat::Xrgb8888 as u32,
            zwp_linux_buffer_params_v1::Flags::empty(),
            qh,
            (),
        );
        params.destroy();
        buffer
    }
}

/// Globals of a connection, collected through a second registry so the
/// shared harness needs no new fields.
type Globals = Arc<Mutex<Vec<(u32, String, u32)>>>;

pub(super) struct Extras {
    registry: WlRegistry,
    globals: Globals,
}

impl Extras {
    pub(super) fn new(
        connection: &Connection,
        queue: &mut EventQueue<Client>,
        client: &mut Client,
    ) -> Self {
        let globals = Globals::default();
        let registry = connection
            .display()
            .get_registry(&queue.handle(), globals.clone());
        queue.roundtrip(client).expect("registry roundtrip");
        Self { registry, globals }
    }

    pub(super) fn bind<I: Proxy + 'static>(&self, qh: &QueueHandle<Client>, max: u32) -> Option<I>
    where
        Client: Dispatch<I, ()>,
    {
        let globals = self.globals.lock().unwrap();
        let (name, _, version) = globals
            .iter()
            .find(|(_, interface, _)| interface == I::interface().name)?;
        Some(
            self.registry
                .bind::<I, _, _>(*name, (*version).min(max), qh, ()),
        )
    }
}

impl Dispatch<WlRegistry, Globals> for Client {
    fn event(
        _: &mut Self,
        _: &WlRegistry,
        event: wl_registry::Event,
        globals: &Globals,
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let wl_registry::Event::Global {
            name,
            interface,
            version,
        } = event
        {
            globals.lock().unwrap().push((name, interface, version));
        }
    }
}

/// The user data flips when the frame callback is done.
impl Dispatch<WlCallback, Arc<AtomicBool>> for Client {
    fn event(
        _: &mut Self,
        _: &WlCallback,
        event: wl_callback::Event,
        done: &Arc<AtomicBool>,
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let wl_callback::Event::Done { .. } = event {
            done.store(true, Ordering::SeqCst);
        }
    }
}

delegate_noop!(Client: ignore ZwpLinuxDmabufV1);
delegate_noop!(Client: ignore ZwpLinuxBufferParamsV1);
delegate_noop!(Client: ignore WpLinuxDrmSyncobjManagerV1);
delegate_noop!(Client: ignore WpLinuxDrmSyncobjSurfaceV1);
delegate_noop!(Client: ignore WpLinuxDrmSyncobjTimelineV1);

/// A layer surface of `size` on `output`, configured and acked.
pub(super) fn layer_on(
    queue: &mut EventQueue<Client>,
    client: &mut Client,
    output: u32,
    size: (u32, u32),
    anchor: zwlr_layer_surface_v1::Anchor,
    level: zwlr_layer_shell_v1::Layer,
    namespace: &str,
) -> (WlSurface, ZwlrLayerSurfaceV1) {
    let qh = queue.handle();
    let surface = Client::global(&client.compositor, "wl_compositor").create_surface(&qh, ());
    let layer = Client::global(&client.layer_shell, "zwlr_layer_shell_v1").get_layer_surface(
        &surface,
        Some(&client.outputs[&output].clone()),
        level,
        namespace.into(),
        &qh,
        (),
    );
    layer.set_size(size.0, size.1);
    layer.set_anchor(anchor);
    client.layer_configure = None;
    surface.commit();
    wait_until(queue, client, "layer surface configure", |c| {
        c.layer_configure.is_some()
    });
    let (serial, _, _) = client.layer_configure.take().unwrap();
    layer.ack_configure(serial);
    (surface, layer)
}

fn presented(client: &Client, surface: &WlSurface) -> usize {
    let id = surface.id().protocol_id();
    client
        .presented
        .iter()
        .filter(|(tag, _)| *tag == id)
        .count()
}

/// Commits until the connection is closed by a protocol error; returns it.
fn expect_protocol_error(
    connection: &Connection,
    queue: &mut EventQueue<Client>,
    client: &mut Client,
    what: &str,
) -> wayland_client::backend::protocol::ProtocolError {
    let deadline = Instant::now() + TIMEOUT;
    loop {
        if queue.roundtrip(client).is_err() {
            break;
        }
        assert!(Instant::now() < deadline, "no protocol error for {what}");
        std::thread::sleep(Duration::from_millis(10));
    }
    connection
        .protocol_error()
        .unwrap_or_else(|| panic!("{what}: the connection failed without a protocol error"))
}

/// Explicit sync on a real KMS session with GBM scanout buffers and a GL
/// renderer on the render node: the global is advertised, an unsignalled acquire point holds the
/// commit back while frames keep flowing, a CPU signal releases it, a
/// replaced buffer's release point is signalled and the current one's is
/// not, and two protocol errors are raised.
#[test]
#[ignore = "requires a seat daemon on an active VT, a DRM device with a render node that supports timeline syncobjs"]
fn native_explicit_sync_acquire_and_release() {
    let device = std::env::var("MARSHMALLOW_TEST_NATIVE_DEVICE").expect("set DRM primary node");
    let render = std::env::var("MARSHMALLOW_TEST_RENDER_NODE").expect("set render node");

    let dir = std::env::temp_dir().join(format!("mm-explicit-sync-{}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).expect("test directory");
    let log = dir.join("compositor.log");
    let _dump = LogOnPanic(log.clone());
    // The GBM scanout path, so the whole session runs on GL and GBM.
    let compositor = Compositor::start(
        &[
            "--native-output",
            &device,
            "auto",
            "--headless-gles",
            "--render-node",
            &render,
            "--native-gbm",
            "--native-single-output",
            "--exit-after",
            "240",
        ],
        &log,
    );
    let (connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    wait_until(&mut queue, &mut client, "a wl_output with a mode", |c| {
        !c.output_names.is_empty() && !c.output_modes.is_empty()
    });

    // 1. The global is advertised, and the log says so.
    wait_for_either(&mut queue, &mut client, &log);
    let text = fs::read_to_string(&log).unwrap_or_default();
    let decision = text
        .lines()
        .find(|line| line.contains(ADVERTISED) || line.contains(NOT_ADVERTISED))
        .unwrap_or_default();
    assert!(
        decision.contains(ADVERTISED),
        "explicit sync was not advertised: {decision}"
    );
    let extras = Extras::new(&connection, &mut queue, &mut client);
    let manager: WpLinuxDrmSyncobjManagerV1 = extras
        .bind(&qh, 1)
        .expect("wp_linux_drm_syncobj_manager_v1 in the registry");
    let dmabuf: ZwpLinuxDmabufV1 = extras
        .bind(&qh, 3)
        .expect("zwp_linux_dmabuf_v1 in the registry");

    let node = RenderNode(
        File::options()
            .read(true)
            .write(true)
            .open(&render)
            .expect("open render node"),
    );
    let allocator = DmabufClient::new(&render);
    let objects: Vec<_> = (0..2)
        .map(|_| allocator.allocate(BufferObjectFlags::RENDERING))
        .collect();
    let buffers: Vec<_> = objects
        .iter()
        .map(|bo| DmabufClient::wrap(bo, &dmabuf, &qh))
        .collect();
    let acquire = Timeline::new(&node);
    let release = Timeline::new(&node);
    let acquire_proxy = manager.import_timeline(acquire.export(&node).as_fd(), &qh, ());
    let release_proxy = manager.import_timeline(release.export(&node).as_fd(), &qh, ());

    let output_name = ipc_primary_output(&compositor.ipc("outputs"));
    let output = client.output_named(&output_name);
    let (surface, _layer) = layer_on(
        &mut queue,
        &mut client,
        output,
        SIZE,
        zwlr_layer_surface_v1::Anchor::Top | zwlr_layer_surface_v1::Anchor::Left,
        zwlr_layer_shell_v1::Layer::Top,
        "explicit-sync",
    );
    let sync_surface = manager.get_surface(&surface, &qh, ());
    queue.roundtrip(&mut client).expect("explicit sync setup");

    // The positive control: another client on the same display whose
    // frames must keep being presented while the first commit waits.
    let (_control_connection, mut control_queue, mut control) = compositor.connect();
    let control_output = control.output_named(&output_name);
    let (control_surface, _control_layer) = layer_on(
        &mut control_queue,
        &mut control,
        control_output,
        (64, 64),
        zwlr_layer_surface_v1::Anchor::Top | zwlr_layer_surface_v1::Anchor::Right,
        zwlr_layer_shell_v1::Layer::Top,
        "explicit-sync-control",
    );
    let mut colour = 0xff_00_00_40_u32;
    let mut control_frame = |queue: &mut EventQueue<Client>, client: &mut Client, what: &str| {
        colour = colour.wrapping_add(0x10);
        present_on(
            queue,
            client,
            &control_surface,
            (64, 64),
            colour,
            control_output,
            what,
        );
    };

    // 2. Commit buffer 0 with acquire point 1, which nobody has signalled.
    let commit = |index: usize, point: u64, done: &Arc<AtomicBool>, client: &mut Client| {
        surface.attach(Some(&buffers[index]), 0, 0);
        surface.damage_buffer(0, 0, SIZE.0 as i32, SIZE.1 as i32);
        let (hi, lo) = split(point);
        sync_surface.set_acquire_point(&acquire_proxy, hi, lo);
        sync_surface.set_release_point(&release_proxy, hi, lo);
        let _callback = surface.frame(&qh, done.clone());
        let _feedback = Client::global(&client.presentation, "wp_presentation").feedback(
            &surface,
            &qh,
            surface.id().protocol_id(),
        );
        client.feedback_requested += 1;
        surface.commit();
    };
    let first_done = Arc::new(AtomicBool::new(false));
    commit(0, 1, &first_done, &mut client);
    queue.roundtrip(&mut client).expect("blocked commit");
    for round in 0..3 {
        control_frame(
            &mut control_queue,
            &mut control,
            &format!("control frame {round} while the acquire point is unsignalled"),
        );
        queue.roundtrip(&mut client).expect("blocked commit");
        assert_eq!(
            presented(&client, &surface),
            0,
            "a commit was presented before its acquire point signalled"
        );
        assert!(
            !first_done.load(Ordering::SeqCst),
            "the frame callback of a commit with an unsignalled acquire point completed"
        );
    }
    assert_eq!(
        acquire.value(&node),
        0,
        "the acquire point signalled by itself"
    );

    // 3. Signal acquire point 1 from the CPU: the commit is applied and
    //    presented on the display.
    acquire.signal(&node, 1);
    wait_until(
        &mut queue,
        &mut client,
        "the commit presented after its acquire point signalled",
        |c| {
            first_done.load(Ordering::SeqCst)
                && c.presented
                    .iter()
                    .any(|(tag, sync)| *tag == surface.id().protocol_id() && *sync == Some(output))
        },
    );

    // 4. Buffer 0 is on screen: its release point stays unsignalled while
    //    the display keeps repainting.
    for round in 0..3 {
        control_frame(
            &mut control_queue,
            &mut control,
            &format!("control frame {round} with buffer 0 current"),
        );
        queue.roundtrip(&mut client).expect("current buffer");
        assert_eq!(
            release.value(&node),
            0,
            "buffer 0's release point signalled while it was still current"
        );
    }

    // 5. Buffer 1 replaces it (acquire point 2 signalled up front): buffer
    //    0's release point signals, buffer 1's does not.
    acquire.signal(&node, 2);
    let second_done = Arc::new(AtomicBool::new(false));
    commit(1, 2, &second_done, &mut client);
    wait_until(
        &mut queue,
        &mut client,
        "the replacing commit presented",
        |c| second_done.load(Ordering::SeqCst) && presented(c, &surface) >= 2,
    );
    assert!(
        release.wait(&node, 1, TIMEOUT),
        "buffer 0's release point did not signal after buffer 1 replaced it"
    );
    control_frame(
        &mut control_queue,
        &mut control,
        "control frame with buffer 1 current",
    );
    queue.roundtrip(&mut client).expect("current buffer");
    assert_eq!(
        release.value(&node),
        1,
        "buffer 1's release point signalled while it was still current"
    );

    // 6. Protocol errors, each on its own connection: an acquire point
    //    without a release point, and sync points on an shm buffer.
    let scratch = Timeline::new(&node);
    for case in ["no release point", "shm buffer"] {
        let (bad_connection, mut bad_queue, mut bad) = compositor.connect();
        let bad_qh = bad_queue.handle();
        let bad_extras = Extras::new(&bad_connection, &mut bad_queue, &mut bad);
        let bad_manager: WpLinuxDrmSyncobjManagerV1 = bad_extras.bind(&bad_qh, 1).unwrap();
        let bad_dmabuf: ZwpLinuxDmabufV1 = bad_extras.bind(&bad_qh, 3).unwrap();
        let timeline = bad_manager.import_timeline(scratch.export(&node).as_fd(), &bad_qh, ());
        let bad_surface =
            Client::global(&bad.compositor, "wl_compositor").create_surface(&bad_qh, ());
        let bad_sync = bad_manager.get_surface(&bad_surface, &bad_qh, ());
        let expected = if case == "shm buffer" {
            let shm = bad.buffer(&bad_qh, 16, 16, 0xff_ff_ff_ff);
            bad_surface.attach(Some(&shm), 0, 0);
            bad_sync.set_acquire_point(&timeline, 0, 1);
            bad_sync.set_release_point(&timeline, 0, 10);
            wp_linux_drm_syncobj_surface_v1::Error::UnsupportedBuffer
        } else {
            let bo = allocator.allocate(BufferObjectFlags::RENDERING);
            let buffer = DmabufClient::wrap(&bo, &bad_dmabuf, &bad_qh);
            bad_surface.attach(Some(&buffer), 0, 0);
            bad_sync.set_acquire_point(&timeline, 0, 1);
            wp_linux_drm_syncobj_surface_v1::Error::NoReleasePoint
        };
        bad_surface.commit();
        let error = expect_protocol_error(&bad_connection, &mut bad_queue, &mut bad, case);
        assert_eq!(
            (error.object_interface.as_str(), error.code),
            ("wp_linux_drm_syncobj_surface_v1", expected as u32),
            "{case}: unexpected protocol error {error:?}"
        );
    }

    // The session survived the failed clients and still presents.
    control_frame(
        &mut control_queue,
        &mut control,
        "control frame after the protocol errors",
    );
    drop(compositor);
    let _ = fs::remove_dir_all(&dir);
}

/// Waits until the compositor has logged its explicit-sync decision.
fn wait_for_either(queue: &mut EventQueue<Client>, client: &mut Client, log: &Path) {
    let deadline = Instant::now() + TIMEOUT;
    loop {
        let text = fs::read_to_string(log).unwrap_or_default();
        if text.contains(ADVERTISED) || text.contains(NOT_ADVERTISED) {
            return;
        }
        assert!(
            Instant::now() < deadline,
            "the compositor logged no explicit-sync decision"
        );
        queue.roundtrip(client).expect("compositor connection");
        std::thread::sleep(Duration::from_millis(20));
    }
}
