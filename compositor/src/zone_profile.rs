// SPDX-License-Identifier: GPL-3.0-or-later
//! Observe only the editor's active profile, not the main TOML or saved slots.
use std::{
    collections::BTreeMap,
    fs::OpenOptions,
    io::{self, Read},
    os::unix::fs::OpenOptionsExt,
    path::{Path, PathBuf},
    sync::{Arc, Mutex},
    thread,
    time::Duration,
};

use tracing::{info, warn};
use crate::{config::{self, Config, ConfigError}, wm::geometry::SnapZone};

type Zones = BTreeMap<String, SnapZone>;
type Snapshot = Result<Zones, ConfigError>;
const MAX_BYTES: u64 = 8192;
const POLL_INTERVAL: Duration = Duration::from_secs(1);

fn profile_path(path: Option<&Path>, explicit: bool, valid: bool, config: &Config) -> Option<PathBuf> {
    if explicit || !valid || !config.snap_zones.is_empty() || !config.drag_snap {
        return None;
    }
    Some(path?.parent()?.parent()?.join("marshmallow-snap-zones.toml"))
}

fn read_profile(path: &Path) -> Snapshot {
    // Opening a FIFO must not block; a symlink is never a profile. Check
    // the opened descriptor rather than racing a pre-open metadata check.
    let file = match OpenOptions::new().read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open(path) {
        Ok(file) => file,
        Err(err) if err.kind() == io::ErrorKind::NotFound => return Ok(Zones::new()),
        Err(err) => return Err(ConfigError::Read(err.to_string())),
    };
    let meta = file.metadata().map_err(|err| ConfigError::Read(err.to_string()))?;
    if !meta.is_file() || meta.len() > MAX_BYTES {
        return Err(ConfigError::Read("non-regular or oversized editor profile".into()));
    }
    let mut text = String::new();
    file.take(MAX_BYTES + 1).read_to_string(&mut text)
        .map_err(|err| ConfigError::Read(err.to_string()))?;
    config::parse_zone_profile(&text)
}

#[derive(Default)]
struct Pending {
    last_seen: Option<Snapshot>,
    next: Option<Zones>,
}

impl Pending {
    // Returns true only for a different observation, for bounded logging.
    fn observe(&mut self, snapshot: Snapshot) -> bool {
        if self.last_seen.as_ref() == Some(&snapshot) {
            return false;
        }
        self.next = snapshot.as_ref().ok().cloned();
        self.last_seen = Some(snapshot);
        true
    }

    fn take_if_safe(&mut self, safe: bool) -> Option<Zones> {
        if safe { self.next.take() } else { None }
    }
}

pub struct Monitor {
    latest: Arc<Mutex<Option<Snapshot>>>,
    pending: Pending,
}

impl Monitor {
    pub fn start(path: Option<&Path>, explicit: bool, valid: bool, config: &Config) -> Option<Self> {
        let path = profile_path(path, explicit, valid, config)?;
        // A one-slot mailbox replaces older observations, rather than
        // accumulating (or applying) a queue of outdated profile changes.
        let latest = Arc::new(Mutex::new(None));
        let weak = Arc::downgrade(&latest);
        let worker = thread::Builder::new().name("editor-zone-profile".into()).spawn(move || {
            loop {
                if weak.strong_count() == 0 { break; }
                let snapshot = read_profile(&path);
                let Some(mailbox) = weak.upgrade() else { break; };
                match mailbox.lock() {
                    Ok(mut slot) => *slot = Some(snapshot),
                    Err(_) => break,
                }
                drop(mailbox);
                thread::sleep(POLL_INTERVAL);
            }
        });
        match worker {
            Ok(_) => Some(Self { latest, pending: Pending::default() }),
            Err(err) => {
                warn!(%err, "cannot start editor zone profile reader");
                None
            }
        }
    }

