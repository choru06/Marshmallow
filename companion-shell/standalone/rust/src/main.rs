// SPDX-License-Identifier: MIT
mod services;
mod bt_pairing;
mod auto_lock;
mod output_control;
mod capture;
mod clipboard;
mod compositor_probe;
mod idle;
mod kimpanel;
mod session_lifecycle;
mod native_sleep_guard;
mod auto_rotate;
mod output_power;
mod shell_bus;
mod audio_spectrum;
mod window_actions;
mod record_output;
#[cfg(test)]
mod test_support;

use marshmallow_daemon::{detect_backend, error_record, hyprland_path, stream, HyprlandBackend, WindowBackend, niri::NiriBackend, wayfire::WayfireBackend, kwin::KwinBackend, labwc::LabwcBackend, marshmallow::MarshmallowBackend, ext_toplevel::ExtToplevelBackend};
use serde_json::Value;
use std::{env, io::{self, BufRead, Read, Write}, path::{Path, PathBuf}, process::ExitCode, sync::{Arc, atomic::{AtomicU32, Ordering}}, thread, time::{Duration, Instant}};

use record_output::{encode_record, RecordBuffer};
#[cfg(test)]
use record_output::MAX_RECORD_BYTES;
fn emit_encoded(bytes: &[u8]) -> io::Result<()> {
    let mut output = io::stdout().lock();
    output.write_all(bytes)?;
    output.write_all(b"\n")?;
    output.flush()
}
fn emit(value: &Value) -> io::Result<()> { emit_encoded(&encode_record(value)?) }

const RETRY_MIN: Duration = Duration::from_millis(250);
const RETRY_MAX: Duration = Duration::from_secs(8);
const STABLE_CONNECTION: Duration = Duration::from_secs(30);

fn reconnect_delays(previous: Duration, stable: bool) -> (Duration, Duration) {
    let wait = if stable { RETRY_MIN } else { previous.clamp(RETRY_MIN, RETRY_MAX) };
    (wait, (wait * 2).min(RETRY_MAX))
}

