// SPDX-License-Identifier: GPL-3.0-or-later
//! Cross-backend recording lease. Python portal_record uses the same Linux
//! flock contract; do not unlink the lock file, even on normal shutdown.
use std::{
    fs::{self, File},
    io,
    os::unix::fs::MetadataExt,
    path::{Path, PathBuf},
};
use rustix::fs::{flock, open, openat, statat, AtFlags, FlockOperation, Mode, OFlags};

const NAME: &str = "marshmallow-record.lock";

pub struct RecordingLease {
    // Open file description owns the advisory lock until its last owner exits.
    _file: File,
}

impl RecordingLease {
    pub fn acquire() -> io::Result<Self> {
        let runtime = std::env::var_os("XDG_RUNTIME_DIR").map(PathBuf::from)
            .ok_or_else(|| io::Error::other("private runtime directory required"))?;
        Self::acquire_in(&runtime)
    }

    fn acquire_in(runtime: &Path) -> io::Result<Self> {
        if !runtime.is_absolute() {
            return Err(io::Error::other("private runtime directory required"));
        }
        let uid = fs::metadata("/proc/self")?.uid();
        let directory = File::from(open(runtime,
            OFlags::RDONLY | OFlags::DIRECTORY | OFlags::NOFOLLOW | OFlags::CLOEXEC,
            Mode::empty())?);
        let info = directory.metadata()?;
        if info.uid() != uid || info.mode() & 0o077 != 0 {
            return Err(io::Error::other("private runtime directory required"));
        }
        let file = File::from(openat(&directory, NAME,
            OFlags::RDWR | OFlags::CREATE | OFlags::NOFOLLOW | OFlags::NONBLOCK | OFlags::CLOEXEC,
            Mode::RUSR | Mode::WUSR)?);
        let info = file.metadata()?;
        if !info.is_file() || info.uid() != uid || info.nlink() != 1 || info.mode() & 0o077 != 0 {
            return Err(io::Error::other("invalid recording lease"));
        }
        flock(&file, FlockOperation::NonBlockingLockExclusive)?;
        // Recheck the directory entry after taking the lock. Never trust an
        // alias or a replacement inode as the shared coordination point.
        let current = statat(&directory, NAME, AtFlags::SYMLINK_NOFOLLOW)?;
        if current.st_dev as u64 != info.dev() || current.st_ino as u64 != info.ino()
            || file.metadata()?.nlink() != 1 {
            return Err(io::Error::other("recording lease changed"));
        }
        Ok(Self { _file: file })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{os::unix::fs::{symlink, PermissionsExt}, process::Command, sync::Arc};

    struct Runtime(PathBuf);
    impl Runtime {
        fn new() -> Self {
            let path = std::env::temp_dir().join(format!("mm-record-lease-{}", crate::render::capture_id()));
            fs::create_dir(&path).unwrap();
            fs::set_permissions(&path, fs::Permissions::from_mode(0o700)).unwrap();
            Self(path)
        }
    }
    impl Drop for Runtime {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn shared_lease_survives_until_last_owner_and_releases_without_unlinking() {
        let runtime = Runtime::new();
        let lease = Arc::new(RecordingLease::acquire_in(&runtime.0).unwrap());
        let worker = lease.clone();
        let lock = runtime.0.join(NAME);
        let inode = fs::metadata(&lock).unwrap().ino();
        assert!(RecordingLease::acquire_in(&runtime.0).is_err());
        drop(lease);
        assert!(RecordingLease::acquire_in(&runtime.0).is_err());
        drop(worker);
        // Parallel tests can fork while the lease is open. CLOEXEC closes
        // that inherited descriptor at exec, so allow the child to reach it
        // before asserting that the final open-file-description owner is gone.
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(2);
        let _next = loop {
            match RecordingLease::acquire_in(&runtime.0) {
                Ok(lease) => break lease,
                Err(err) if err.kind() == io::ErrorKind::WouldBlock
                    && std::time::Instant::now() < deadline => {
                        std::thread::sleep(std::time::Duration::from_millis(1));
                    }
                Err(err) => panic!("recording lease was not released: {err}"),
            }
        };
        assert_eq!(fs::metadata(&lock).unwrap().ino(), inode);
    }

    #[test]
    fn python_portal_flock_is_excluded_by_rust_lease() {
        let runtime = Runtime::new();
        let lease = RecordingLease::acquire_in(&runtime.0).unwrap();
        let path = runtime.0.join(NAME);
        // Same fcntl.flock call as companion-shell/portal_record.py.
        let attempt = || Command::new("python3").args(["-c",
            "import fcntl,sys\nwith open(sys.argv[1], 'r+b') as f:\n try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)\n except BlockingIOError: sys.exit(73)"
        ]).arg(&path).status().unwrap().code();
        assert_eq!(attempt(), Some(73));
        drop(lease);
        assert_eq!(attempt(), Some(0));
    }

    #[test]
    fn unsafe_runtime_and_lock_files_are_rejected() {
        let runtime = Runtime::new();
        let path = runtime.0.join(NAME);
        fs::set_permissions(&runtime.0, fs::Permissions::from_mode(0o755)).unwrap();
        assert!(RecordingLease::acquire_in(&runtime.0).is_err());
        fs::set_permissions(&runtime.0, fs::Permissions::from_mode(0o700)).unwrap();
        symlink("/dev/null", &path).unwrap();
        assert!(RecordingLease::acquire_in(&runtime.0).is_err());
        assert!(fs::symlink_metadata(&path).unwrap().file_type().is_symlink());
        fs::remove_file(&path).unwrap();
        fs::write(&path, b"existing").unwrap();
        fs::set_permissions(&path, fs::Permissions::from_mode(0o666)).unwrap();
        assert!(RecordingLease::acquire_in(&runtime.0).is_err());
        fs::set_permissions(&path, fs::Permissions::from_mode(0o600)).unwrap();
        fs::hard_link(&path, runtime.0.join("alias")).unwrap();
        assert!(RecordingLease::acquire_in(&runtime.0).is_err());
        assert_eq!(fs::read(&path).unwrap(), b"existing");
    }
}
