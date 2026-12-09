// SPDX-License-Identifier: GPL-3.0-or-later
//! Observe only the editor's active profile, not the main TOML or saved slots.
use std::{
    collections::BTreeMap,
    path::{Path, PathBuf},
    sync::{mpsc, Arc, Mutex},
    thread,
    time::{Duration, Instant},
};

use crate::{
    config::{self, Config, ConfigError},
    wm::geometry::SnapZone,
};
use smithay::reexports::calloop::LoopSignal;
use tracing::{info, warn};

type Zones = BTreeMap<String, SnapZone>;
type Snapshot = Result<Zones, ConfigError>;
const POLL_INTERVAL: Duration = Duration::from_secs(1);

struct Observation {
    started: Instant,
    snapshot: Snapshot,
}

#[cfg(test)]
impl Observation {
    fn test_sample(snapshot: Snapshot) -> Self {
        Self {
            started: Instant::now(),
            snapshot,
        }
    }
}

pub struct Source {
    path: PathBuf,
    base_drag_snap_zones: bool,
}

impl Source {
    /// Select ownership from the parsed main config before applying any editor zones.
    pub fn for_config(path: Option<&Path>, config: &Config) -> Option<Self> {
        if !config.snap_zones.is_empty() {
            return None;
        }
        Some(Self {
            path: path?.to_path_buf(),
            base_drag_snap_zones: config.drag_snap_zones,
        })
    }

    /// Read into a candidate config. A malformed profile leaves the candidate intact.
    pub fn load(&self, config: &mut Config) -> Result<(), ConfigError> {
        let zones = config::read_zone_profile(&self.path)?;
        self.apply(config, zones);
        Ok(())
    }

    fn apply(&self, config: &mut Config, zones: Zones) {
        config.drag_snap_zones = self.base_drag_snap_zones || !zones.is_empty();
        config.snap_zones = zones;
    }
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
    latest: Arc<Mutex<Option<Observation>>>,
    pending: Pending,
    accept_after: Option<Instant>,
    // Disconnecting wakes a replaced worker without joining it on the event loop.
    _stop: mpsc::Sender<()>,
}

impl Monitor {
    #[cfg(test)]
    pub(crate) fn with_sample(text: &str) -> Self {
        Self {
            source: Source {
                path: PathBuf::from("test-profile.toml"),
                base_drag_snap_zones: false,
            },
            latest: Arc::new(Mutex::new(Some(Observation::test_sample(
                config::parse_zone_profile(text),
            )))),
            pending: Pending::default(),
            accept_after: None,
            _stop: mpsc::channel().0,
        }
    }

    pub fn initialize(path: Option<&Path>, config: &mut Config, wakeup: Option<LoopSignal>) -> Option<Self> {
        let source = Source::for_config(path, config)?;
        // Install the existing layout before opening the socket and launching clients.
        let initial_error = source.load(config).err();
        if let Some(err) = &initial_error {
            warn!(path = %source.path.display(), %err, "ignoring invalid editor zone profile; keeping main config");
        }
        if config.drag_snap {
            Self::start(source, initial_error, wakeup)
        } else {
            None
        }
    }

    /// Start a fresh mailbox after publishing the settings that selected this source.
    pub fn start(source: Source, initial_error: Option<ConfigError>, wakeup: Option<LoopSignal>) -> Option<Self> {
        let path = source.path.clone();
        // A one-slot mailbox replaces older observations, rather than
        // accumulating (or applying) a queue of outdated profile changes.
        let latest = Arc::new(Mutex::new(None));
        let weak = Arc::downgrade(&latest);
        let (stop, stopped) = mpsc::channel();
        let worker = thread::Builder::new()
            .name("editor-zone-profile".into())
            .spawn(move || loop {
                if weak.strong_count() == 0 {
                    break;
                }
                let started = Instant::now();
                let snapshot = config::read_zone_profile(&path);
                let Some(mailbox) = weak.upgrade() else {
                    break;
                };
                match mailbox.lock() {
                    Ok(mut slot) => *slot = Some(Observation { started, snapshot }),
                    Err(_) => break,
                }
                drop(mailbox);
                if let Some(wakeup) = &wakeup {
                    // Notify only after releasing the mailbox so refresh can
                    // consume it without blocking on the reader thread.
                    wakeup.wakeup();
                }
                if stopped.recv_timeout(POLL_INTERVAL) != Err(mpsc::RecvTimeoutError::Timeout) {
                    break;
                }
            });
        match worker {
            Ok(_) => Some(Self {
                source,
                latest,
                pending: Pending {
                    last_seen: initial_error.map(Err),
                    next: None,
                },
                accept_after: None,
                _stop: stop,
            }),
            Err(err) => {
                warn!(%err, "cannot start editor zone profile reader");
                None
            }
        }
    }

