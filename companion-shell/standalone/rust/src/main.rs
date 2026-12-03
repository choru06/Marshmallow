// SPDX-License-Identifier: MIT
use marshmallow_daemon::{detect_backend, error_record, hyprland_path, stream, HyprlandBackend};
use serde_json::Value;
use std::{env, io::{self, Write}, path::Path, process::ExitCode, thread, time::Duration};

fn emit(value: &Value) -> io::Result<()> {
    let mut output = io::stdout().lock();
    serde_json::to_writer(&mut output, value).map_err(io::Error::other)?;
    output.write_all(b"\n")?;
    output.flush()
}

fn run() -> io::Result<u8> {
    let env_value = |key: &str| env::var(key).unwrap_or_default();
    let name = match detect_backend(env_value) {
        Ok(name) => name,
        Err(_) => {
            emit(&error_record("unknown", "invalid-override"))?;
            return Ok(2);
        }
    };
    if name != "hyprland" {
        emit(&error_record(name, "adapter-unimplemented"))?;
        return Ok(2);
    }
    let path = match hyprland_path(Path::new(&env_value("XDG_RUNTIME_DIR")), &env_value("HYPRLAND_INSTANCE_SIGNATURE")) {
        Ok(path) => path,
        Err(_) => {
            emit(&error_record(name, "invalid-session-or-response"))?;
            return Ok(2);
        }
    };
    let backend = HyprlandBackend::new(path);
    let mut delay = Duration::from_millis(250);
    loop {
        let mut published = false;
        let mut output_failed = false;
        let result = stream(&backend, |value| {
            let result = emit(value);
            output_failed = result.is_err();
            published = result.is_ok();
            result
        });
        if output_failed {
            return result.map(|_| 0);
        }
        let code = match result {
            Err(error) if error.kind() == io::ErrorKind::InvalidData => "invalid-session-or-response",
            _ => "disconnected",
        };
        emit(&error_record(name, code))?;
        if published { delay = Duration::from_millis(250); }
        thread::sleep(delay);
        delay = (delay * 2).min(Duration::from_secs(8));
    }
}

fn main() -> ExitCode {
    match run() {
        Ok(code) => ExitCode::from(code),
        Err(e) if e.kind() == io::ErrorKind::BrokenPipe => ExitCode::SUCCESS,
        Err(_) => ExitCode::FAILURE,
    }
}
