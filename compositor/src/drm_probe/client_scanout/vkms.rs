// SPDX-License-Identifier: GPL-3.0-or-later
//! The direct-scanout hand-off against a real KMS driver: VKMS.
//!
//! The planner tests decide from made-up facts, and the primary plane of
//! the QEMU guest's virtio-gpu lists no formats, so the compositor never
//! offers a client buffer there. VKMS lists its plane formats, accepts a
//! buffer that another file of the same device made, and computes a CRC of
//! every frame it shows. That is enough to check that `present_client`
//! really puts the client's pixels on the plane, keeps the buffer until a
//! later flip has replaced it, and leaves the output usable when KMS
//! refuses a buffer.
//!
//! The same CRC also shows whether a gamma ramp (Night Light) reaches the
//! screen, so that check lives here too: the ramp `VkmsOutput::set_gamma`
//! hands to KMS must change the pixels exactly as the ramp says.
//!
//! Needs root (DRM master and debugfs) and a VKMS device no other DRM
//! master uses. The kernel console may be on it; the test takes the screen
//! over as a native session does, and the console gets it back afterwards.
//!
//! ```sh
//! sudo modprobe vkms
//! bin=$(cargo test --features native-session --manifest-path compositor/Cargo.toml \
//!   --bin marshmallow-compositor --no-run --message-format=json \
//!   | jq -r 'select(.executable != null) | .executable' | tail -n 1)
//! sudo "$bin" --ignored --exact \
//!   drm_probe::client_scanout::vkms::client_buffer_reaches_the_plane_and_is_held_until_replaced
//! ```

use std::{
    any::Any,
    fs::{self, File},
    io::{self, Read},
    os::unix::fs::OpenOptionsExt,
    path::{Path, PathBuf},
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc,
    },
    thread::sleep,
    time::{Duration, Instant},
};

use smithay::{
    backend::allocator::{
        dmabuf::{Dmabuf, DmabufFlags},
        Fourcc, Modifier,
    },
    reexports::{
        drm::{buffer::Buffer as _, control::Device as _, Device as _, VblankWaitFlags, VblankWaitTarget},
        rustix::fs::OFlags,
    },
};

use super::{
    super::{copy_rows, is_virtual_test_driver, ProbeDevice, VkmsOutput},
    ClientScanout,
};

/// Stands in for the compositor's reference to a client buffer. It is
/// dropped at the moment the client would be told it may reuse the buffer.
struct Hold(Arc<AtomicBool>);

impl Drop for Hold {
    fn drop(&mut self) {
        self.0.store(true, Ordering::SeqCst);
    }
}

fn hold() -> (Box<dyn Any>, Arc<AtomicBool>) {
    let released = Arc::new(AtomicBool::new(false));
    let hold: Box<dyn Any> = Box::new(Hold(released.clone()));
    (hold, released)
}

fn released(flag: &AtomicBool) -> bool {
    flag.load(Ordering::SeqCst)
}

/// A picture whose rows and columns all differ, so a wrong buffer, size or
/// stride changes the CRC.
fn picture(size: (u32, u32), seed: u8) -> Vec<u8> {
    let (width, height) = (size.0 as usize, size.1 as usize);
    let mut pixels = Vec::with_capacity(width * height * 4);
    for y in 0..height {
        for x in 0..width {
            let mix = (x * 31 + y * 17) as u8;
            pixels.extend_from_slice(&[mix ^ seed, (x >> 2) as u8, (y >> 1) as u8 ^ seed, 0xff]);
        }
    }
    pixels
}

/// The first VKMS card. Once VKMS is loaded the kernel console (fbcon)
/// keeps its screen lit, so the output is opened the way a native session
/// opens one: it takes the screen over. A card of any other driver is
/// skipped before anything on it changes.
fn open_vkms() -> (PathBuf, VkmsOutput) {
    let mut cards: Vec<PathBuf> = fs::read_dir("/dev/dri")
        .expect("/dev/dri")
        .flatten()
        .map(|entry| entry.path())
        .filter(|path| {
            path.file_name().and_then(|name| name.to_str()).is_some_and(|name| name.starts_with("card"))
        })
        .collect();
    cards.sort();
    let mut refused = Vec::new();
    for card in cards {
        match open_taking_over(&card) {
            Ok(output) => return (card, output),
            Err(err) => refused.push(format!("{}: {err}", card.display())),
        }
    }
    panic!("no usable VKMS device (sudo modprobe vkms, then run as root): {refused:?}");
}