    pub fn discard_observations(&mut self) {
        // An in-flight read can publish after a rejected reload. Require a fresh read.
        self.accept_after = Some(Instant::now());
        self.pending = Pending::default();
    }

    /// Returns whether this poll published a different active layout.
    pub fn poll(&mut self, config: &mut Config, safe: bool) -> bool {
        // The renderer never waits on the reader, including on contention.
        let snapshot = match self.latest.try_lock() {
            Ok(mut slot) => slot.take(),
            Err(_) => return false,
        };
        if let Some(observation) = snapshot.filter(|sample| {
            self.accept_after
                .map_or(true, |boundary| sample.started > boundary)
        }) {
            if self.pending.observe(observation.snapshot) {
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
                return true;
            }
        }
        false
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
        let profile = root.0.join("marshmallow-snap-zones.toml");
        let _monitor = Monitor::initialize(Some(&profile), &mut config, None).unwrap();

        assert_eq!(config.snap_zones, zones("main"));
    }

    #[test]
    fn clearing_editor_zones_restores_the_main_config_flag() {
        let mut config = config::parse("drag_snap_zones = true").unwrap();
        let original = config.clone();
        let mut monitor =
            Monitor::with_sample("version = 1\n[snap_zones]\nmain = [0,0,7000,10000]\n");
        monitor.source = Source::for_config(Some(&monitor.source.path), &config).unwrap();

        monitor.poll(&mut config, true);
        *monitor.latest.lock().unwrap() = Some(Observation::test_sample(Ok(Zones::new())));
        monitor.poll(&mut config, true);

        assert_eq!(config, original);
    }

    #[test]
    fn a_session_needs_a_profile_path_and_no_manual_zones_to_use_the_editor() {
        let path = Some(Path::new("/home/test/.config/marshmallow-snap-zones.toml"));
        assert!(Source::for_config(path, &Config::default()).is_some());
        assert!(Source::for_config(None, &Config::default()).is_none());
        let manual = config::parse("[snap_zones]\nmanual = [0,0,10000,10000]").unwrap();
        assert!(Source::for_config(path, &manual).is_none());
    }

    #[test]
    fn disabled_drag_snap_loads_the_saved_profile_without_starting_a_worker() {
        let root = TempDir::new();
        let profile = root.0.join("marshmallow-snap-zones.toml");
        fs::write(
            &profile,
            "version = 1\n[snap_zones]\nmain = [0,0,7000,10000]\n",
        )
        .unwrap();
        let mut config = config::parse("drag_snap = false").unwrap();
        assert!(Monitor::initialize(Some(&profile), &mut config, None).is_none());
        assert!(!config.drag_snap);
        assert_eq!(config.snap_zones, zones("main"));
    }