    pub fn poll(&mut self, config: &mut Config, safe: bool) {
        // The renderer never waits on the reader, including on contention.
        let snapshot = match self.latest.try_lock() {
            Ok(mut slot) => slot.take(),
            Err(_) => return,
        };
        if let Some(snapshot) = snapshot {
            if self.pending.observe(snapshot) {
                if let Some(Err(err)) = &self.pending.last_seen {
                    warn!(%err, "ignoring invalid editor zone profile; keeping applied layout");
                }
            }
        }
        if let Some(zones) = self.pending.take_if_safe(safe) {
            if config.snap_zones != zones {
                let count = zones.len();
                config::replace_editor_zones(config, zones);
                info!(count, "editor zone profile applied");
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{fs, os::unix::fs::symlink, sync::atomic::{AtomicU64, Ordering}};

    fn zones(name: &str) -> Zones {
        config::parse_zone_profile(&format!("version = 1\n[snap_zones]\n{name} = [0,0,7000,10000]\n")).unwrap()
    }

    #[test]
    fn only_default_valid_editor_owned_config_is_observed() {
        let path = Path::new("/home/test/.config/marshmallow/compositor.toml");
        let defaults = Config::default();
        assert_eq!(profile_path(Some(path), false, true, &defaults),
            Some(PathBuf::from("/home/test/.config/marshmallow-snap-zones.toml")));
        assert_eq!(profile_path(Some(path), true, true, &defaults), None);
        assert_eq!(profile_path(Some(path), false, false, &defaults), None);
        assert_eq!(profile_path(None, false, true, &defaults), None);
        let manual = config::parse("[snap_zones]\nmanual = [0,0,10000,10000]").unwrap();
        assert_eq!(profile_path(Some(path), false, true, &manual), None);
        let disabled = config::parse("drag_snap = false").unwrap();
        assert_eq!(profile_path(Some(path), false, true, &disabled), None);
    }

    #[test]
    fn pending_changes_wait_for_safe_boundary_and_latest_snapshot_wins() {
        let mut pending = Pending::default();
        assert!(pending.observe(Ok(zones("first"))));
        assert_eq!(pending.take_if_safe(false), None);
        assert!(pending.observe(Ok(zones("second"))));
        assert!(!pending.observe(Ok(zones("second"))));
        assert_eq!(pending.take_if_safe(false), None);
        assert_eq!(pending.take_if_safe(true), Some(zones("second")));
        assert_eq!(pending.take_if_safe(true), None);
        assert!(pending.observe(Ok(zones("third"))));
        assert!(pending.observe(Err(ConfigError::Read("bad".into()))));
        assert_eq!(pending.take_if_safe(true), None);
        assert!(pending.observe(Ok(Zones::new())));
        assert_eq!(pending.take_if_safe(true), Some(Zones::new()));
    }

    #[test]
    fn monitor_replaces_mailbox_samples_and_applies_only_at_safe_boundary() {
        let latest = Arc::new(Mutex::new(None));
        let mut monitor = Monitor { latest: latest.clone(), pending: Pending::default() };
        let mut cfg = Config::default();
        let bindings = cfg.bindings.clone();
        *latest.lock().unwrap() = Some(Ok(zones("first")));
        monitor.poll(&mut cfg, false);
        assert!(cfg.snap_zones.is_empty());
        *latest.lock().unwrap() = Some(Ok(zones("second")));
        *latest.lock().unwrap() = Some(Ok(zones("third")));
        monitor.poll(&mut cfg, true);
        assert_eq!(cfg.snap_zones, zones("third"));
        assert!(cfg.drag_snap_zones);
        assert_eq!(cfg.bindings, bindings);
        *latest.lock().unwrap() = Some(Ok(zones("fourth")));
        monitor.poll(&mut cfg, false);
        *latest.lock().unwrap() = Some(Err(ConfigError::Read("bad".into())));
        monitor.poll(&mut cfg, true);
        assert_eq!(cfg.snap_zones, zones("third"));
        *latest.lock().unwrap() = Some(Ok(Zones::new()));
        monitor.poll(&mut cfg, true);
        assert!(cfg.snap_zones.is_empty());
        assert!(!cfg.drag_snap_zones);
    }

    #[test]
    fn bounded_reader_distinguishes_missing_invalid_and_valid_profiles() {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        let root = std::env::temp_dir().join(format!("mm-zone-monitor-{}-{}", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed)));
        fs::create_dir(&root).unwrap();
        struct Cleanup(PathBuf);
        impl Drop for Cleanup { fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); } }
        let _cleanup = Cleanup(root.clone());
        let path = root.join("profile.toml");
        assert_eq!(read_profile(&path), Ok(Zones::new()));
        fs::write(&path, "version = 1\n[snap_zones]\nmain = [0,0,7000,10000]\n").unwrap();
        assert_eq!(read_profile(&path), Ok(zones("main")));
        fs::write(&path, vec![b'x'; 8193]).unwrap();
        assert!(read_profile(&path).is_err());
        fs::write(&path, "version = 2\n[snap_zones]\n").unwrap();
        assert!(read_profile(&path).is_err());
        fs::remove_file(&path).unwrap();
        let target = root.join("other.toml");
        fs::write(&target, "version = 1\n[snap_zones]\n").unwrap();
        symlink(&target, &path).unwrap();
        assert!(read_profile(&path).is_err());
        fs::remove_file(&path).unwrap();
        fs::create_dir(&path).unwrap();
        assert!(read_profile(&path).is_err());
    }
}
