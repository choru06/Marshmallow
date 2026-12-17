// SPDX-License-Identifier: GPL-3.0-or-later
//! Compiled into one disposable CPU-headless test copy only. No CLI, input
//! service, virtual pointer protocol or device is added to the compositor.
use crate::{backend::headless, shell::title_and_app_id, State};
use smithay::{
    backend::input::ButtonState,
    desktop::{layer_map_for_output, Window, WindowSurfaceType},
    reexports::calloop::timer::{TimeoutAction, Timer},
    utils::{Logical, Point},
};
use std::{env, fs, os::unix::fs::MetadataExt, path::Path, time::Duration};

const WORK: &str = env!("MM_PANEL_TEST_WORK");
const BTN_LEFT: u32 = 0x110;

pub fn guard() {
    let uid = rustix::process::getuid();
    assert!(!uid.is_root() && uid == rustix::process::geteuid());
    let work = Path::new(WORK);
    assert_eq!(work.parent(), Some(Path::new("/tmp")));
    assert!(WORK.starts_with("/tmp/mm-rec-"));
    assert_eq!(env::current_dir().unwrap(), work);
    assert_eq!(env::var("XDG_RUNTIME_DIR").unwrap(), format!("{WORK}/runtime"));
    assert_eq!(
        env::var("DBUS_SESSION_BUS_ADDRESS").unwrap(),
        format!("unix:path={WORK}/bus")
    );
    for dir in [work.to_owned(), work.join("runtime")] {
        let metadata = dir.symlink_metadata().unwrap();
        assert!(metadata.is_dir() && metadata.uid() == uid.as_raw() && metadata.mode() & 0o077 == 0);
    }
    for name in ["DISPLAY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET", "XAUTHORITY"] {
        assert!(env::var_os(name).is_none());
    }
    let args = env::args().skip(1).collect::<Vec<_>>();
    assert_eq!(args.len(), 11);
    assert_eq!(
        args[..6],
        [
            "--backend",
            "headless",
            "--no-autostart",
            "--socket",
            "mm-recovery",
            "--config"
        ]
    );
    assert_eq!(args[6], format!("{WORK}/compositor.toml"));
    assert_eq!(args[7..10], ["--exit-after", "120", "--spawn"]);
    let shell = env::var("MARSHMALLOW_SHELL_DIR").unwrap();
    assert!(Path::new(&shell).starts_with(work));
    assert_eq!(args[10], format!("exec sh {shell}/standalone/start.sh --run"));
}

pub fn attach(state: &mut State) -> Result<(), String> {
    assert_eq!(state.output.name(), "HEADLESS-1");
    assert_eq!(state.outputs().count(), 1);
    let interval = Duration::from_millis(25);
    let mut step = 1;
    let mut draft: Option<Window> = None;
    let mut removed = None;
    state
        .loop_handle
        .insert_source(Timer::from_duration(interval), move |_, _, state| {
            let gate = Path::new(WORK).join(format!("panel-{step}"));
            if !gate.exists() {
                return TimeoutAction::ToDuration(interval);
            }
            let request = fs::read_to_string(&gate).unwrap();
            if step == 1 {
                draft = Some(state.focused_window().unwrap());
            }
            let window = draft.as_ref().unwrap();
            assert!(state.stack.all().eq([window]));
            assert!(!state.lock.is_locked());
            assert_eq!(title_and_app_id(window).1, "org.example.MallowRecoveryEditor");
            let pointer = state.seat.get_pointer().unwrap();
            let time = Duration::from(state.clock.now()).as_millis() as u32;
            let primary = state.space.output_geometry(&state.output).unwrap();
            match step {
                1 | 8 => {
                    let mode = state.output.current_mode().unwrap();
                    let outputs =
                        headless::virtual_outputs(&state.output, &[(mode.size.into(), mode.refresh)])
                            .unwrap();
                    let extra = outputs[0].output.clone();
                    state.add_extra_outputs(outputs);
                    state.return_to_output(&extra);
                    state.output_layout_changed();
                    assert_eq!(state.outputs().count(), 2);
                    if step == 8 {
                        let replacement = state.output_globals.get("HEADLESS-2").unwrap();
                        assert_ne!(removed.as_ref().unwrap(), replacement);
                        assert_eq!(state.window_output(window), extra);
                    }
                }
                2 => {
                    assert_eq!(state.focused_window().as_ref(), Some(window));
                    state.move_focused_to_output(true);
                    let rect = state.space.element_geometry(window).unwrap();
                    let center = rect.loc + Point::from((rect.size.w / 2, rect.size.h / 2));
                    state.on_pointer_motion(center.to_f64(), time);
                    assert_eq!(pointer.current_location(), center.to_f64());
                }
                3 => {
                    let second = &state.extra_outputs[0].output;
                    assert_eq!(second.name(), "HEADLESS-2");
                    assert_eq!(&state.window_output(window), second);
                    assert!(state
                        .space
                        .output_geometry(second)
                        .unwrap()
                        .to_f64()
                        .contains(pointer.current_location()));
                    removed = state.output_globals.get("HEADLESS-2").cloned();
                    assert!(removed.is_some());
                    state.retire_extra_output(0);
                    assert!(!state.output_globals.contains_key("HEADLESS-2"));
                    assert_eq!(state.outputs().count(), 1);
                    assert_eq!(state.window_output(window), state.output);
                    assert!(primary.to_f64().contains(pointer.current_location()));
                }
                4..=7 => {
                    assert_eq!(state.outputs().count(), 1);
                    assert_eq!(state.window_output(window), state.output);
                    let (x, y) = request.split_once(' ').unwrap();
                    let at = Point::<i32, Logical>::from((x.parse().unwrap(), y.parse().unwrap()));
                    assert!(primary.contains(at));
                    if step % 2 == 0 {
                        state.on_pointer_motion(at.to_f64(), time);
                    }
                    assert_eq!(pointer.current_location(), at.to_f64());
                    let surface = pointer.current_focus().unwrap();
                    assert!(layer_map_for_output(&state.output)
                        .layer_for_surface(&surface, WindowSurfaceType::ALL)
                        .is_some());
                    if step % 2 == 1 {
                        state.dispatch_pointer_button(BTN_LEFT, ButtonState::Pressed, time);
                        state.dispatch_pointer_button(BTN_LEFT, ButtonState::Released, time);
                    }
                }
                _ => unreachable!(),
            }
            fs::rename(&gate, gate.with_extension("done")).unwrap();
            step += 1;
            if step > 8 {
                TimeoutAction::Drop
            } else {
                TimeoutAction::ToDuration(interval)
            }
        })
        .map_err(|err| err.to_string())?;
    Ok(())
}
