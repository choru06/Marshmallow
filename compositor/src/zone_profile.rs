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

use crate::{
    config::{self, Config, ConfigError},
    wm::geometry::SnapZone,
};
use tracing::{info, warn};

type Zones = BTreeMap<String, SnapZone>;
type Snapshot = Result<Zones, ConfigError>;
const MAX_BYTES: u64 = 8192;
const POLL_INTERVAL: Duration = Duration::from_secs(1);

pub struct Source {
    path: PathBuf,
    base_drag_snap_zones: bool,
}

impl Source {
    /// Select ownership from the parsed main config before applying any editor zones.
    pub fn for_config(path: Option<&Path>, explicit: bool, config: &Config) -> Option<Self> {
        if explicit || !config.snap_zones.is_empty() || !config.drag_snap {
            return None;
        }
        Some(Self {
            path: path?
                .parent()?
                .parent()?
                .join("marshmallow-snap-zones.toml"),
            base_drag_snap_zones: config.drag_snap_zones,
        })
    }

    /// Read into a candidate config. A malformed profile leaves the candidate intact.
    pub fn load(&self, config: &mut Config) -> Result<(), ConfigError> {
        let zones = read_profile(&self.path)?;
        self.apply(config, zones);
        Ok(())
    }

    fn apply(&self, config: &mut Config, zones: Zones) {
        config.drag_snap_zones = self.base_drag_snap_zones || !zones.is_empty();
        config.snap_zones = zones;
    }
}

fn read_profile(path: &Path) -> Snapshot {
    // Opening a FIFO must not block; a symlink is never a profile. Check
    // the opened descriptor rather than racing a pre-open metadata check.
    let file = match OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
    {
        Ok(file) => file,
        Err(err) if err.kind() == io::ErrorKind::NotFound => return Ok(Zones::new()),
        Err(err) => return Err(ConfigError::Read(err.to_string())),
    };
    let meta = file
        .metadata()
        .map_err(|err| ConfigError::Read(err.to_string()))?;
    if !meta.is_file() || meta.len() > MAX_BYTES {
        return Err(ConfigError::Read(
            "non-regular or oversized editor profile".into(),
        ));
    }
    let mut text = String::new();
    file.take(MAX_BYTES + 1)
        .read_to_string(&mut text)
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
        if safe {
            self.next.take()
        } else {
            None
        }
    }
}

pub struct Monitor {
    source: Source,
    latest: Arc<Mutex<Option<Snapshot>>>,
    pending: Pending,
}

impl Monitor {
    pub fn initialize(path: Option<&Path>, explicit: bool, config: &mut Config) -> Option<Self> {
        let source = Source::for_config(path, explicit, config)?;
        // Install the existing layout before opening the socket and launching clients.
        let initial_error = source.load(config).err();
        if let Some(err) = &initial_error {
            warn!(path = %source.path.display(), %err, "ignoring invalid editor zone profile; keeping main config");
        }
        Self::start(source, initial_error)
    }