fn open_taking_over(card: &Path) -> io::Result<VkmsOutput> {
    let device = ProbeDevice(
        File::options().read(true).write(true).custom_flags(OFlags::NONBLOCK.bits() as i32).open(card)?,
    );
    if !is_virtual_test_driver(device.get_driver()?.name()) {
        return Err(io::Error::other("not a VKMS device"));
    }
    VkmsOutput::open_device(device, "auto", None, None, true, None, None, None)
}

/// What a client does with its own file on the device: allocate a buffer,
/// draw into it and export it as a DMA-BUF. `declared` is the format the
/// client claims; the memory is always a linear 32-bit buffer.
fn client_buffer(client: &ProbeDevice, size: (u32, u32), declared: Fourcc, pixels: &[u8]) -> Dmabuf {
    let mut dumb = client.create_dumb_buffer(size, Fourcc::Xrgb8888, 32).expect("client buffer");
    let pitch = dumb.pitch();
    {
        let mut map = client.map_dumb_buffer(&mut dumb).expect("map the client buffer");
        copy_rows(pixels, map.as_mut(), size.0 as usize, size.1 as usize, pitch as usize)
            .expect("draw into the client buffer");
    }
    let fd = client
        .buffer_to_prime_fd(dumb.handle(), (OFlags::CLOEXEC | OFlags::RDWR).bits())
        .expect("export the client buffer");
    let mut builder =
        Dmabuf::builder((size.0 as i32, size.1 as i32), declared, Modifier::Linear, DmabufFlags::empty());
    assert!(builder.add_plane(fd, 0, 0, pitch), "attach the client buffer's plane");
    builder.build().expect("client DMA-BUF")
}

/// VKMS's CRC of the frames it composes, read from debugfs as IGT does.
struct Crc {
    data: PathBuf,
    /// The CRTC's index, which is also how a vblank query names it.
    pipe: u32,
}

impl Crc {
    fn locate(output: &VkmsOutput) -> Self {
        let resources = output.device.resource_handles().expect("KMS resources");
        let index = resources
            .crtcs()
            .iter()
            .position(|crtc| *crtc == output.plan.crtc)
            .expect("the output's CRTC is listed");
        let root = Path::new("/sys/kernel/debug/dri");
        let entries = fs::read_dir(root)
            .unwrap_or_else(|err| panic!("{}: {err} (run as root with debugfs mounted)", root.display()));
        for entry in entries.flatten() {
            let dir = entry.path();
            let name = fs::read_to_string(dir.join("name")).unwrap_or_default();
            let data = dir.join(format!("crtc-{index}/crc/data"));
            if name.starts_with("vkms") && data.exists() {
                return Self { data, pipe: u32::try_from(index).expect("CRTC index") };
            }
        }
        panic!("no VKMS CRC file under {}", root.display());
    }