    #[test]
    fn a_bad_profile_rejects_candidate_loading_without_mutating_it() {
        let root = TempDir::new();
        let profile = root.0.join("marshmallow-snap-zones.toml");
        let mut candidate = config::parse("workspace_window_control = true").unwrap();
        let source = Source::for_config(Some(&profile), &candidate).unwrap();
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
        let mut cfg = Config::default();
        let mut monitor =
            Monitor::with_sample("version = 1\n[snap_zones]\nfirst = [0,0,7000,10000]\n");
        let latest = monitor.latest.clone();
        let bindings = cfg.bindings.clone();
        monitor.poll(&mut cfg, false);
        assert!(cfg.snap_zones.is_empty());
        *latest.lock().unwrap() = Some(Observation::test_sample(Ok(zones("second"))));
        *latest.lock().unwrap() = Some(Observation::test_sample(Ok(zones("third"))));
        monitor.poll(&mut cfg, true);
        assert_eq!(cfg.snap_zones, zones("third"));
        assert!(cfg.drag_snap_zones);
        assert_eq!(cfg.bindings, bindings);
        *latest.lock().unwrap() = Some(Observation::test_sample(Ok(zones("fourth"))));
        monitor.poll(&mut cfg, false);
        *latest.lock().unwrap() = Some(Observation::test_sample(Err(ConfigError::Read(
            "bad".into(),
        ))));
        monitor.poll(&mut cfg, true);
        assert_eq!(cfg.snap_zones, zones("third"));
        *latest.lock().unwrap() = Some(Observation::test_sample(Ok(Zones::new())));
        monitor.poll(&mut cfg, true);
        assert!(cfg.snap_zones.is_empty());
        assert!(!cfg.drag_snap_zones);
    }

    #[test]
    fn worker_reads_an_atomic_profile_replacement_after_startup() {
        let root = TempDir::new();
        let profile = root.0.join("marshmallow-snap-zones.toml");
        let mut config = Config::default();
        let mut monitor = Monitor::initialize(Some(&profile), &mut config, None).unwrap();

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

    #[test]
    fn published_profile_wakes_the_event_loop_without_periodic_polling() {
        use smithay::reexports::calloop::{timer::{TimeoutAction, Timer}, EventLoop};

        let root = TempDir::new();
        let profile = root.0.join("marshmallow-snap-zones.toml");
        fs::write(&profile, "version = 1\n[snap_zones]\nmain = [0,0,7000,10000]\n").unwrap();
        let mut config = Config::default();
        let source = Source::for_config(Some(&profile), &config).unwrap();
        let mut event_loop = EventLoop::<bool>::try_new().unwrap();
        let mut monitor = Monitor::start(source, None, Some(event_loop.get_signal())).unwrap();
        // Establish that the real worker has published before measuring its
        // wakeup, independent of how quickly the file system completes the read.
        let deadline = Instant::now() + Duration::from_secs(5);
        while monitor.latest.lock().unwrap().is_none() {
            assert!(Instant::now() < deadline, "profile read did not complete");
            thread::sleep(Duration::from_millis(1));
        }
        event_loop.handle().insert_source(Timer::from_duration(Duration::from_millis(250)), |_, _, expired| {
            *expired = true;
            TimeoutAction::Drop
        }).unwrap();
        let mut expired = false;
        event_loop.dispatch(None, &mut expired).unwrap();
        assert!(!expired, "profile publication did not wake the sleeping compositor");
        assert!(monitor.poll(&mut config, true));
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
        assert_eq!(config::read_zone_profile(&path), Ok(Zones::new()));
        fs::write(
            &path,
            "version = 1\n[snap_zones]\nmain = [0,0,7000,10000]\n",
        )
        .unwrap();
        assert_eq!(config::read_zone_profile(&path), Ok(zones("main")));
        fs::write(&path, vec![b'x'; 8193]).unwrap();
        assert!(config::read_zone_profile(&path).is_err());
        fs::write(&path, "version = 2\n[snap_zones]\n").unwrap();
        assert!(config::read_zone_profile(&path).is_err());
        fs::remove_file(&path).unwrap();
        let target = root.0.join("other.toml");
        fs::write(&target, "version = 1\n[snap_zones]\n").unwrap();
        symlink(&target, &path).unwrap();
        assert!(config::read_zone_profile(&path).is_err());
        fs::remove_file(&path).unwrap();
        fs::create_dir(&path).unwrap();
        assert!(config::read_zone_profile(&path).is_err());
    }
}
