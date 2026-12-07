// SPDX-License-Identifier: GPL-3.0-or-later
//! File and parser contracts required for reloading a running compositor.

use super::*;
use std::{
    fs,
    sync::atomic::{AtomicUsize, Ordering},
    time::Duration,
};

static NEXT_CONFIG: AtomicUsize = AtomicUsize::new(0);

struct ConfigFile {
    directory: PathBuf,
    path: PathBuf,
}

impl ConfigFile {
    fn new(contents: &[u8]) -> Self {
        let directory = std::env::temp_dir().join(format!(
            "mm-config-{}-{}",
            std::process::id(),
            NEXT_CONFIG.fetch_add(1, Ordering::Relaxed),
        ));
        fs::create_dir(&directory).unwrap();
        let path = directory.join("compositor.toml");
        fs::write(&path, contents).unwrap();
        Self { directory, path }
    }
}

impl Drop for ConfigFile {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.directory);
    }
}

#[test]
fn reload_action_can_be_bound_without_a_command() {
    assert!(parse("[[binding]]\nkeys = 'Alt+F5'\naction = 'reload-config'").is_ok());
    assert!(parse("[[binding]]\nkeys = 'Alt+F5'\naction = 'reload-config'\ncommand = ['sh']").is_err());
}

#[test]
fn keyboard_repeat_values_cannot_create_invalid_or_extreme_protocol_events() {
    for (name, value) in [
        ("repeat_rate", -1), ("repeat_rate", 1001),
        ("repeat_delay", -1), ("repeat_delay", 60_001),
    ] {
        assert!(parse(&format!("[keyboard]\n{name} = {value}")).is_err(), "{name}={value}");
    }
    for (name, value) in [
        ("repeat_rate", 0), ("repeat_rate", 1000),
        ("repeat_delay", 0), ("repeat_delay", 60_000),
    ] {
        assert!(parse(&format!("[keyboard]\n{name} = {value}")).is_ok(), "{name}={value}");
    }
}

#[test]
fn keyboard_and_binding_nuls_are_rejected_before_calling_xkb() {
    for field in ["rules", "model", "layout", "variant", "options"] {
        assert!(parse(&format!("[keyboard]\n{field} = \"a\\u0000b\"")).is_err(), "{field}");
    }
    assert!(parse_combo("Super+A\0B").is_err());
}

#[test]
fn config_file_reads_have_a_one_mebibyte_budget() {
    let file = ConfigFile::new(&vec![b'#'; 1024 * 1024]);
    assert_eq!(load(&file.path), Ok(Config::default()));
    fs::write(&file.path, vec![b'#'; 1024 * 1024 + 1]).unwrap();
    assert!(load(&file.path).is_err());
}

#[test]
fn invalid_utf8_and_directories_are_rejected() {
    let file = ConfigFile::new(&[0xff, 0xfe]);
    assert!(load(&file.path).is_err());
    assert!(load(&file.directory).is_err());
}

#[test]
fn regular_config_symlinks_remain_supported() {
    let file = ConfigFile::new(b"drag_snap = false");
    let link = file.directory.join("linked.toml");
    std::os::unix::fs::symlink(&file.path, &link).unwrap();
    assert!(!load(&link).unwrap().drag_snap);
}

#[test]
fn fifo_config_does_not_wait_for_a_writer() {
    let file = ConfigFile::new(b"");
    let fifo = file.directory.join("pipe.toml");
    smithay::reexports::rustix::fs::mkfifo(
        &fifo,
        smithay::reexports::rustix::fs::Mode::RUSR
            | smithay::reexports::rustix::fs::Mode::WUSR,
    ).unwrap();
    let (sender, receiver) = std::sync::mpsc::sync_channel(1);
    std::thread::spawn(move || {
        let _ = sender.send(load(&fifo));
    });
    assert!(receiver.recv_timeout(Duration::from_secs(2))
        .expect("a FIFO must be rejected without blocking on open").is_err());
}