    /// The CRC of what the CRTC shows now. Opening the file starts the
    /// capture.
    ///
    /// VKMS composes each frame on a worker and then reports its CRC for
    /// every vblank that passed meanwhile. With a gamma ramp set, composing
    /// takes several vblanks, so a composition of the previous picture can
    /// still be running when a flip completes, and its CRCs are the first
    /// ones a new capture gets. Only frames that began after this call
    /// count, and two of them have to agree.
    fn read(&self, output: &VkmsOutput) -> u32 {
        let now = output
            .device
            .wait_vblank(VblankWaitTarget::Relative(0), VblankWaitFlags::empty(), self.pipe, 0)
            .expect("the current vblank count")
            .frame();
        let mut file = File::options()
            .read(true)
            .custom_flags(OFlags::NONBLOCK.bits() as i32)
            .open(&self.data)
            .unwrap_or_else(|err| panic!("{}: {err}", self.data.display()));
        let deadline = Instant::now() + Duration::from_secs(5);
        let mut earlier = 0;
        let mut last: Option<u32> = None;
        let mut line = [0u8; 64];
        loop {
            match file.read(&mut line) {
                Ok(0) => panic!("{}: no CRC source is set", self.data.display()),
                Ok(len) => {
                    // "0x<frame> 0x<crc>\n"
                    let text = String::from_utf8_lossy(&line[..len]).into_owned();
                    let mut fields = text
                        .split_whitespace()
                        .map(|field| u32::from_str_radix(field.trim_start_matches("0x"), 16).ok());
                    let (Some(Some(frame)), Some(Some(value))) = (fields.next(), fields.next()) else {
                        panic!("unexpected CRC line {text:?}");
                    };
                    // The counter is 32 bits wide and may wrap.
                    if frame.wrapping_sub(now) as i32 <= 0 {
                        earlier += 1;
                    } else if last == Some(value) {
                        if std::env::var_os("PROBE_TRACE").is_some() {
                            eprintln!("READ now={now} earlier={earlier} frame={frame} line={:?}", text.trim());
                        }
                        return value;
                    } else {
                        last = Some(value);
                    }
                }
                Err(err) if err.kind() == io::ErrorKind::WouldBlock => sleep(Duration::from_millis(4)),
                Err(err) => panic!("{}: {err}", self.data.display()),
            }
            assert!(
                Instant::now() < deadline,
                "no steady CRC within 5 s after vblank {now}: {earlier} earlier frames, last {last:x?}"
            );
        }
    }
}

fn finish_flip(output: &mut VkmsOutput) {
    let deadline = Instant::now() + Duration::from_secs(3);
    while output.receive_completion().expect("page flip completion").is_none() {
        assert!(Instant::now() < deadline, "the page flip did not complete");
        sleep(Duration::from_millis(2));
    }
}

/// The plane reads the client buffer that the output says is on screen.
fn plane_shows_client_frame(output: &VkmsOutput) -> bool {
    let on_plane = output.device.get_plane(output.plan.plane).expect("plane state").framebuffer();
    on_plane.is_some() && on_plane == output.client_front.as_ref().map(|frame| frame.fb())
}

/// The plane reads the compositor's own front buffer.
fn plane_shows_composited_frame(output: &VkmsOutput) -> bool {
    let on_plane = output.device.get_plane(output.plan.plane).expect("plane state").framebuffer();
    on_plane.is_some() && on_plane == output.buffers[output.front].as_ref().map(|buffer| buffer.fb)
}

/// Framebuffers this DRM file owns: the two composited buffers plus any
/// client framebuffer that was not removed yet.
fn framebuffers(output: &VkmsOutput) -> usize {
    output.device.resource_handles().expect("KMS resources").framebuffers().len()
}

