// SPDX-License-Identifier: GPL-3.0-or-later
//! Frame progress after the event loop sleeps, without roundtrip traffic.

use super::*;
use smithay::reexports::rustix::{
    event::{poll, PollFd, PollFlags, Timespec},
    io::Errno,
};

/// Flush the requested frame once, then only read. Repeated wl_display.sync
/// requests would wake the compositor and hide a missing backend/maintenance timer.
fn wait_for_frame(queue: &mut EventQueue<Client>, client: &mut Client, tag: u32) -> u32 {
    queue.flush().expect("flush frame request");
    let deadline = Instant::now() + TIMEOUT;
    loop {
        queue.dispatch_pending(client).expect("dispatch frame events");
        if let Some((_, time)) = client.frame_callbacks.iter().find(|&&(id, _)| id == tag) {
            return *time;
        }
        let remaining = deadline.saturating_duration_since(Instant::now());
        assert!(!remaining.is_zero(), "frame callback {tag} stalled without input");
        let Some(reader) = queue.prepare_read() else {
            continue;
        };
        let ready = {
            let mut fds = [PollFd::from_borrowed_fd(reader.connection_fd(), PollFlags::IN)];
            let timeout = Timespec::try_from(remaining).expect("bounded frame timeout");
            poll(&mut fds, Some(&timeout))
        };
        match ready {
            Err(Errno::INTR) => continue,
            Ok(0) => panic!("frame callback {tag} stalled without input"),
            Ok(_) => { reader.read().expect("read frame events"); }
            Err(err) => panic!("poll frame events: {err}"),
        }
    }
}

#[test]
fn callback_only_commits_resume_frames_after_idle() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let window = create_toplevel(&client, &qh, "idle frame callbacks");
    map_toplevel(&mut queue, &mut client, &window, (300, 200), 0xff_00_ff_00);
    wait_until(&mut queue, &mut client, "window focus", |client| {
        client.keyboard_focus.as_ref() == Some(&window.surface)
    });

    thread::sleep(Duration::from_millis(350));
    for tag in 1..=2 {
        // No buffer damage: callback delivery must not depend on a repaint.
        window.surface.frame(&qh, tag);
        window.surface.commit();
        wait_for_frame(&mut queue, &mut client, tag);
    }
}

#[test]
fn locked_clients_keep_throttled_callbacks_without_further_requests() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let window = create_toplevel(&client, &qh, "occluded frame callbacks");
    map_toplevel(&mut queue, &mut client, &window, (300, 200), 0xff_00_ff_00);
    wait_until(&mut queue, &mut client, "window focus", |client| {
        client.keyboard_focus.as_ref() == Some(&window.surface)
    });
    let _lock = Client::global(&client.lock_manager, "ext_session_lock_manager_v1").lock(&qh, ());
    wait_until(&mut queue, &mut client, "locked event", |client| client.locked);
    thread::sleep(Duration::from_millis(350));

    window.surface.frame(&qh, 1u32);
    window.surface.commit();
    let first = wait_for_frame(&mut queue, &mut client, 1);
    window.surface.frame(&qh, 2u32);
    window.surface.commit();
    let second = wait_for_frame(&mut queue, &mut client, 2);
    assert!(second.wrapping_sub(first) >= 1000, "locked client bypassed callback throttle");
    assert!(client.keyboard_focus.as_ref() != Some(&window.surface));
}

#[test]
fn parked_viewport_and_strip_clients_keep_throttled_callbacks_after_idle() {
    for layout in ["viewport_workspaces", "strip_workspaces"] {
        let config = std::env::temp_dir().join(format!("mm-hidden-frame-{}-{}", std::process::id(),
            NEXT_ID.fetch_add(1, Ordering::SeqCst)));
        fs::write(&config, format!("{layout} = [1]\nviewport_columns = 1\nviewport_animation_ms = 0\n"))
            .expect("write viewport config");
        let compositor = Compositor::start(&["--config", config.to_str().unwrap()]);
        let _ = fs::remove_file(config);
        let (_a, mut aq, mut ac) = compositor.connect();
        let ah = aq.handle();
        let first = create_toplevel(&ac, &ah, "parked callback client");
        map_toplevel(&mut aq, &mut ac, &first, OUTPUT_SIZE, 0xff_ff_00_00);
        wait_until(&mut aq, &mut ac, "first tiled and focused", |c| {
            c.keyboard_focus.as_ref() == Some(&first.surface)
                && c.toplevel_size == Some(OUTPUT_SIZE)
        });
        commit_toplevel_buffer(&mut ac, &ah, &first, OUTPUT_SIZE, 0xff_ff_00_00);

        let (_b, mut bq, mut bc) = compositor.connect();
        let bh = bq.handle();
        let second = create_toplevel(&bc, &bh, "current page");
        map_toplevel(&mut bq, &mut bc, &second, OUTPUT_SIZE, 0xff_00_ff_00);
        wait_until(&mut bq, &mut bc, "next tile focused", |c| {
            c.keyboard_focus.as_ref() == Some(&second.surface)
                && c.toplevel_size == Some(OUTPUT_SIZE)
        });
        commit_toplevel_buffer(&mut bc, &bh, &second, OUTPUT_SIZE, 0xff_00_ff_00);
        bq.roundtrip(&mut bc).expect("settled second tile");
        wait_until(&mut aq, &mut ac, "parked client unfocused", |c| c.keyboard_focus.is_none());
        thread::sleep(Duration::from_millis(350));

        // No input, buffer damage or display.sync traffic during either
        // wait. The maintenance heartbeat must service the hidden tile.
        first.surface.frame(&ah, 1u32);
        first.surface.commit();
        let one = wait_for_frame(&mut aq, &mut ac, 1);
        // Request both categories before waiting: the current tile must
        // keep progressing while the parked tile remains throttled.
        first.surface.frame(&ah, 2u32);
        first.surface.commit();
        aq.flush().expect("flush parked callback");
        for tag in 10..=11u32 {
            second.surface.frame(&bh, tag);
            second.surface.commit();
            wait_for_frame(&mut bq, &mut bc, tag);
        }
        let two = wait_for_frame(&mut aq, &mut ac, 2);
        assert!(two.wrapping_sub(one) >= 1000, "{layout}: parked client bypassed throttle");
        assert!(ac.keyboard_focus.is_none());
        drop(compositor);
    }
}
