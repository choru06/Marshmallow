// SPDX-License-Identifier: MIT
//! Test-only helpers shared by the unit tests and, through `#[path]`, by the
//! integration tests in `tests/`.
use std::{
    io::Write,
    path::Path,
    process::{Command, Stdio},
};

/// Write `contents` to `path` as an executable (mode 0700) script.
///
/// Tests run as threads of one process, and any thread may fork at any time.
/// A child forked while this process holds a writable descriptor to the
/// script keeps that descriptor until its own `exec`, and the kernel refuses
/// to execute a file that is open for writing (`ETXTBSY`). A short-lived
/// `sh` writes the file instead, and it has exited before this returns, so
/// no descriptor that can write the script ever exists in the test process.
pub fn write_script(path: &Path, contents: &str) {
    let mut writer = Command::new("/bin/sh")
        .args(["-c", "cat > \"$1\" && chmod 700 \"$1\"", "sh"])
        .arg(path)
        .env("PATH", "/usr/bin:/bin")
        .stdin(Stdio::piped())
        .spawn()
        .expect("start the script writer");
    let mut input = writer.stdin.take().expect("the script writer's stdin");
    input
        .write_all(contents.as_bytes())
        .expect("send the script");
    drop(input);
    let status = writer.wait().expect("wait for the script writer");
    assert!(
        status.success(),
        "could not write {}: {status}",
        path.display()
    );
}