#[test]
#[ignore = "needs root and a VKMS device: sudo modprobe vkms, then run the test binary as root with --ignored"]
fn client_buffer_reaches_the_plane_and_is_held_until_replaced() {
    let (card, mut output) = open_vkms();
    let ((width, height), _) = output.mode();
    let size = (u32::try_from(width).expect("mode width"), u32::try_from(height).expect("mode height"));
    let xrgb_linear = (Fourcc::Xrgb8888 as u32, u64::from(Modifier::Linear));
    assert!(
        output.plane_formats().contains(&xrgb_linear),
        "the VKMS primary plane must list linear XRGB8888: {:x?}",
        output.plane_formats()
    );
    let crc = Crc::locate(&output);
    // A second file on the card, like a client's own device: it is not
    // the DRM master and only allocates and exports buffers.
    let client =
        ProbeDevice(File::options().read(true).write(true).open(&card).expect("a second file on the card"));
    let own_framebuffers = framebuffers(&output);

    // Two composited frames give the reference CRCs.
    let first = picture(size, 0x00);
    let second = picture(size, 0x5a);
    output.present(&first).expect("composited frame");
    finish_flip(&mut output);
    let crc_first = crc.read(&output);
    output.present(&second).expect("composited frame");
    finish_flip(&mut output);
    let crc_second = crc.read(&output);
    assert_ne!(crc_first, crc_second, "the CRC must tell the two pictures apart");
    assert!(plane_shows_composited_frame(&output));

    // A client buffer with the first picture while the screen shows the
    // second one: the flip is queued and nothing else fits beside it.
    let buffer_one = client_buffer(&client, size, Fourcc::Xrgb8888, &first);
    let (hold_one, released_one) = hold();
    assert_eq!(output.present_client(&buffer_one, 1, hold_one).expect("client flip"), ClientScanout::Queued);
    let (hold_busy, released_busy) = hold();
    let busy = output.present_client(&buffer_one, 2, hold_busy).expect_err("a second flip has to wait");
    assert_eq!(busy.kind(), io::ErrorKind::WouldBlock);
    assert!(released(&released_busy), "a buffer that was not queued is not kept");
    assert!(!output.is_poisoned());
    finish_flip(&mut output);
    assert_eq!(crc.read(&output), crc_first, "the plane must show the client's pixels");
    assert!(plane_shows_client_frame(&output));
    assert_eq!(framebuffers(&output), own_framebuffers + 1);
    assert!(!released(&released_one), "KMS still reads the client buffer");

    // The same buffer again needs no flip and no second reference.
    let (hold_again, released_again) = hold();
    assert_eq!(output.present_client(&buffer_one, 1, hold_again).expect("same buffer"), ClientScanout::Unchanged);
    assert!(!output.busy());
    assert!(released(&released_again));
    assert!(!released(&released_one));

    // The next client buffer replaces it; only the completed flip gives
    // the first buffer back.
    let buffer_two = client_buffer(&client, size, Fourcc::Xrgb8888, &second);
    let (hold_two, released_two) = hold();
    assert_eq!(output.present_client(&buffer_two, 2, hold_two).expect("client flip"), ClientScanout::Queued);
    assert!(!released(&released_one), "the first buffer is on screen until the flip completes");
    finish_flip(&mut output);
    assert_eq!(crc.read(&output), crc_second, "the plane must show the second client buffer");
    assert!(plane_shows_client_frame(&output));
    assert!(released(&released_one), "a replaced buffer goes back to the client");
    assert!(!released(&released_two));
    assert_eq!(framebuffers(&output), own_framebuffers + 1);

    // A composited frame takes the plane back, as when an overlay appears.
    output.present(&first).expect("composited frame after direct scanout");
    assert!(!released(&released_two), "the client buffer is on screen until the flip completes");
    finish_flip(&mut output);
    assert_eq!(crc.read(&output), crc_first, "the composited frame must be on screen again");
    assert!(plane_shows_composited_frame(&output));
    assert!(released(&released_two));
    assert_eq!(framebuffers(&output), own_framebuffers, "client framebuffers must not pile up");

    // A format no plane shows cannot become a framebuffer: a quiet no that
    // changes nothing on screen and keeps the formats that do work.
    let odd = client_buffer(&client, size, Fourcc::C8, &second);
    let (hold_odd, released_odd) = hold();
    assert_eq!(output.present_client(&odd, 3, hold_odd).expect("quiet decline"), ClientScanout::Declined);
    assert!(released(&released_odd));
    assert!(!output.busy() && !output.is_poisoned());
    assert!(output.plane_formats().contains(&xrgb_linear), "a format that works stays on offer");

    // A buffer smaller than the mode becomes a framebuffer, but the
    // TEST_ONLY commit refuses it. That format is not offered again.
    let small_size = (size.0 / 2, size.1 / 2);
    let small = client_buffer(&client, small_size, Fourcc::Xrgb8888, &picture(small_size, 0x33));
    let (hold_small, released_small) = hold();
    assert_eq!(output.present_client(&small, 4, hold_small).expect("quiet decline"), ClientScanout::Declined);
    assert!(released(&released_small));
    assert!(!output.busy() && !output.is_poisoned());
    assert!(!output.plane_formats().contains(&xrgb_linear), "a format KMS refused is not offered again");
    assert_eq!(framebuffers(&output), own_framebuffers, "a refused framebuffer is removed");
    assert_eq!(crc.read(&output), crc_first, "a refused buffer must not reach the screen");
    assert!(plane_shows_composited_frame(&output));

    // The output keeps working after both refusals.
    output.present(&second).expect("composited frame after a refusal");
    finish_flip(&mut output);
    assert_eq!(crc.read(&output), crc_second);
}

/// One channel of a ramp: entry `i` is `map(i)` widened from 8 to 16 bits,
/// the same widening VKMS applies to an 8-bit pixel. With 256 entries the
/// ramp then sends pixel value `i` to exactly `map(i)`.
fn channel(map: impl Fn(u8) -> u8) -> Vec<u16> {
    (0..=u8::MAX).map(|value| u16::from(map(value)) * 257).collect()
}