fn run() -> io::Result<u8> {
    let args:Vec<String>=env::args().skip(1).collect();
    // First: `--gui-confirm` forks, which is only sound before any thread exists.
    if args.first().is_some_and(|arg| arg == "--outputctl") {
        return output_control::run(&args[1..]);
    }
    // Also first: `open` forks to hand the opener to its own session.
    if args.first().is_some_and(|arg| arg == "--capture") {
        return capture::run(&args[1..]);
    }
    // Runs for every copy while recording, so nothing else is set up first.
    if args.first().is_some_and(|arg| arg == "--clipboard-event") {
        return if args.len() == 1 { clipboard::run_event(emit) } else { Ok(2) };
    }
    if args.first().is_some_and(|arg| arg == "--clipboard-watch") {
        return if args.len() == 2 { clipboard::run_watch(&args[1], emit) } else { Ok(2) };
    }
    if args.first().is_some_and(|arg| arg == "--device-status") {
        return services::run_status(&args[1..], emit);
    }
    if args.first().is_some_and(|arg| arg == "--helper") {
        // Closing the panel kills this process. These requests are several
        // UDisks calls: never stop between an unmount and its lock.
        if matches!(args.get(1).map(String::as_str),
            Some("unlock-external-storage" | "unmount-external-storage" | "lock-external-storage")) {
            if let Some(code) = output_control::detach() { return Ok(code); }
        }
        return services::run_helper(&args[1..], emit);
    }
    if args.first().is_some_and(|arg| arg == "--lock-capability") {
        return if args.len() == 1 { compositor_probe::run_lock(emit) } else { Ok(2) };
    }
    if args.first().is_some_and(|arg| arg == "--kimpanel") {
        return if args.len() == 1 { kimpanel::run(emit) } else { Ok(2) };
    }
    if args.first().is_some_and(|arg| arg == "--blur-watch") {
        return if args.len() == 1 { compositor_probe::run_blur() } else { Ok(2) };
    }
    if args.first().is_some_and(|arg| arg == "--audio-spectrum") {
        return audio_spectrum::run().map(|()| 0);
    }
    if args.first().is_some_and(|arg| arg == "--shell-bus") {
        return if args.len() == 2 { shell_bus::run(&args[1]) } else { Ok(2) };
    }
    if args.first().is_some_and(|arg|arg=="--idle-inhibit"){
        return if args.len()==2{idle::run(&args[1],emit)}else{Ok(2)};
    }
    if args.first().is_some_and(|arg| arg == "--virtual-keyboard") {
        return if args.len() == 1 { marshmallow_daemon::virtual_keyboard::run(emit) } else { Ok(2) };
    }
    if args.first().is_some_and(|arg| arg == "--auto-lock") {
        return auto_lock::run(&args[1..], emit);
    }
    if args.first().is_some_and(|arg| arg == "--native-sleep-guard") {
        return if args.len() == 1 { native_sleep_guard::run(emit) } else { Ok(2) };
    }
    if args.first().is_some_and(|arg| arg == "--auto-rotate") {
        return auto_rotate::run(&args[1..], emit);
    }
    if args.first().is_some_and(|arg| arg == "--output-power") {
        return output_power::run(&args[1..], emit);
    }
    if args.first().is_some_and(|arg| arg == "--session-watch") {
        return if args.len() == 1 { session_lifecycle::run(emit) } else { Ok(2) };
    }
    let env_value = |key: &str| env::var(key).unwrap_or_default();
    let name = match detect_backend(env_value) {
        Ok(name) => name,
        Err(_) => {
            emit(&error_record("unknown", "invalid-override"))?;
            return Ok(2);
        }
    };
    let backend: Arc<dyn WindowBackend> = match name {
        "hyprland" => match hyprland_path(Path::new(&env_value("XDG_RUNTIME_DIR")), &env_value("HYPRLAND_INSTANCE_SIGNATURE")) {
            Ok(path) => Arc::new(HyprlandBackend::new(path)),
            Err(_) => { emit(&error_record(name,"invalid-session-or-response"))?; return Ok(2); }
        },
        "niri" => match NiriBackend::new(PathBuf::from(env_value("NIRI_SOCKET"))) {
            Ok(backend) => Arc::new(backend),
            Err(_) => { emit(&error_record(name,"invalid-session-or-response"))?; return Ok(2); }
        },
        "wayfire" => match WayfireBackend::new(PathBuf::from(env_value("WAYFIRE_SOCKET"))) {
            Ok(backend) => Arc::new(backend),
            Err(_) => { emit(&error_record(name,"invalid-session-or-response"))?; return Ok(2); }
        },
        "kwin" => Arc::new(KwinBackend::new()),
        "labwc" => Arc::new(LabwcBackend::new()),
        "marshmallow" => Arc::new(MarshmallowBackend::new()),
        "ext-toplevel" => Arc::new(ExtToplevelBackend::new()),
        _ => { emit(&error_record(name,"adapter-unimplemented"))?; return Ok(2); }
    };
    if env::args().any(|arg| arg == "--probe") {
        // Keep the event subscription alive while taking the initial snapshot.
        // Report capabilities and counts only; never print app titles in diagnostics.
        let result = backend.subscribe().and_then(|_events| backend.snapshot());
        match result {
            Ok(v) => {
                emit(&serde_json::json!({"version":1,"kind":"probe","backend":name,"ok":true,
                    "capabilities":v["capabilities"],"windowCount":v["windows"].as_array().map(Vec::len),
                    "outputCount":v["outputs"].as_array().map(Vec::len)}))?;
                return Ok(0);
            }
            Err(error) => {
                let code=match error.kind(){
                    io::ErrorKind::PermissionDenied=>"window-protocol-unavailable",
                    io::ErrorKind::InvalidData=>"invalid-session-or-response",
                    _=>"disconnected"
                };
                emit(&serde_json::json!({"version":1,"kind":"probe","backend":name,"ok":false,"error":code}))?;
                return Ok(1);
            }
        }
    }
    let (radio_sender,radio_receiver)=services::radio_channel();
    let devices=env::args().any(|arg|arg=="--devices");
    // Retain one sender so a read-only --devices process can keep subscribing.
    let radio_client=radio_sender.clone();
    // Pairing prompts must reach the worker while Pair() is in flight, so it
    // has its own queue and thread instead of sharing the radio request slot.
    let (pairing_client,pairing_receiver)=tokio::sync::mpsc::channel(8);
    let active_epoch = Arc::new(AtomicU32::new(0));
    if env::args().any(|arg| arg == "--interactive") {
        // Never let a compositor roundtrip block the only stdin reader.
        let window_actions = window_actions::WindowActions::start(
            Arc::clone(&backend), Arc::clone(&active_epoch), emit)?;
        thread::spawn(move || {
            let mut input = io::stdin().lock();
            loop {
                let mut line = Vec::new();
                match (&mut input).take(65537).read_until(b'\n', &mut line) {
                    Ok(0) | Err(_) => std::process::exit(0),
                    Ok(n) if n > 65536 || !line.ends_with(b"\n") => std::process::exit(2),
                    Ok(_) => (),
                }
                let parsed = serde_json::from_slice::<Value>(&line);
                // A Wi-Fi join line carries a passphrase: keep no raw copy.
                line.iter_mut().for_each(|byte| *byte = 0);
                let reply = match parsed {
                    Ok(request) if request["kind"]==bt_pairing::ACTION => {
                        match bt_pairing::PairingRequest::parse(&request){
                            Some(req) if devices=>{
                                match pairing_client.try_send(req){
                                    Ok(())=>continue,
                                    Err(error)=>error.into_inner().reply("busy")
                                }
                            }
                            Some(req)=>req.reply("unavailable"),
                            None=>bt_pairing::invalid(&request)
                        }
                    }
                    Ok(request) if request["kind"]=="device-action" => {
                        match services::RadioRequest::parse(&request){
                            Some(req) if devices=>{
                                match radio_client.try_send(req){
                                    Ok(())=>continue,
                                    Err(error)=>error.into_inner().reply(false,"unavailable",None)
                                }
                            }
                            Some(req)=>req.reply(false,"unavailable",None),
                            None=>services::invalid_radio(&request)
                        }
                    }
                    Ok(request) => match window_actions.submit(request) {
                        Ok(()) => continue,
                        Err(reply) => reply,
                    },
                    Err(_) => serde_json::json!({"version":1,"backend":name,"kind":"action","ok":false,"requestId":null,"error":"invalid-action","completed":0}),
                };
                if emit(&reply).is_err() { std::process::exit(0); }
            }
        });
    }
    if devices {
        thread::spawn(move || services::run(emit,radio_receiver));
        thread::spawn(move || bt_pairing::run(emit,pairing_receiver));
        if env_value("MARSHMALLOW_STANDALONE") == "1" {
            // Independent from compositor events: no extra process or stdin
            // reader. The worker stops when the pinned logind identity changes.
            thread::spawn(|| { let _ = session_lifecycle::observe(emit); });
        }
    }
    if env::args().any(|arg|arg=="--displays") {
        thread::spawn(|| {
            let mut delay=RETRY_MIN;
            loop {
                let mut first_publish=None;
                let mut broken=false;
                let _=marshmallow_daemon::stream_displays(|record| {
                    let result=emit(record);
                    broken=result.is_err();
                    if result.is_ok() && record["ok"]==true && first_publish.is_none(){first_publish=Some(Instant::now());}
                    result
                });
                if broken || emit(&serde_json::json!({"version":1,"kind":"display","ok":false,"displays":[]})).is_err(){return;}
                let (wait,next)=reconnect_delays(delay,first_publish.is_some_and(|start|start.elapsed()>=STABLE_CONNECTION));
                thread::sleep(wait);
                delay=next;
            }
        });
    }
    let mut delay = RETRY_MIN;
    let mut epoch = 0u32;
    loop {
        epoch = epoch.checked_add(1).filter(|n| *n <= 2_147_483_647)
            .ok_or_else(|| io::Error::other("session epoch exhausted"))?;
        let mut first_publish = None;
        let mut output_failed = false;
        let mut buffer = RecordBuffer::new();
        let result = stream(backend.as_ref(), |value| {
            let bytes = buffer.encode_window(value, epoch)?;
            active_epoch.store(epoch, Ordering::SeqCst);
            let result = emit_encoded(bytes);
            buffer.release_large();
            output_failed = result.is_err();
            if result.is_ok() && first_publish.is_none() { first_publish = Some(Instant::now()); }
            result
        });
        active_epoch.store(0, Ordering::SeqCst);
        if output_failed {
            return result.map(|_| 0);
        }
        let code = match result {
            Err(error) if error.kind() == io::ErrorKind::PermissionDenied => "window-protocol-unavailable",
            Err(error) if error.kind() == io::ErrorKind::InvalidData => "invalid-session-or-response",
            _ => "disconnected",
        };
        let mut record = error_record(name, code);
        record["sessionEpoch"] = serde_json::json!(epoch);
        emit(&record)?;
        // A connection that publishes once then immediately drops is not
        // healthy. Only a sustained connection resets the retry budget.
        let stable = first_publish.is_some_and(|start| start.elapsed() >= STABLE_CONNECTION);
        let (wait, next) = reconnect_delays(delay, stable);
        thread::sleep(wait);
        delay = next;
    }
}

fn main() -> ExitCode {
    match run() {
        Ok(code) => ExitCode::from(code),
        Err(e) if e.kind() == io::ErrorKind::BrokenPipe => ExitCode::SUCCESS,
        Err(_) => ExitCode::FAILURE,
    }
}

#[cfg(test)]
mod reconnect_tests {
    use super::*;
    #[test]
    fn bounded_records_reject_excess_before_stdout() {
        let good=serde_json::json!({"ok":true});
        assert_eq!(encode_record(&good).unwrap(),br#"{"ok":true}"#);
        let huge=serde_json::json!({"title":"한".repeat(MAX_RECORD_BYTES / 3 + 1)});
        assert_eq!(encode_record(&huge).unwrap_err().kind(),io::ErrorKind::InvalidData);
    }
    #[test]
    fn flapping_connections_back_off_until_sustained_recovery() {
        let mut delay = RETRY_MIN;
        for millis in [250,500,1000,2000,4000,8000,8000] {
            let (wait,next) = reconnect_delays(delay,false);
            assert_eq!(wait,Duration::from_millis(millis));
            delay = next;
        }
        assert_eq!(reconnect_delays(delay,true),(RETRY_MIN,RETRY_MIN*2));
    }
}