    /// Start a fresh mailbox after publishing the settings that selected this source.
    pub fn start(source: Source, initial_error: Option<ConfigError>) -> Option<Self> {
        let path = source.path.clone();
        // A one-slot mailbox replaces older observations, rather than
        // accumulating (or applying) a queue of outdated profile changes.
        let latest = Arc::new(Mutex::new(None));
        let weak = Arc::downgrade(&latest);
        let worker = thread::Builder::new()
            .name("editor-zone-profile".into())
            .spawn(move || loop {
                if weak.strong_count() == 0 {
                    break;
                }
                let snapshot = read_profile(&path);
                let Some(mailbox) = weak.upgrade() else {
                    break;
                };
                match mailbox.lock() {
                    Ok(mut slot) => *slot = Some(snapshot),
                    Err(_) => break,
                }
                drop(mailbox);
                thread::sleep(POLL_INTERVAL);
            });
        match worker {
            Ok(_) => Some(Self {
                source,
                latest,
                pending: Pending {
                    last_seen: initial_error.map(Err),
                    next: None,
                },
            }),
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
                    warn!(path = %self.source.path.display(), %err, "ignoring invalid editor zone profile; keeping applied layout");
                }
            }
        }
        if let Some(zones) = self.pending.take_if_safe(safe) {
            if config.snap_zones != zones {
                let count = zones.len();
                self.source.apply(config, zones);
                info!(count, "editor zone profile applied");
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        fs,
        os::unix::fs::symlink,
        sync::atomic::{AtomicU64, Ordering},
    };

    fn zones(name: &str) -> Zones {
        config::parse_zone_profile(&format!(
            "version = 1\n[snap_zones]\n{name} = [0,0,7000,10000]\n"
        ))
        .unwrap()
    }

    #[test]
    fn saved_profile_is_applied_before_dispatching_the_first_event() {
        let root = TempDir::new();
        let path = root.0.join("marshmallow/compositor.toml");
        fs::write(
            root.0.join("marshmallow-snap-zones.toml"),
            "version = 1\n[snap_zones]\nmain = [0,0,7000,10000]\n",
        )
        .unwrap();

        let mut config = config::load(&path).unwrap();
        let _monitor = Monitor::initialize(Some(&path), false, &mut config).unwrap();

        assert_eq!(config.snap_zones, zones("main"));
    }

    #[test]
    fn clearing_editor_zones_restores_the_main_config_flag() {
        let mut config = config::parse("drag_snap_zones = true").unwrap();
        let original = config.clone();
        let latest = Arc::new(Mutex::new(Some(Ok(zones("main")))));
        let mut monitor = Monitor {
            source: test_source(&config),
            latest: latest.clone(),
            pending: Pending::default(),
        };

        monitor.poll(&mut config, true);
        *latest.lock().unwrap() = Some(Ok(Zones::new()));
        monitor.poll(&mut config, true);

        assert_eq!(config, original);
    }

    const MAIN_CONFIG: &str = "/home/test/.config/marshmallow/compositor.toml";

    fn test_source(config: &Config) -> Source {
        Source::for_config(Some(Path::new(MAIN_CONFIG)), false, config).unwrap()
    }

    #[test]
    fn only_default_valid_editor_owned_config_is_observed() {
        let path = Some(Path::new(MAIN_CONFIG));
        let defaults = Config::default();
        assert_eq!(
            test_source(&defaults).path,
            Path::new("/home/test/.config/marshmallow-snap-zones.toml")
        );
        assert!(Source::for_config(path, true, &defaults).is_none());
        assert!(Source::for_config(None, false, &defaults).is_none());
        let manual = config::parse("[snap_zones]\nmanual = [0,0,10000,10000]").unwrap();
        assert!(Source::for_config(path, false, &manual).is_none());
        let disabled = config::parse("drag_snap = false").unwrap();
        assert!(Source::for_config(path, false, &disabled).is_none());
    }

    #[test]
    fn a_bad_profile_rejects_candidate_loading_without_mutating_it() {
        let root = TempDir::new();
        let main = root.0.join("marshmallow/compositor.toml");
        let mut candidate = config::parse("workspace_window_control = true").unwrap();
        let source = Source::for_config(Some(&main), false, &candidate).unwrap();
        let before = candidate.clone();
        fs::write(&source.path, "version = 2\n[snap_zones]\n").unwrap();

        assert!(source.load(&mut candidate).is_err());
        assert_eq!(candidate, before);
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
        let mut cfg = Config::default();
        let mut monitor = Monitor {
            source: test_source(&cfg),
            latest: latest.clone(),
            pending: Pending::default(),
        };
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
    fn worker_reads_an_atomic_profile_replacement_after_startup() {
        let root = TempDir::new();
        let main = root.0.join("marshmallow/compositor.toml");
        let mut config = Config::default();
        let mut monitor = Monitor::initialize(Some(&main), false, &mut config).unwrap();

        let temporary = root.0.join(".snap-zones-test");
        fs::write(
            &temporary,
            "version = 1\n[snap_zones]\nmain = [0,0,7000,10000]\n",
        )
        .unwrap();
        fs::rename(temporary, &monitor.source.path).unwrap();

        let deadline = std::time::Instant::now() + Duration::from_secs(5);
        // Wait for a real worker sample while keeping the apply boundary closed.
        while monitor.pending.next.is_none() {
            monitor.poll(&mut config, false);
            assert!(
                std::time::Instant::now() < deadline,
                "worker did not see the replacement"
            );
            thread::sleep(Duration::from_millis(10));
        }
        assert!(config.snap_zones.is_empty());
        monitor.poll(&mut config, true);
        // A worker may briefly hold the mailbox when the boundary first opens.
        while config.snap_zones.is_empty() {
            assert!(
                std::time::Instant::now() < deadline,
                "pending zones were not applied"
            );
            monitor.poll(&mut config, true);
            thread::sleep(Duration::from_millis(10));
        }
        assert_eq!(config.snap_zones, zones("main"));
    }

    struct TempDir(PathBuf);

    impl TempDir {
        fn new() -> Self {
            static NEXT: AtomicU64 = AtomicU64::new(0);
            let path = std::env::temp_dir().join(format!(
                "mm-zone-monitor-{}-{}",
                std::process::id(),
                NEXT.fetch_add(1, Ordering::Relaxed)
            ));
            fs::create_dir(&path).unwrap();
            Self(path)
        }
    }

    impl Drop for TempDir {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn bounded_reader_distinguishes_missing_invalid_and_valid_profiles() {
        let root = TempDir::new();
        let path = root.0.join("profile.toml");
        assert_eq!(read_profile(&path), Ok(Zones::new()));
        fs::write(
            &path,
            "version = 1\n[snap_zones]\nmain = [0,0,7000,10000]\n",
        )
        .unwrap();
        assert_eq!(read_profile(&path), Ok(zones("main")));
        fs::write(&path, vec![b'x'; 8193]).unwrap();
        assert!(read_profile(&path).is_err());
        fs::write(&path, "version = 2\n[snap_zones]\n").unwrap();
        assert!(read_profile(&path).is_err());
        fs::remove_file(&path).unwrap();
        let target = root.0.join("other.toml");
        fs::write(&target, "version = 1\n[snap_zones]\n").unwrap();
        symlink(&target, &path).unwrap();
        assert!(read_profile(&path).is_err());
        fs::remove_file(&path).unwrap();
        fs::create_dir(&path).unwrap();
        assert!(read_profile(&path).is_err());
    }
}