/// A warm ramp like Night Light's: red untouched, green dimmed, blue halved.
fn warm_green(value: u8) -> u8 {
    (u16::from(value) * 3 / 4) as u8
}

fn warm_blue(value: u8) -> u8 {
    value / 2
}

#[test]
#[ignore = "needs root and a VKMS device: sudo modprobe vkms, then run the test binary as root with --ignored"]
fn gamma_ramp_changes_the_pixels_on_screen_and_identity_restores_them() {
    use crate::handlers::gamma_control::GammaRamp;

    let (_card, mut output) = open_vkms();
    let ((width, height), _) = output.mode();
    let size = (u32::try_from(width).expect("mode width"), u32::try_from(height).expect("mode height"));
    // VKMS has a 256-entry ramp. The exact comparison below relies on it:
    // every 8-bit pixel value then has an entry of its own.
    assert_eq!(output.gamma_length(), Some(256), "the VKMS CRTC must offer a 256-entry gamma ramp");
    let crc = Crc::locate(&output);
    let identity = GammaRamp::identity(256);
    assert_eq!(identity.red, channel(|value| value), "the compositor's identity ramp must be the exact identity");

    // Start from the identity ramp, whatever an earlier run left behind:
    // the picture as it is. Green and blue are kept to multiples of four.
    // VKMS looks a pixel up between two neighbouring ramp entries, and at
    // those values both the warm ramp and the identity ramp rise from one
    // entry to the next, so the comparison below does not depend on how a
    // kernel rounds that step.
    output.set_gamma(&identity.red, &identity.green, &identity.blue).expect("set the identity ramp");
    let mut plain = picture(size, 0x00);
    if std::env::var_os("PROBE_UNMASKED").is_none() {
        for pixel in plain.chunks_exact_mut(4) {
            pixel[0] &= 0xfc;
            pixel[1] &= 0xfc;
        }
    }
    eprintln!("PROBE unmasked={} gamma_length={:?}", std::env::var_os("PROBE_UNMASKED").is_some(), output.gamma_length());
    output.present(&plain).expect("composited frame");
    finish_flip(&mut output);
    let crc_plain = crc.read(&output);

    // The same picture with the warm ramp worked into its pixels by hand
    // (bytes are blue, green, red, unused), shown through the identity
    // ramp: the reference for what the warm ramp must do.
    let mut warmed = plain.clone();
    for pixel in warmed.chunks_exact_mut(4) {
        pixel[0] = warm_blue(pixel[0]);
        pixel[1] = warm_green(pixel[1]);
    }
    output.present(&warmed).expect("composited frame");
    finish_flip(&mut output);
    let crc_warmed = crc.read(&output);
    assert_ne!(crc_plain, crc_warmed, "the CRC must tell the warm picture from the plain one");

    // Back to the plain picture, then the warm ramp through the path the
    // compositor uses. No new frame is submitted: the ramp alone has to
    // change what the CRTC shows, to exactly the reference.
    output.present(&plain).expect("composited frame");
    finish_flip(&mut output);
    assert_eq!(crc.read(&output), crc_plain);
    output
        .set_gamma(&identity.red, &channel(warm_green), &channel(warm_blue))
        .expect("set the warm ramp");
    assert_eq!(crc.read(&output), crc_warmed, "the ramp must change the pixels on screen exactly as it says");
    assert!(!output.busy() && !output.is_poisoned());

    // The ramp stays in force for later frames.
    output.present(&plain).expect("composited frame under the ramp");
    finish_flip(&mut output);
    assert_eq!(crc.read(&output), crc_warmed, "a new frame must be shown through the ramp too");

    // A ramp of the wrong length is refused and changes nothing.
    let short = channel(|value| value)[..128].to_vec();
    output.set_gamma(&short, &short, &short).expect_err("a ramp of the wrong length is refused");
    assert_eq!(crc.read(&output), crc_warmed, "a refused ramp must leave the screen as it was");

    // The identity ramp, as the compositor sends it when Night Light ends,
    // brings the plain picture back.
    output.set_gamma(&identity.red, &identity.green, &identity.blue).expect("set the identity ramp");
    assert_eq!(crc.read(&output), crc_plain, "the identity ramp must restore the picture");

    // The output keeps working.
    output.present(&warmed).expect("composited frame after the ramps");
    finish_flip(&mut output);
    assert_eq!(crc.read(&output), crc_warmed);
}

#[test]
#[ignore = "probe only"]
fn probe_gamma_facts() {
    use crate::handlers::gamma_control::GammaRamp;

    let (_card, mut output) = open_vkms();
    let ((width, height), _) = output.mode();
    let size = (u32::try_from(width).expect("mode width"), u32::try_from(height).expect("mode height"));
    let crc = Crc::locate(&output);
    let count = (size.0 * size.1) as usize;
    let solid = |b: u8, g: u8, r: u8| -> Vec<u8> {
        let mut pixels = Vec::with_capacity(count * 4);
        for _ in 0..count {
            pixels.extend_from_slice(&[b, g, r, 0xff]);
        }
        pixels
    };
    let black = solid(0, 0, 0);
    let white = solid(255, 255, 255);
    let grey = solid(128, 128, 128);
    let half = solid(64, 96, 128);
    let mut plain = picture(size, 0x00);
    for pixel in plain.chunks_exact_mut(4) {
        pixel[0] &= 0xfc;
        pixel[1] &= 0xfc;
    }
    let mut warmed = plain.clone();
    for pixel in warmed.chunks_exact_mut(4) {
        pixel[0] = warm_blue(pixel[0]);
        pixel[1] = warm_green(pixel[1]);
    }
    let show = |output: &mut VkmsOutput, name: &str, pixels: &[u8]| -> u32 {
        output.present(pixels).expect("composited frame");
        finish_flip(output);
        let value = crc.read(output);
        eprintln!("FACT {name} crc={value:08x}");
        value
    };
    eprintln!("FACT gamma_length={:?} mode={size:?}", output.gamma_length());
    eprintln!("FACT --- before any ramp is set by this process");
    show(&mut output, "black", &black);
    show(&mut output, "white", &white);
    show(&mut output, "grey", &grey);
    show(&mut output, "half", &half);
    show(&mut output, "plain", &plain);
    show(&mut output, "warmed", &warmed);

    let identity = GammaRamp::identity(256);
    eprintln!("FACT identity[0..4]={:?} identity[252..]={:?}", &identity.red[..4], &identity.red[252..]);
    let result = output.set_gamma(&identity.red, &identity.green, &identity.blue);
    eprintln!("FACT --- identity ramp set: {result:?}");
    eprintln!("FACT warmed-still-shown crc={:08x}", crc.read(&output));
    show(&mut output, "black", &black);
    show(&mut output, "white", &white);
    show(&mut output, "grey", &grey);
    show(&mut output, "half", &half);
    show(&mut output, "plain", &plain);
    show(&mut output, "warmed", &warmed);

    let full = vec![u16::MAX; 256];
    let result = output.set_gamma(&full, &full, &full);
    eprintln!("FACT --- all-0xffff ramp set: {result:?}");
    show(&mut output, "black", &black);
    show(&mut output, "plain", &plain);

    let inverted: Vec<u16> = channel(|value| 255 - value);
    let result = output.set_gamma(&inverted, &inverted, &inverted);
    eprintln!("FACT --- inverted ramp set: {result:?}");
    show(&mut output, "black", &black);
    show(&mut output, "white", &white);
    show(&mut output, "plain", &plain);

    let mut first_only = identity.red.clone();
    first_only[0] = 0x8080;
    let result = output.set_gamma(&first_only, &first_only, &first_only);
    eprintln!("FACT --- identity with entry 0 = 0x8080: {result:?}");
    show(&mut output, "black", &black);
    show(&mut output, "white", &white);
    show(&mut output, "plain", &plain);

    let result = output.set_gamma(&identity.red, &channel(warm_green), &channel(warm_blue));
    eprintln!("FACT --- warm ramp set: {result:?}");
    show(&mut output, "plain", &plain);
    show(&mut output, "half", &half);
    let result = output.set_gamma(&identity.red, &identity.green, &identity.blue);
    eprintln!("FACT --- identity ramp set again: {result:?}");
    show(&mut output, "plain", &plain);
}
