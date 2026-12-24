// SPDX-License-Identifier: MIT
//! Ported from tests/test_outputctl.py and tests/test_outputctl_safety.py.
use super::*;
use std::{
    cell::RefCell,
    collections::VecDeque,
    fs,
    os::unix::fs::{symlink, PermissionsExt},
    rc::Rc,
    sync::atomic::AtomicU64,
};

static NEXT: AtomicU64 = AtomicU64::new(0);

struct TestDir(PathBuf);
impl TestDir {
    fn new() -> Self {
        let dir = env::temp_dir().join(format!("mallow-outputctl-{}-{}", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed)));
        fs::create_dir(&dir).unwrap();
        Self(dir)
    }
}
impl Drop for TestDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn out(name: &str, scale: f64, rotation: &str) -> Output {
    row(name, Some(scale), Some(rotation)).unwrap()
}
fn with_id(mut state: Output, id: i64) -> Output {
    state.id = Some(id);
    state
}
fn with(state: &Output, scale: f64, rotation: &str) -> Output {
    let mut next = state.clone();
    next.scale = scale;
    next.rotation = super::rotation(rotation).unwrap();
    next
}
fn hypr(state: Output) -> Output {
    Output { mode: Some("1920x1080@60".into()), position: Some("0x0".into()), ..state }
}
fn strings(parts: &[&str]) -> Vec<String> {
    texts(parts)
}
fn message<T: fmt::Debug>(result: Outcome<T>) -> String {
    result.unwrap_err().to_string()
}

type Observe<'a> = Box<dyn FnMut() -> Outcome<Vec<Output>> + 'a>;
type Act<'a> = Box<dyn FnMut(&[String]) -> Outcome<String> + 'a>;

/// A compositor double: observations and command effects are scripted.
struct Fake<'a> {
    observe: Observe<'a>,
    act: Act<'a>,
    managed: Option<PathBuf>,
    managed_calls: usize,
    observations: usize,
    runs: Vec<Vec<String>>,
}

impl<'a> Fake<'a> {
    fn new(observe: Observe<'a>, act: Act<'a>) -> Self {
        Self { observe, act, managed: None, managed_calls: 0, observations: 0, runs: Vec::new() }
    }
    /// Each observation returns the next single-output state.
    fn states(states: Vec<Output>) -> Self {
        Self::lists(states.into_iter().map(|state| vec![state]).collect())
    }
    fn lists(lists: Vec<Vec<Output>>) -> Self {
        let mut queue = VecDeque::from(lists);
        Self::new(
            Box::new(move || Ok(queue.pop_front().expect("unexpected extra output observation"))),
            Box::new(|_| Ok("ok".into())),
        )
    }
    fn always(states: Vec<Output>) -> Self {
        Self::new(Box::new(move || Ok(states.clone())), Box::new(|_| Ok("ok".into())))
    }
    /// Writes, excluding wlr dry runs.
    fn writes(&self) -> Vec<&Vec<String>> {
        self.runs.iter().filter(|command| command.get(1).map(String::as_str) != Some("--dryrun")).collect()
    }
}

impl Host for Fake<'_> {
    fn outputs(&mut self, _: &str) -> Outcome<Vec<Output>> {
        self.observations += 1;
        (self.observe)()
    }
    fn run(&mut self, argv: &[String]) -> Outcome<String> {
        self.runs.push(argv.to_vec());
        (self.act)(argv)
    }
    fn pause(&mut self) {}
    fn managed(&mut self) -> Option<PathBuf> {
        self.managed_calls += 1;
        self.managed.clone()
    }
}

/// A confirmation pipe double on a scripted clock.
struct Clocked<'a> {
    clock: f64,
    input: VecDeque<u8>,
    /// The writer is still open: an empty pipe is not readable.
    open: bool,
    chunk: usize,
    waits: Vec<f64>,
    reads: usize,
    on_wait: Box<dyn FnMut(&mut f64, f64, bool) -> bool + 'a>,
    on_read: Box<dyn FnMut(&mut f64, &[u8]) + 'a>,
}

impl<'a> Clocked<'a> {
    fn new(clock: f64, input: &[u8], open: bool) -> Self {
        Self {
            clock,
            input: input.iter().copied().collect(),
            open,
            chunk: usize::MAX,
            waits: Vec::new(),
            reads: 0,
            on_wait: Box::new(|clock, timeout, ready| {
                if !ready {
                    *clock += timeout;
                }
                ready
            }),
            on_read: Box::new(|_, _| {}),
        }
    }
}

impl Wait for Clocked<'_> {
    fn clock(&mut self) -> f64 {
        self.clock
    }
    fn ready(&mut self, _: RawFd, timeout: f64) -> bool {
        self.waits.push(timeout);
        let ready = !self.input.is_empty() || !self.open;
        (self.on_wait)(&mut self.clock, timeout, ready)
    }
    fn read(&mut self, _: RawFd, limit: usize) -> io::Result<Vec<u8>> {
        self.reads += 1;
        let count = limit.min(self.chunk).min(self.input.len());
        let data: Vec<u8> = self.input.drain(..count).collect();
        (self.on_read)(&mut self.clock, &data);
        Ok(data)
    }
}

fn never() -> bool {
    false
}

// ---- parsing and plans -------------------------------------------------------

#[test]
fn six_backend_parsers_and_command_plans() {
    let wlr = "eDP-1 \"Panel\"\n  Enabled: yes\n  Position: 0,0\n  Transform: normal\n  Scale: 1.250000\n";
    let inputs = [
        ("kwin", r#"{"outputs":[{"name":"eDP-1","id":1,"connected":true,"enabled":true,"rotation":1,"scale":1.25}]}"#.to_owned()),
        ("niri", r#"{"eDP-1":{"name":"eDP-1","current_mode":0,"logical":{"scale":1.25,"transform":"Normal"}}}"#.to_owned()),
        ("hyprland", r#"[{"name":"eDP-1","width":1920,"height":1080,"refreshRate":60.0,"x":0,"y":0,"scale":1.25,"transform":0,"availableModes":["1920x1080@60.00Hz"]}]"#.to_owned()),
        ("wayfire", wlr.to_owned()),
        ("labwc", wlr.to_owned()),
        ("marshmallow", wlr.to_owned()),
    ];
    for (backend, raw) in &inputs {
        let state = &parse_outputs(backend, raw).unwrap()[0];
        assert_eq!((state.scale, state.rotation), (1.25, "normal"), "{backend}");
        let commands = plan(backend, state, 1.5, "90", "lua").unwrap();
        let program = match *backend { "kwin" => "kscreen-doctor", "niri" => "niri", "hyprland" => "hyprctl", _ => "wlr-randr" };
        assert_eq!(commands[0][0], program);
    }
    let kwin = &parse_outputs("kwin", &inputs[0].1).unwrap()[0];
    assert_eq!(plan("kwin", kwin, 1.5, "90", "").unwrap(), vec![strings(&["kscreen-doctor", "output.1.scale.1.5", "output.1.rotation.left"])]);
    let hyprland = &parse_outputs("hyprland", &inputs[2].1).unwrap()[0];
    assert_eq!((hyprland.mode.as_deref(), hyprland.position.as_deref()), (Some("1920x1080@60.00"), Some("0x0")));
    assert!(plan("hyprland", hyprland, 1.5, "90", "conf").unwrap()[0].last().unwrap().contains("transform,1"));
    assert_eq!(
        plan("hyprland", hyprland, 1.5, "90", "lua").unwrap()[0][2],
        "hl.monitor({ output = \"eDP-1\", mode = \"1920x1080@60.00\", position = \"0x0\", scale = 1.5, transform = 1 })"
    );
    assert!(plan("hyprland", hyprland, 1.5, "90", "").is_err());
    let niri = &parse_outputs("niri", &inputs[1].1).unwrap()[0];
    assert_eq!(
        plan("niri", niri, 2.0, "270", "").unwrap(),
        vec![strings(&["niri", "msg", "output", "eDP-1", "scale", "2"]), strings(&["niri", "msg", "output", "eDP-1", "transform", "270"])]
    );
    for name in ["--bad", "DP-1;exec", "DP-1\n", ""] {
        assert!(row(name, Some(1.0), Some("normal")).is_err(), "{name:?}");
    }
    for rotation in ["flipped", "arbitrary"] {
        assert!(row("DP-1", Some(1.0), Some(rotation)).is_err());
    }
}

#[test]
fn numbers_format_like_python_g6() {
    for (value, text) in [(1.0, "1"), (1.5, "1.5"), (1.25, "1.25"), (2.0, "2"), (1.3333333333, "1.33333"),
                          (0.5, "0.5"), (123456.0, "123456"), (1234567.0, "1.23457e+06"), (0.0001, "0.0001"), (0.00001, "1e-05")] {
        assert_eq!(format_g6(value), text, "{value}");
    }
}

#[test]
fn fingerprint_matches_python_hashlib() {
    assert_eq!(sha256_hex(b"abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    assert_eq!(sha256_hex(&[b'a'; 1000]), "41edece42d63e8d9bf515a9ba6932e1c20cbc9f5a5d134645adb5db1b9737ea3");
    // json.dumps(["kwin", state], sort_keys=True, separators=(",", ":"))
    assert_eq!(
        state_fingerprint("kwin", &with_id(out("DP-1", 1.0, "normal"), 7)),
        "08dc8d2d46485fe90c2451377286d9d1f43dbd09bc1f5e1882e11c2b7dd985be"
    );
}

#[test]
fn malformed_backend_container_is_rejected() {
    for (backend, raw) in [("kwin", r#"{"outputs":{}}"#), ("kwin", r#"{"outputs":[null]}"#), ("niri", "[]"),
                           ("niri", r#"{"DP-1":null}"#), ("hyprland", "{}"), ("hyprland", "[null]"), ("kwin", "not json")] {
        assert!(parse_outputs(backend, raw).is_err(), "{backend} {raw}");
    }
}

#[test]
fn ambiguous_json_and_numeric_rotation_are_rejected() {
    let kwin = |rotation: &str| format!(r#"{{"outputs":[{{"name":"DP-1","id":1,"connected":true,"enabled":true,"scale":1.0,"rotation":{rotation}}}]}}"#);
    assert!(parse_outputs("kwin", &kwin("1")).is_ok());
    for rotation in ["true", "1.0", "2, \"rotation\": 1"] {
        assert!(parse_outputs("kwin", &kwin(rotation)).is_err(), "{rotation}");
    }
    let raw = r#"[{"name":"DP-1","width":1920,"height":1080,"refreshRate":60.0,"x":0,"y":0,"scale":1.0,"transform":false,"availableModes":["1920x1080@60.00Hz"]}]"#;
    assert!(parse_outputs("hyprland", raw).is_err());
}

#[test]
fn duplicate_wlr_fields_do_not_authorize_changes() {
    let raw = "DP-1\n  Enabled: yes\n  Enabled: no\n  Transform: normal\n  Scale: 1.0\n";
    for backend in ["wayfire", "labwc", "marshmallow"] {
        assert!(parse_outputs(backend, raw).is_err());
    }
}

#[test]
fn huge_numeric_values_are_rejected_without_overflow() {
    assert!(!valid_scale(f64::INFINITY));
    let huge = format!("1{}", "0".repeat(400));
    let raw = format!(r#"[{{"name":"DP-1","width":1920,"height":1080,"refreshRate":{huge},"x":0,"y":0,"scale":1.0,"transform":0,"availableModes":["1920x1080@60.00Hz"]}}]"#);
    assert!(parse_outputs("hyprland", &raw).is_err());
    let raw = format!(r#"[{{"name":"DP-1","width":{huge},"height":1080,"refreshRate":60,"x":0,"y":0,"scale":1.0,"transform":0,"availableModes":["1920x1080@60.00Hz"]}}]"#);
    assert!(parse_outputs("hyprland", &raw).is_err());
}

#[test]
fn hyprland_mode_must_resolve_uniquely() {
    let item = |modes: &str, extra: &str| format!(r#"[{{"name":"DP-1","width":1080,"height":1920,"refreshRate":60.0,"x":-1080,"y":0,"scale":1.0,"transform":1,"availableModes":{modes}{extra}}}]"#);
    // Transformed dimensions resolve against the advertised landscape mode.
    let state = &parse_outputs("hyprland", &item(r#"["1920x1080@60.00Hz","1280x720@60.00Hz"]"#, "")).unwrap()[0];
    assert_eq!((state.mode.as_deref(), state.position.as_deref(), state.rotation), (Some("1920x1080@60.00"), Some("-1080x0"), "90"));
    for modes in [r#"[]"#, r#"["1920x1080@60.00Hz","1080x1920@60.01Hz"]"#, r#"["1920x1080@75.00Hz"]"#, r#"[1]"#] {
        assert!(parse_outputs("hyprland", &item(modes, "")).is_err(), "{modes}");
    }
    for extra in [r#","mirrorOf":"DP-2""#, r#","dpmsStatus":false"#] {
        assert!(parse_outputs("hyprland", &item(r#"["1920x1080@60.00Hz"]"#, extra)).is_err(), "{extra}");
    }
    for extra in [r#","mirrorOf":"none""#, r#","mirrorOf":"""#, r#","mirrorOf":null"#, r#","dpmsStatus":true"#] {
        assert!(parse_outputs("hyprland", &item(r#"["1920x1080@60.00Hz"]"#, extra)).is_ok(), "{extra}");
    }
}

#[test]
fn niri_requires_matching_map_key_and_integral_mode() {
    let valid = |mode: &str| format!(r#"{{"name":"DP-1","current_mode":{mode},"logical":{{"scale":1.0,"transform":"Normal"}}}}"#);
    assert_eq!(parse_outputs("niri", &format!(r#"{{"DP-1":{}}}"#, valid("0"))).unwrap(), vec![out("DP-1", 1.0, "normal")]);
    assert!(parse_outputs("niri", &format!(r#"{{"DP-1":{}}}"#, valid("null"))).unwrap().is_empty());
    for raw in [format!(r#"{{"DP-2":{}}}"#, valid("0")), format!(r#"{{"DP-1":{}}}"#, valid("true")),
                format!(r#"{{"DP-1":{}}}"#, valid("-1")), format!(r#"{{"DP-1":{}}}"#, valid("1.5")),
                format!(r#"{{"DP-2":{}}}"#, valid("null"))] {
        assert!(parse_outputs("niri", &raw).is_err(), "{raw}");
    }
}

#[test]
fn inactive_heads_cannot_hide_duplicate_command_selectors() {
    let kwin = |name: &str, id: i64, connected: &str, enabled: &str| {
        format!(r#"{{"name":"{name}","id":{id},"connected":{connected},"enabled":{enabled},"scale":1.0,"rotation":1}}"#)
    };
    let active = kwin("DP-1", 7, "true", "true");
    for inactive in [kwin("DP-1", 7, "true", "false"), kwin("DP-2", 7, "true", "false"),
                     kwin("DP-2", 7, "false", "false"), kwin("DP-1", 8, "false", "false")] {
        assert!(parse_outputs("kwin", &format!(r#"{{"outputs":[{active},{inactive}]}}"#)).is_err(), "{inactive}");
    }
    let inactive = kwin("DP-2", 8, "true", "false");
    assert_eq!(parse_outputs("kwin", &format!(r#"{{"outputs":[{active},{inactive}]}}"#)).unwrap(), vec![with_id(out("DP-1", 1.0, "normal"), 7)]);
    for connected in ["null", "1", "\"false\""] {
        let inactive = kwin("DP-2", 8, connected, "false");
        assert!(parse_outputs("kwin", &format!(r#"{{"outputs":[{active},{inactive}]}}"#)).is_err(), "{connected}");
    }

    let hypr = r#"{"name":"DP-1","width":1920,"height":1080,"refreshRate":60.0,"x":0,"y":0,"scale":1.0,"transform":0,"availableModes":["1920x1080@60.00Hz"]}"#;
    assert!(parse_outputs("hyprland", &format!(r#"[{hypr},{{"name":"DP-1","disabled":true}}]"#)).is_err());
    assert_eq!(parse_outputs("hyprland", &format!(r#"[{hypr},{{"name":"DP-2","disabled":true}}]"#)).unwrap().len(), 1);
    for disabled in ["null", "0", "\"true\""] {
        let item = hypr.replacen('{', &format!(r#"{{"disabled":{disabled},"#), 1);
        assert!(parse_outputs("hyprland", &format!("[{item}]")).is_err(), "{disabled}");
    }

    let active = "DP-1\n  Enabled: yes\n  Scale: 1.0\n  Transform: normal\n";
    for backend in ["wayfire", "labwc"] {
        for raw in [format!("{active}DP-1\n  Enabled: no\n"), format!("DP-1\n  Enabled: no\n{active}")] {
            assert!(parse_outputs(backend, &raw).is_err());
        }
        assert_eq!(parse_outputs(backend, &format!("{active}DP-2\n  Enabled: no\n")).unwrap(), vec![out("DP-1", 1.0, "normal")]);
    }
}

// ---- transactions --------------------------------------------------------------

fn decline() -> impl FnMut() -> Outcome<bool> {
    || Ok(false)
}
fn accept() -> impl FnMut() -> Outcome<bool> {
    || Ok(true)
}

#[test]
fn timeout_and_failed_verification_restore_original() {
    let original = with_id(out("DP-1", 1.0, "normal"), 1);
    let changed = with(&original, 1.5, "90");

    let mut host = Fake::states(vec![changed.clone(), changed.clone(), original.clone()]);
    assert_eq!(transact(&mut host, "kwin", &original, 1.5, "90", "", &mut decline()), Ok(false));
    assert_eq!(host.runs.len(), 2);
    assert_eq!(host.runs[1], strings(&["kscreen-doctor", "output.1.scale.1", "output.1.rotation.normal"]));

    // The write is not observed in time, then appears late: still restored.
    let mut host = Fake::states(vec![original.clone(), original.clone(), original.clone(), original.clone(), changed.clone(), original.clone()]);
    assert!(message(transact(&mut host, "kwin", &original, 1.5, "90", "", &mut accept())).contains("not confirmed"));
    assert_eq!(host.runs.len(), 2);

    let mut host = Fake::states(vec![changed.clone(), changed.clone()]);
    assert_eq!(transact(&mut host, "kwin", &original, 1.5, "90", "", &mut accept()), Ok(true));
    assert_eq!(host.runs.len(), 1);
}

#[test]
fn keep_rechecks_state_and_rejects_replaced_identity() {
    let original = with_id(out("DP-1", 1.0, "normal"), 1);
    let replaced = with_id(out("DP-1", 1.5, "90"), 2);
    let mut host = Fake::states(vec![replaced.clone()]);
    assert!(message(verify(&mut host, "kwin", &original, 1.5, "90")).contains("identity"));

    let changed = with(&original, 1.5, "90");
    let mut host = Fake::states(vec![changed.clone(), replaced, changed.clone(), original.clone()]);
    assert!(message(transact(&mut host, "kwin", &original, 1.5, "90", "", &mut accept())).contains("changed"));
    // The observed replacement retires the lease: no rollback either.
    assert_eq!(host.runs.len(), 1);

    let mut host = Fake::states(vec![original.clone()]);
    assert_eq!(transact(&mut host, "kwin", &original, 1.0, "normal", "", &mut decline()), Ok(true));
    assert!(host.runs.is_empty());
    assert_eq!(host.observations, 1);
}

#[test]
fn confirmation_rollback_preserves_external_settings_on_all_backends() {
    for backend in BACKENDS.iter().copied().filter(|backend| *backend != "niri") {
        let base = out("DP-1", 1.0, "normal");
        let original = match backend { "kwin" => with_id(base, 1), "hyprland" => hypr(base), _ => base };
        let changed = with(&original, 1.5, "90");
        for external in [with(&changed, 2.0, "90"), with(&changed, 1.5, "180"), with(&changed, 1.51, "90"), with(&changed, 1.5, "normal")] {
            let states = if matches!(backend, "wayfire" | "labwc" | "marshmallow") {
                vec![original.clone(), changed.clone(), external.clone()]
            } else {
                vec![changed.clone(), external.clone()]
            };
            let mut host = Fake::states(states);
            let error = message(transact(&mut host, backend, &original, 1.5, "90", "lua", &mut decline()));
            assert!(error.contains("automatic rollback skipped"), "{backend} {external:?}: {error}");
            assert_eq!(host.writes().len(), 1);
        }
    }
}

#[test]
fn hyprland_rollback_never_rewrites_changed_mode_or_position() {
    let original = hypr(out("DP-1", 1.0, "normal"));
    let changed = with(&original, 1.5, "90");
    let externals = [
        Output { mode: Some("1280x720@60".into()), ..changed.clone() },
        Output { position: Some("1920x0".into()), ..changed.clone() },
    ];
    for external in externals {
        for states in [vec![changed.clone(), external.clone()], vec![external.clone(), external.clone()]] {
            let mut host = Fake::states(states);
            assert!(message(transact(&mut host, "hyprland", &original, 1.5, "90", "lua", &mut decline())).contains("mode/position changed"));
            assert_eq!(host.runs.len(), 1);
        }
    }
}

#[test]
fn hyprland_requires_acknowledgement() {
    let original = hypr(out("DP-1", 1.0, "normal"));
    let mut host = Fake::states(vec![original.clone()]);
    host.act = Box::new(|_| Ok("error: invalid\n".into()));
    assert!(message(transact(&mut host, "hyprland", &original, 1.5, "90", "conf", &mut accept())).contains("acknowledge"));
}

#[test]
fn original_already_restored_needs_no_write() {
    let original = with_id(out("DP-1", 1.0, "normal"), 1);
    let changed = with(&original, 1.5, "90");
    let mut host = Fake::states(vec![changed, original.clone()]);
    assert_eq!(transact(&mut host, "kwin", &original, 1.5, "90", "", &mut decline()), Ok(false));
    assert_eq!(host.runs.len(), 1);
}

#[test]
fn keep_rejects_external_change_even_within_scale_tolerance() {
    let original = with_id(out("DP-1", 1.0, "normal"), 1);
    let changed = with(&original, 1.5, "90");
    let external = with(&changed, 1.51, "90");
    let mut host = Fake::states(vec![changed, external.clone(), external]);
    assert!(message(transact(&mut host, "kwin", &original, 1.5, "90", "", &mut accept())).contains("manual recovery required"));
    assert_eq!(host.runs.len(), 1);
}

#[test]
fn interrupted_transaction_rolls_back_a_possibly_applied_write() {
    struct Interrupted<'a>(Fake<'a>);
    impl Host for Interrupted<'_> {
        fn outputs(&mut self, backend: &str) -> Outcome<Vec<Output>> { self.0.outputs(backend) }
        fn run(&mut self, argv: &[String]) -> Outcome<String> { self.0.run(argv) }
        fn pause(&mut self) {}
        fn managed(&mut self) -> Option<PathBuf> { None }
        fn interrupted(&self) -> bool { true }
    }
    let original = with_id(out("DP-1", 1.0, "normal"), 1);
    let mut host = Interrupted(Fake::states(vec![original.clone()]));
    assert_eq!(transact(&mut host, "kwin", &original, 1.5, "90", "", &mut accept()), Err(Fail::Interrupted));
    assert!(host.0.runs.is_empty());
}

#[test]
fn wlr_dry_run_failure_does_not_apply() {
    let original = out("DP-1", 1.0, "normal");
    let mut host = Fake::states(Vec::new());
    host.act = Box::new(|_| Err(bad("unsupported")));
    assert!(transact(&mut host, "labwc", &original, 2.0, "90", "", &mut accept()).is_err());
    assert_eq!(host.runs, vec![strings(&["wlr-randr", "--dryrun", "--output", "DP-1", "--scale", "2", "--transform", "90"])]);
}

#[test]
fn wlr_dry_run_rechecks_observed_state_before_any_write() {
    let original = out("DP-1", 1.0, "normal");
    let cases = [vec![with(&original, 1.25, "normal")], vec![with(&original, 1.0, "180")], vec![],
                 vec![out("DP-2", 1.0, "normal")], vec![original.clone(), out("DP-2", 1.0, "normal")]];
    for backend in ["wayfire", "labwc", "marshmallow"] {
        for current in &cases {
            let mut host = Fake::always(current.clone());
            let mut asked = false;
            let error = message(transact(&mut host, backend, &original, 1.5, "90", "", &mut || { asked = true; Ok(true) }));
            assert!(error.contains("output changed after dry run") || error.contains("exactly one active output"), "{error}");
            assert_eq!(host.runs.len(), 1);
            assert_eq!(host.observations, 1);
            assert!(!asked);
        }
    }
}

#[test]
fn wlr_unchanged_after_dry_run_still_applies_and_can_restore() {
    let original = out("DP-1", 1.0, "normal");
    let changed = with(&original, 1.5, "90");
    for backend in ["wayfire", "labwc", "marshmallow"] {
        for keep in [true, false] {
            let mut states = vec![original.clone(), changed.clone(), changed.clone()];
            if !keep {
                states.push(original.clone());
            }
            let mut host = Fake::states(states);
            assert_eq!(transact(&mut host, backend, &original, 1.5, "90", "", &mut || Ok(keep)), Ok(keep));
            let writes = host.writes();
            assert_eq!(writes.len(), if keep { 1 } else { 2 });
            if !keep {
                assert_eq!(*writes[1], plan(backend, &original, 1.0, "normal", "").unwrap()[0]);
            }
        }
    }
}

/// A Niri double: commands change one shared state field.
fn niri_command(command: &[String]) -> (&'static str, String) {
    assert_eq!(command[..3], strings(&["niri", "msg", "output"])[..]);
    let field = match command[4].as_str() { "scale" => "scale", "transform" => "rotation", other => panic!("{other}") };
    (field, command[5].clone())
}
fn set_field(state: &mut Output, field: &str, value: &str) {
    if field == "scale" {
        state.scale = value.parse().unwrap();
    } else {
        state.rotation = super::rotation(value).unwrap();
    }
}

#[test]
fn niri_partial_write_can_restore_but_unrelated_change_cannot() {
    let original = out("DP-1", 1.0, "normal");
    for external in [false, true] {
        let state = Rc::new(RefCell::new(original.clone()));
        let commands = Rc::new(RefCell::new(Vec::new()));
        let (seen, applied) = (state.clone(), state.clone());
        let log = commands.clone();
        let mut host = Fake::new(
            Box::new(move || Ok(vec![seen.borrow().clone()])),
            Box::new(move |command| {
                let (field, value) = niri_command(command);
                log.borrow_mut().push((field, value.clone()));
                let first = log.borrow().len() == 1;
                set_field(&mut applied.borrow_mut(), field, if first && external { "2" } else { &value });
                if first { Err(bad("failed")) } else { Ok(String::new()) }
            }),
        );
        let error = message(transact(&mut host, "niri", &original, 1.5, "90", "", &mut decline()));
        assert!(error.contains(if external { "automatic rollback skipped" } else { "failed" }), "{error}");
        let expected: Vec<(&str, String)> = if external {
            vec![("scale", "1.5".into())]
        } else {
            vec![("scale", "1.5".into()), ("scale", "1".into())]
        };
        assert_eq!(*commands.borrow(), expected);
        assert_eq!(*state.borrow(), if external { with(&original, 2.0, "normal") } else { original.clone() });
    }
}

#[test]
fn niri_split_transaction_preserves_external_changes_and_skips_noops() {
    let original = out("DP-1", 1.0, "normal");
    let scenarios = ["keep", "revert", "scale-only", "rotate-only", "external-between", "external-during-rollback",
                     "unattempted-suffix", "external-confirmation", "external-return"];
    for scenario in scenarios {
        let state = Rc::new(RefCell::new(original.clone()));
        let commands: Rc<RefCell<Vec<(&'static str, String)>>> = Rc::new(RefCell::new(Vec::new()));
        let reads = Rc::new(RefCell::new(0));
        let (seen, log_seen, counter) = (state.clone(), commands.clone(), reads.clone());
        let observe = move || {
            *counter.borrow_mut() += 1;
            let reads = *counter.borrow();
            let mut current = seen.borrow_mut();
            if matches!(scenario, "external-between" | "external-return") && reads == 3 {
                current.rotation = "180";
                let observed = current.clone();
                if scenario == "external-return" {
                    current.rotation = "normal";
                }
                return Ok(vec![observed]);
            }
            let rollback: Vec<(&str, String)> = vec![("scale", "1.5".into()), ("rotation", "90".into()), ("rotation", "normal".into())];
            if scenario == "external-during-rollback" && *log_seen.borrow() == rollback && reads == 8 {
                current.scale = 2.0;
            }
            Ok(vec![current.clone()])
        };
        let (applied, log) = (state.clone(), commands.clone());
        let act = move |command: &[String]| {
            let (field, value) = niri_command(command);
            log.borrow_mut().push((field, value.clone()));
            set_field(&mut applied.borrow_mut(), field, &value);
            if scenario == "unattempted-suffix" && log.borrow().len() == 1 {
                applied.borrow_mut().rotation = "90";
                return Err(bad("interrupted"));
            }
            Ok(String::new())
        };
        let mut host = Fake::new(Box::new(observe), Box::new(act));
        let confirmed = state.clone();
        let mut confirm = move || {
            if scenario == "external-confirmation" {
                confirmed.borrow_mut().scale = 1.51;
            }
            Ok(scenario == "keep")
        };
        let scale = if scenario == "rotate-only" { 1.0 } else { 1.5 };
        let rotation = if scenario == "scale-only" { "normal" } else { "90" };
        let result = transact(&mut host, "niri", &original, scale, rotation, "", &mut confirm);
        if scenario.starts_with("external") || scenario == "unattempted-suffix" {
            let error = message(result);
            assert!(error.contains("changed") || error.contains("rollback"), "{scenario}: {error}");
        } else {
            assert_eq!(result, Ok(scenario == "keep"), "{scenario}");
        }
        let step = |field: &'static str, value: &str| (field, value.to_owned());
        let expected = match scenario {
            "keep" | "external-confirmation" => vec![step("scale", "1.5"), step("rotation", "90")],
            "revert" => vec![step("scale", "1.5"), step("rotation", "90"), step("rotation", "normal"), step("scale", "1")],
            "scale-only" => vec![step("scale", "1.5"), step("scale", "1")],
            "rotate-only" => vec![step("rotation", "90"), step("rotation", "normal")],
            "external-during-rollback" => vec![step("scale", "1.5"), step("rotation", "90"), step("rotation", "normal")],
            _ => vec![step("scale", "1.5")],
        };
        assert_eq!(*commands.borrow(), expected, "{scenario}");
        if matches!(scenario, "revert" | "scale-only" | "rotate-only") {
            assert_eq!(*state.borrow(), original, "{scenario}");
        }
    }
}

#[test]
fn marshmallow_backend_query_and_apply_adapter() {
    assert!(BACKENDS.contains(&"marshmallow"));
    assert_eq!(query_command("marshmallow"), strings(&["wlr-randr"]));
    let raw = "eDP-1 Built-in display\n  Enabled: yes\n  Scale: 1.25\n  Transform: normal\n";
    let expected = vec![out("eDP-1", 1.25, "normal")];
    assert_eq!(parse_outputs("marshmallow", raw).unwrap(), expected);
    assert_eq!(plan("marshmallow", &expected[0], 1.5, "90", "").unwrap(),
               vec![strings(&["wlr-randr", "--output", "eDP-1", "--scale", "1.5", "--transform", "90"])]);
}

#[test]
fn marshmallow_backend_rechecks_after_dry_run_and_preserves_external_change() {
    let original = out("DP-1", 1.0, "normal");
    let changed = with(&original, 1.5, "90");
    let mut host = Fake::states(vec![original.clone(), changed.clone(), with(&changed, 2.0, "90")]);
    assert!(message(transact(&mut host, "marshmallow", &original, 1.5, "90", "", &mut decline())).contains("automatic rollback skipped"));
    assert_eq!(host.runs, vec![
        strings(&["wlr-randr", "--dryrun", "--output", "DP-1", "--scale", "1.5", "--transform", "90"]),
        strings(&["wlr-randr", "--output", "DP-1", "--scale", "1.5", "--transform", "90"]),
    ]);
}

// ---- confirmation --------------------------------------------------------------

#[test]
fn confirmation_ready_after_deadline_never_reads() {
    let mut wait = Clocked::new(0.0, b"KEEP\n", false);
    wait.on_wait = Box::new(|clock, _, ready| {
        *clock = 16.0;
        ready
    });
    assert_eq!(read_confirmation(&mut wait, 0, 15.0, &never), Ok(false));
    assert_eq!(wait.reads, 0);
}

#[test]
fn confirmation_read_completes_at_or_after_deadline() {
    for finish in [14.999, 15.0, 16.0] {
        let mut wait = Clocked::new(0.0, b"KEEP\n", false);
        wait.on_read = Box::new(move |clock, _| *clock = finish);
        assert_eq!(read_confirmation(&mut wait, 0, 15.0, &never), Ok(finish < 15.0), "{finish}");
    }
}

#[test]
fn fragmented_confirmation_cannot_extend_deadline() {
    for finish in [14.999, 15.0] {
        let mut wait = Clocked::new(0.0, b"KEEP\r\n", true);
        wait.chunk = 2;
        wait.on_read = Box::new(move |clock, data| {
            *clock = if data.ends_with(b"\n") { finish } else { *clock + 4.0 };
        });
        assert_eq!(read_confirmation(&mut wait, 0, 15.0, &never), Ok(finish < 15.0), "{finish}");
    }
}

#[test]
fn confirmation_never_accepts_after_suspend() {
    let mut wait = Clocked::new(100.0, b"KEEP\n", true);
    wait.on_wait = Box::new(|clock, _, _| {
        *clock += 30.0;
        true
    });
    assert_eq!(read_confirmation(&mut wait, 0, 15.0, &never), Ok(false));
    assert_eq!(wait.reads, 0);
}

#[test]
fn wait_rechecks_boottime_without_input_after_resume() {
    let mut wait = Clocked::new(100.0, b"", true);
    wait.on_wait = Box::new(|clock, _, _| {
        *clock += 30.0;
        false
    });
    assert_eq!(read_confirmation(&mut wait, 7, 15.0, &never), Ok(false));
    assert_eq!(wait.waits.len(), 1);
    assert!(wait.waits[0] <= 0.25);
}

#[test]
fn empty_poll_does_not_cancel_a_valid_confirmation() {
    let mut wait = Clocked::new(100.0, b"KEEP\n", true);
    wait.on_wait = Box::new(|clock, timeout, _| {
        *clock += timeout;
        *clock >= 100.5
    });
    assert_eq!(read_confirmation(&mut wait, 0, 15.0, &never), Ok(true));
    assert!(wait.waits.iter().all(|timeout| *timeout <= 0.25));
}

#[test]
fn interrupt_ends_confirmation() {
    let mut wait = Clocked::new(0.0, b"", true);
    assert_eq!(read_confirmation(&mut wait, 0, 15.0, &|| true), Err(Fail::Interrupted));
}

/// The live pipe path: payloads are bounded and exact.
#[test]
fn confirmation_is_bounded_and_exact() {
    let cases: [(&[u8], bool); 7] = [(b"KEEP\n", true), (b"KEEP\r\n", true), (b"KEEP", false), (b"KEEP\nKEEP\n", false),
                                     (b" KEEP\n", false), (&[b'x'; 32], false), (b"", false)];
    for (payload, expected) in cases {
        let mut fds = [0; 2];
        // SAFETY: a two-element array for pipe(2).
        assert_eq!(unsafe { libc::pipe(fds.as_mut_ptr()) }, 0);
        // SAFETY: writes the payload into the pipe created above.
        assert_eq!(unsafe { libc::write(fds[1], payload.as_ptr().cast(), payload.len()) }, payload.len() as isize);
        if payload.is_empty() {
            // SAFETY: closes our write end: the reader sees EOF.
            unsafe { libc::close(fds[1]) };
        }
        assert_eq!(read_confirmation(&mut Descriptors, fds[0], 0.02, &never), Ok(expected), "{payload:?}");
        // SAFETY: closes the descriptors created above.
        unsafe {
            libc::close(fds[0]);
            if !payload.is_empty() {
                libc::close(fds[1]);
            }
        }
    }
}

#[test]
fn gui_event_and_decisions() {
    for (data, kept) in [(&b"KEEP\n"[..], true), (b"REVERT\n", false), (b"", false)] {
        let mut wait = Clocked::new(0.0, data, false);
        let mut stream = Vec::new();
        assert_eq!(confirm_gui(&mut stream, &mut wait, 0, "DP-1", "90", 1.25, &never), Ok(kept));
        let event: Value = serde_json::from_slice(&stream).unwrap();
        assert_eq!(event, json!({"event": "pending", "output": "DP-1", "transform": "90", "scale": 1.25, "seconds": 15}));
    }
}

#[test]
fn confirmation_never_reacquires_a_changed_observation() {
    for backend in BACKENDS.iter().copied().filter(|backend| *backend != "niri") {
        let base = out("DP-1", 1.0, "normal");
        let original = match backend { "kwin" => with_id(base, 7), "hyprland" => hypr(base), _ => base };
        let applied = with(&original, 1.5, "90");
        // A later observation matches the old consent again, or even the
        // original: neither may be accepted or rolled back.
        for changed in [with(&applied, 1.5, "180"), with(&applied, 1.51, "90")] {
            let dry = matches!(backend, "wayfire" | "labwc" | "marshmallow");
            let mut states = if dry { vec![original.clone()] } else { vec![] };
            states.extend([applied.clone(), changed, applied.clone(), original.clone()]);
            let mut host = Fake::states(states);
            let error = message(transact(&mut host, backend, &original, 1.5, "90", "lua", &mut accept()));
            assert!(error.contains("output changed during confirmation"), "{backend}: {error}");
            assert_eq!(host.writes().len(), 1, "{backend}");
            assert_eq!(host.observations, if dry { 3 } else { 2 }, "{backend}");
        }
    }
}

#[test]
fn unavailable_observation_during_confirmation_skips_rollback() {
    let original = with_id(out("DP-1", 1.0, "normal"), 7);
    let mut states = VecDeque::from([Ok(vec![with(&original, 1.5, "90")]), Err(bad("observation unavailable")), Ok(vec![original.clone()])]);
    let mut host = Fake::new(Box::new(move || states.pop_front().unwrap()), Box::new(|_| Ok("ok".into())));
    let error = message(transact(&mut host, "kwin", &original, 1.5, "90", "", &mut accept()));
    assert!(error.contains("unavailable during confirmation"), "{error}");
    assert_eq!((host.writes().len(), host.observations), (1, 2));
}

#[test]
fn late_gui_confirmation_restores_original_output() {
    let original = with_id(out("DP-1", 1.0, "normal"), 7);
    let changed = with(&original, 1.5, "90");
    let mut host = Fake::states(vec![changed.clone(), changed, original.clone()]);
    let mut wait = Clocked::new(0.0, b"KEEP\n", false);
    wait.on_read = Box::new(|clock, _| *clock = 15.0);
    let mut stream = Vec::new();
    let mut confirm = || confirm_gui(&mut stream, &mut wait, 0, "DP-1", "90", 1.5, &never);
    assert_eq!(transact(&mut host, "kwin", &original, 1.5, "90", "", &mut confirm), Ok(false));
    assert_eq!(serde_json::from_slice::<Value>(&stream).unwrap()["seconds"], 15);
    assert_eq!(host.runs.len(), 2);
    assert_eq!(host.runs[1], plan("kwin", &original, 1.0, "normal", "").unwrap()[0]);
}

#[test]
fn private_lock_rejects_symlink_and_competing_writer() {
    let dir = TestDir::new();
    let endpoint = dir.0.join("control");
    let lock = dir.0.join("output.lock");
    let target = dir.0.join("outside");
    fs::write(&target, "untouched").unwrap();
    symlink(&target, &lock).unwrap();
    assert!(open_output_lock(&endpoint).is_err());
    assert_eq!(fs::read_to_string(&target).unwrap(), "untouched");
    fs::remove_file(&lock).unwrap();
    {
        let _held = open_output_lock(&endpoint).unwrap();
        assert_eq!(fs::metadata(&lock).unwrap().permissions().mode() & 0o777, 0o600);
        assert!(open_output_lock(&endpoint).is_err());
    }
    drop(open_output_lock(&endpoint).unwrap());
    fs::set_permissions(&lock, fs::Permissions::from_mode(0o644)).unwrap();
    assert!(open_output_lock(&endpoint).is_err());
}

// ---- command line --------------------------------------------------------------

fn session(backend: &str, hypr_format: &str) -> Session {
    Session { standalone: true, backend: backend.into(), wayland: true, hypr_format: hypr_format.into(), safe_mode: false }
}

struct Run {
    code: u8,
    out: String,
    err: String,
}

fn invoke(argv: &[&str], session: &Session, host: &mut dyn Host, wait: &mut dyn Wait) -> Run {
    let (mut out, mut err) = (Vec::new(), Vec::new());
    let mut signals = |_: bool| {};
    let mut io = Io { out: &mut out, err: &mut err, wait, stdin: 0, stdin_tty: false, signals: &mut signals, interrupted: &never };
    let argv: Vec<String> = argv.iter().map(|arg| (*arg).to_owned()).collect();
    let code = main_with(&argv, session, host, &mut io);
    Run { code, out: String::from_utf8(out).unwrap(), err: String::from_utf8(err).unwrap() }
}

#[test]
fn gui_apply_commits_or_restores_before_final_event() {
    let original = with_id(out("DP-1", 1.0, "normal"), 7);
    let changed = with(&original, 1.0, "90");
    let token = state_fingerprint("kwin", &original);
    for (answer, last) in [(&b"KEEP\n"[..], "kept"), (b"REVERT\n", "reverted"), (b"", "reverted")] {
        let dir = TestDir::new();
        let mut states = vec![original.clone(), original.clone(), changed.clone(), changed.clone()];
        if last == "reverted" {
            states.push(original.clone());
        }
        let mut host = Fake::states(states);
        host.managed = Some(dir.0.join("control"));
        let mut wait = Clocked::new(0.0, answer, false);
        let run = invoke(&["--output", "DP-1", "--rotation", "90", "--apply", "--gui-confirm", "--expected-state", &token],
                         &session("kwin", ""), &mut host, &mut wait);
        assert_eq!(run.code, 0, "{}", run.err);
        let events: Vec<String> = run.out.lines().map(|line| serde_json::from_str::<Value>(line).unwrap()["event"].as_str().unwrap().to_owned()).collect();
        assert_eq!(events, ["pending", last]);
        assert_eq!(host.runs.len(), if last == "kept" { 1 } else { 2 });
        if last == "reverted" {
            assert!(host.runs[1].iter().any(|arg| arg == "output.7.rotation.normal"));
        }
    }
}

#[test]
fn gui_preview_fingerprint_rejects_stale_same_name_before_any_write() {
    let original = with_id(out("DP-1", 1.0, "normal"), 7);
    let dir = TestDir::new();
    let mut host = Fake::always(vec![original.clone()]);
    host.managed = Some(dir.0.join("control"));
    let run = invoke(&["--preview"], &session("kwin", ""), &mut host, &mut Clocked::new(0.0, b"", true));
    assert_eq!(run.code, 0);
    let reply: Value = serde_json::from_str(&run.out).unwrap();
    assert_eq!(reply["ok"], true);
    assert_eq!(reply["value"]["canApply"], true);
    let token = reply["value"]["expectedState"].as_str().unwrap().to_owned();
    assert_eq!(token, state_fingerprint("kwin", &original));
    for changed in [with(&original, 1.25, "normal"), with(&original, 1.0, "180"), with_id(original.clone(), 8)] {
        let mut host = Fake::always(vec![changed]);
        host.managed = Some(dir.0.join("control"));
        let run = invoke(&["--output", "DP-1", "--rotation", "90", "--apply", "--gui-confirm", "--expected-state", &token],
                         &session("kwin", ""), &mut host, &mut Clocked::new(0.0, b"", true));
        assert_eq!(run.code, 1);
        assert_eq!(serde_json::from_str::<Value>(&run.out).unwrap(), json!({"event": "stale"}));
        assert!(host.runs.is_empty());
    }
}

#[test]
fn gui_cannot_apply_without_valid_preview_fingerprint() {
    let invalid = "A".repeat(64);
    for extra in [&[][..], &["--expected-state", "invalid"], &["--expected-state", &invalid]] {
        let mut argv = vec!["--output", "DP-1", "--rotation", "90", "--apply", "--gui-confirm"];
        argv.extend_from_slice(extra);
        let mut host = Fake::states(Vec::new());
        let run = invoke(&argv, &session("kwin", ""), &mut host, &mut Clocked::new(0.0, b"", true));
        assert_eq!(run.code, 2);
        assert!(run.err.contains("error:"));
        assert_eq!(host.observations, 0);
    }
    for argv in [&["--expected-state", "0"][..], &["--rotation", "45"], &["--scale", "big"], &["--unknown"], &["--apply=1"]] {
        let run = invoke(argv, &session("kwin", ""), &mut Fake::states(Vec::new()), &mut Clocked::new(0.0, b"", true));
        assert_eq!(run.code, 2, "{argv:?}");
    }
}

#[test]
fn arguments_follow_argparse() {
    let args = parse_args(&strings(&["--scale=1.5", "--rotation", "270", "--output", "DP-1", "--scale", "2"])).unwrap();
    assert_eq!((args.scale, args.rotation, args.output.as_deref()), (Some(2.0), Some("270"), Some("DP-1")));
    let run = invoke(&["--help"], &session("kwin", ""), &mut Fake::states(Vec::new()), &mut Clocked::new(0.0, b"", true));
    assert_eq!(run.code, 0);
    assert!(run.out.starts_with("usage:"));
}

#[test]
fn preview_requires_single_managed_supported_output() {
    let state = out("DP-1", 1.0, "normal");
    let mut host = Fake::always(Vec::new());
    assert!(apply_reason(&mut host, &session("niri", ""), &[state.clone()]).contains("관리"));
    host.managed = Some(PathBuf::from("/run/control"));
    assert_eq!(apply_reason(&mut host, &session("niri", ""), &[state.clone()]), "");
    assert!(apply_reason(&mut host, &session("niri", ""), &[state.clone(), state.clone()]).contains("하나"));
    assert!(apply_reason(&mut host, &session("hyprland", ""), &[state.clone()]).contains("형식"));
    assert_eq!(apply_reason(&mut host, &session("hyprland", "lua"), &[state]), "");
}

#[test]
fn query_and_dry_plan_without_apply() {
    let state = with_id(out("DP-1", 1.0, "normal"), 3);
    let mut host = Fake::always(vec![state.clone()]);
    let run = invoke(&[], &session("kwin", ""), &mut host, &mut Clocked::new(0.0, b"", true));
    assert_eq!(run.code, 0);
    let value: Value = serde_json::from_str(&run.out).unwrap();
    assert_eq!(value["outputs"], json!([{"name": "DP-1", "scale": 1.0, "rotation": "normal", "id": 3}]));
    assert_eq!(value["canApply"], false);
    assert!(value.get("expectedState").is_none());

    let run = invoke(&["--output", "DP-1", "--scale", "1.5"], &session("kwin", ""), &mut host, &mut Clocked::new(0.0, b"", true));
    assert_eq!(run.code, 0);
    let value: Value = serde_json::from_str(&run.out).unwrap();
    assert_eq!(value["commands"], json!([["kscreen-doctor", "output.3.scale.1.5", "output.3.rotation.normal"]]));
    assert!(host.runs.is_empty());

    let run = invoke(&["--output", "DP-1", "--scale", "3.5"], &session("kwin", ""), &mut host, &mut Clocked::new(0.0, b"", true));
    assert_eq!(run.code, 1);
    assert!(run.err.contains("experimental scale range is 1 to 3"));

    let run = invoke(&["--output", "DP-1", "--scale", "1.5", "--apply"], &session("kwin", ""), &mut host, &mut Clocked::new(0.0, b"", true));
    assert_eq!(run.code, 1);
    assert!(run.err.contains("interactive terminal required"));

    let outside = Session { standalone: false, ..session("kwin", "") };
    assert_eq!(invoke(&[], &outside, &mut host, &mut Clocked::new(0.0, b"", true)).code, 1);
}

#[test]
fn duplicate_inactive_selector_rejected_before_preview_or_apply() {
    let raw = r#"{"outputs":[{"name":"DP-1","id":7,"connected":true,"enabled":true,"scale":1.0,"rotation":1},
                            {"name":"DP-2","id":7,"connected":true,"enabled":false,"scale":1.0,"rotation":1}]}"#;
    let token = "a".repeat(64);
    for argv in [vec!["--preview"], vec!["--output", "DP-1", "--rotation", "90", "--apply", "--gui-confirm", "--expected-state", &token]] {
        let mut host = Fake::new(Box::new(move || parse_outputs("kwin", raw)), Box::new(|_| Ok(String::new())));
        let run = invoke(&argv, &session("kwin", ""), &mut host, &mut Clocked::new(0.0, b"", true));
        assert_eq!(run.code, 1);
        assert_eq!(host.managed_calls, 0);
        assert!(host.runs.is_empty());
    }
}

#[test]
fn malformed_preview_fails_without_write() {
    let mut host = Fake::new(Box::new(|| parse_outputs("kwin", r#"{"outputs":[null]}"#)), Box::new(|_| Ok(String::new())));
    let run = invoke(&["--preview"], &session("kwin", ""), &mut host, &mut Clocked::new(0.0, b"", true));
    assert_eq!(run.code, 1);
    assert_eq!(host.managed_calls, 0);
    assert!(host.runs.is_empty());
    assert!(run.err.starts_with("Output control failed"));
}

// ---- several outputs and advertised modes (Marshmallow compositor) -------------

const WLR_TWO_HEADS: &str = "eDP-1 \"BOE 0x0BCA (eDP-1)\"
  Make: BOE
  Model: 0x0BCA
  Serial: (null)
  Physical size: 290x190 mm
  Enabled: yes
  Modes:
    2256x1504 px, 59.999001 Hz (preferred, current)
    1920x1200 px, 59.999001 Hz
    1280x800 px, 48.000000 Hz
  Position: 0,0
  Transform: normal
  Scale: 1.500000
  Adaptive Sync: disabled
DP-2 \"Dell Inc. DELL U2720Q (DP-2)\"
  Make: Dell Inc.
  Model: DELL U2720Q
  Serial: ABC123
  Enabled: yes
  Modes:
    3840x2160 px, 59.997002 Hz (preferred)
    1920x1080 px, 60.000000 Hz (current)
    1920x1080 px, 50.000000 Hz
  Position: 1504,0
  Transform: 90
  Scale: 1.000000
HDMI-A-1 \"Unknown\"
  Enabled: no
  Modes:
    1920x1080 px, 60.000000 Hz (preferred)
";

fn wlr(name: &str, scale: f64, rotation: &str, mode: &str, modes: &[&str]) -> Output {
    Output { mode: Some(mode.into()), modes: modes.iter().map(|mode| (*mode).to_owned()).collect(), ..out(name, scale, rotation) }
}
fn panel() -> Output {
    Output { make: Some("BOE".into()), model: Some("0x0BCA".into()), position: Some("0x0".into()),
             ..wlr("eDP-1", 1.5, "normal", "2256x1504@59.999001", &["2256x1504@59.999001", "1920x1200@59.999001", "1280x800@48.000000"]) }
}
fn monitor() -> Output {
    Output { make: Some("Dell Inc.".into()), model: Some("DELL U2720Q".into()), serial: Some("ABC123".into()), position: Some("1504x0".into()),
             ..wlr("DP-2", 1.0, "90", "1920x1080@60.000000", &["3840x2160@59.997002", "1920x1080@60.000000", "1920x1080@50.000000"]) }
}

/// A wlr-output-management double: commands change only the named heads,
/// all of them in one configuration.
fn wlr_sim(heads: Vec<Output>) -> (Rc<RefCell<Vec<Output>>>, Fake<'static>) {
    let state = Rc::new(RefCell::new(heads));
    let (seen, applied) = (state.clone(), state.clone());
    let host = Fake::new(
        Box::new(move || Ok(seen.borrow().clone())),
        Box::new(move |command| {
            assert_eq!(command[0], "wlr-randr");
            if command[1] == "--dryrun" {
                return Ok(String::new());
            }
            assert_eq!(command[1], "--output");
            let mut heads = applied.borrow_mut();
            let mut next = heads.clone();
            let mut head = usize::MAX;
            for pair in command[1..].chunks(2) {
                match pair[0].as_str() {
                    "--output" => head = next.iter().position(|head| head.name == pair[1]).expect("unknown head"),
                    "--mode" => next[head].mode = Some(pair[1].strip_suffix("Hz").unwrap().to_owned()),
                    "--scale" => next[head].scale = pair[1].parse().unwrap(),
                    "--transform" => next[head].rotation = super::rotation(&pair[1]).unwrap(),
                    "--pos" => next[head].position = Some(pair[1].replacen(',', "x", 1)),
                    other => panic!("{other}"),
                }
            }
            *heads = next;
            Ok(String::new())
        }),
    );
    (state, host)
}

#[test]
fn wlr_heads_report_identity_and_advertised_modes() {
    let heads = parse_outputs("marshmallow", WLR_TWO_HEADS).unwrap();
    assert_eq!(heads, vec![panel(), monitor()]);
    assert_eq!(heads[1].to_json(), json!({"name": "DP-2", "scale": 1.0, "rotation": "90", "mode": "1920x1080@60.000000",
        "position": "1504x0", "make": "Dell Inc.", "model": "DELL U2720Q", "serial": "ABC123", "modes": ["3840x2160@59.997002", "1920x1080@60.000000", "1920x1080@50.000000"]}));
    // Without exactly one current mode, or with a line that is not a mode,
    // the head stays editable for scale and rotation but offers no mode.
    for modes in ["    1920x1080 px, 60.000000 Hz\n", "    1920x1080 px, 60.000000 Hz (current)\n    1280x720 px, 60.000000 Hz (current)\n",
                  "    1920x1080 px, 60.000000 Hz (current)\n    1920x1080 px, abc Hz\n", "    1920x1080 px, 60.000000 Hz (current\n"] {
        let raw = format!("DP-1\n  Enabled: yes\n  Modes:\n{modes}  Transform: normal\n  Scale: 1.0\n");
        let head = &parse_outputs("marshmallow", &raw).unwrap()[0];
        assert_eq!((head.mode.as_deref(), head.modes.len()), (None, 0), "{modes:?}");
    }
    // Repeated advertisements collapse; display text never carries controls.
    let raw = "DP-1\n  Make: A\u{202e}B\n  Model:  \n  Enabled: yes\n  Modes:\n    1920x1080 px, 60.000000 Hz (current)\n    1920x1080 px, 60.000000 Hz\n  Transform: normal\n  Scale: 1.0\n";
    let head = &parse_outputs("marshmallow", raw).unwrap()[0];
    assert_eq!((head.make.as_deref(), head.model.as_deref(), head.modes.clone()), (None, None, vec!["1920x1080@60.000000".to_owned()]));
    for duplicate in ["  Make: A\n  Make: B\n", "  Model: A\n  Model: B\n", "  Serial: A\n  Serial: B\n", "  Modes:\n    1920x1080 px, 60.000000 Hz (current)\n  Modes:\n"] {
        let raw = format!("DP-1\n  Enabled: yes\n{duplicate}  Transform: normal\n  Scale: 1.0\n");
        assert!(parse_outputs("marshmallow", &raw).is_err(), "{duplicate:?}");
    }
}

#[test]
fn only_marshmallow_selects_an_advertised_mode() {
    let state = panel();
    assert_eq!(plan_change("marshmallow", &state, 1.5, "normal", Some("1920x1200@59.999001"), "").unwrap(),
               vec![strings(&["wlr-randr", "--output", "eDP-1", "--mode", "1920x1200@59.999001Hz", "--scale", "1.5", "--transform", "normal"])]);
    // The current mode is not a change.
    assert_eq!(plan_change("marshmallow", &state, 2.0, "90", Some("2256x1504@59.999001"), "").unwrap(),
               plan("marshmallow", &state, 2.0, "90", "").unwrap());
    for mode in ["1024x768@60.000000", "1920x1200@59.999", "1920x1200@59.999001Hz", "1920x1200"] {
        assert!(plan_change("marshmallow", &state, 1.5, "normal", Some(mode), "").is_err(), "{mode}");
    }
    for backend in ["wayfire", "labwc", "kwin", "hyprland", "niri"] {
        let state = Output { id: Some(1), position: Some("0x0".into()), ..state.clone() };
        assert!(message(plan_change(backend, &state, 1.5, "normal", Some("1920x1200@59.999001"), "lua")).contains("unsupported output mode"), "{backend}");
    }
}

#[test]
fn one_output_among_several_is_changed_and_restored_alone() {
    for keep in [true, false] {
        let (state, mut host) = wlr_sim(vec![panel(), monitor()]);
        let change = Change { scale: 2.0, rotation: "270", mode: None, place: None };
        let kept = transact_change(&mut host, "marshmallow", &monitor(), &[panel()], &change, "", &mut || Ok(keep));
        assert_eq!(kept, Ok(keep));
        let writes: Vec<Vec<String>> = host.writes().into_iter().cloned().collect();
        assert!(writes.iter().all(|command| command[..3] == strings(&["wlr-randr", "--output", "DP-2"])[..]), "{writes:?}");
        assert_eq!(writes.len(), if keep { 1 } else { 2 });
        let expected = if keep { vec![panel(), with(&monitor(), 2.0, "270")] } else { vec![panel(), monitor()] };
        assert_eq!(*state.borrow(), expected);
    }
}

#[test]
fn mode_change_is_confirmed_and_rollback_restores_the_previous_mode() {
    for keep in [true, false] {
        let (state, mut host) = wlr_sim(vec![panel(), monitor()]);
        let change = Change { scale: 1.25, rotation: "normal", mode: Some("1920x1200@59.999001"), place: None };
        assert_eq!(transact_change(&mut host, "marshmallow", &panel(), &[monitor()], &change, "", &mut || Ok(keep)), Ok(keep));
        assert_eq!(host.runs[0], strings(&["wlr-randr", "--dryrun", "--output", "eDP-1", "--mode", "1920x1200@59.999001Hz",
                                           "--scale", "1.25", "--transform", "normal"]));
        let changed = Output { mode: Some("1920x1200@59.999001".into()), scale: 1.25, ..panel() };
        if keep {
            assert_eq!(host.writes().len(), 1);
            assert_eq!(*state.borrow(), vec![changed, monitor()]);
        } else {
            assert_eq!(*host.writes()[1], strings(&["wlr-randr", "--output", "eDP-1", "--mode", "2256x1504@59.999001Hz",
                                                    "--scale", "1.5", "--transform", "normal"]));
            assert_eq!(*state.borrow(), vec![panel(), monitor()]);
        }
    }
    // Rotation alone never names a mode, even on a head that offers several.
    let (_, mut host) = wlr_sim(vec![panel(), monitor()]);
    let change = Change { scale: 1.5, rotation: "90", mode: None, place: None };
    assert_eq!(transact_change(&mut host, "marshmallow", &panel(), &[monitor()], &change, "", &mut decline()), Ok(false));
    assert!(host.runs.iter().all(|command| !command.iter().any(|arg| arg == "--mode")));
}

#[test]
fn a_neighbour_that_changes_stops_the_transaction_and_restores_only_the_chosen_output() {
    // Before any write: the dry run recheck refuses a changed neighbour.
    let (_, mut host) = wlr_sim(vec![panel(), with(&monitor(), 2.0, "90")]);
    let change = Change { scale: 2.0, rotation: "normal", mode: None, place: None };
    assert!(message(transact_change(&mut host, "marshmallow", &panel(), &[monitor()], &change, "", &mut accept())).contains("other active outputs changed"));
    assert!(host.writes().is_empty());

    // With the write: a neighbour that moved with it fails verification, and
    // only the chosen output is put back.
    let (state, mut host) = wlr_sim(vec![panel(), monitor()]);
    let shared = state.clone();
    let act = std::mem::replace(&mut host.act, Box::new(|_| Ok(String::new())));
    let mut act = act;
    host.act = Box::new(move |command| {
        let reply = act(command);
        if command[1] != "--dryrun" && command.iter().any(|arg| arg == "2") {
            shared.borrow_mut()[1].scale = 1.25;
        }
        reply
    });
    let mut asked = false;
    let error = message(transact_change(&mut host, "marshmallow", &panel(), &[monitor()], &change, "", &mut || { asked = true; Ok(true) }));
    assert!(error.contains("other active outputs changed"), "{error}");
    assert!(!asked);
    let writes = host.writes();
    assert_eq!(writes.len(), 2);
    assert_eq!(*writes[1], strings(&["wlr-randr", "--output", "eDP-1", "--scale", "1.5", "--transform", "normal"]));
    assert_eq!(*state.borrow(), vec![panel(), with(&monitor(), 1.25, "90")]);
}

#[test]
fn a_hotplug_during_confirmation_does_not_block_rollback_of_the_chosen_output() {
    let (state, mut host) = wlr_sim(vec![panel()]);
    let plugged = state.clone();
    let change = Change { scale: 2.0, rotation: "normal", mode: None, place: None };
    let mut confirm = move || {
        plugged.borrow_mut().push(monitor());
        Ok(false)
    };
    assert_eq!(transact_change(&mut host, "marshmallow", &panel(), &[], &change, "", &mut confirm), Ok(false));
    assert_eq!(*state.borrow(), vec![panel(), monitor()]);
    // A different monitor on the same connector is never written.
    let (state, mut host) = wlr_sim(vec![panel()]);
    let swapped = state.clone();
    let mut confirm = move || {
        swapped.borrow_mut()[0].model = Some("Other".into());
        Ok(false)
    };
    assert!(message(transact_change(&mut host, "marshmallow", &panel(), &[], &change, "", &mut confirm)).contains("identity"));
    assert_eq!(host.writes().len(), 1);
}

#[test]
fn other_backends_keep_the_one_output_rule() {
    let two = vec![out("DP-1", 1.0, "normal"), out("DP-2", 1.0, "normal")];
    for backend in ["wayfire", "labwc", "kwin", "niri"] {
        let mut host = Fake::always(two.clone());
        host.managed = Some(PathBuf::from("/run/control"));
        assert!(apply_reason(&mut host, &session(backend, ""), &two).contains("하나"), "{backend}");
        assert!(message(transact_change(&mut host, backend, &two[0], &two[1..], &Change { scale: 1.5, rotation: "normal", mode: None, place: None }, "", &mut accept()))
            .contains("exactly one active output"), "{backend}");
        assert!(host.runs.is_empty());
    }
    let mut host = Fake::always(two.clone());
    host.managed = Some(PathBuf::from("/run/control"));
    assert_eq!(apply_reason(&mut host, &session("marshmallow", ""), &two), "");
    assert!(apply_reason(&mut host, &session("marshmallow", ""), &[]).contains("없습니다"));
}

#[test]
fn preview_fingerprints_every_output_and_apply_refuses_a_stale_neighbour() {
    let dir = TestDir::new();
    let mut host = Fake::always(vec![panel(), monitor()]);
    host.managed = Some(dir.0.join("control"));
    let run = invoke(&["--preview"], &session("marshmallow", ""), &mut host, &mut Clocked::new(0.0, b"", true));
    assert_eq!(run.code, 0, "{}", run.err);
    let reply: Value = serde_json::from_str(&run.out).unwrap();
    assert_eq!((reply["value"]["canApply"].clone(), reply["value"]["canChangeMode"].clone()), (json!(true), json!(true)));
    assert_eq!(reply["value"]["outputs"], json!([panel().to_json(), monitor().to_json()]));
    let token = reply["value"]["expectedState"].as_str().unwrap().to_owned();
    assert_eq!(token, states_fingerprint("marshmallow", &[monitor(), panel()]));
    assert_ne!(token, states_fingerprint("marshmallow", &[panel()]));
    // A change to the output that is not being edited still invalidates it.
    for neighbour in [with(&monitor(), 2.0, "90"), Output { mode: Some("1920x1080@50.000000".into()), ..monitor() }] {
        let mut host = Fake::lists(vec![vec![panel(), monitor()], vec![panel(), neighbour]]);
        host.managed = Some(dir.0.join("control"));
        let run = invoke(&["--output", "eDP-1", "--rotation", "90", "--apply", "--gui-confirm", "--expected-state", &token],
                         &session("marshmallow", ""), &mut host, &mut Clocked::new(0.0, b"", true));
        assert_eq!(run.code, 1);
        assert_eq!(serde_json::from_str::<Value>(&run.out).unwrap(), json!({"event": "stale"}));
        assert!(host.runs.is_empty());
    }
    // Other backends never advertise mode changes.
    let mut host = Fake::always(vec![panel()]);
    host.managed = Some(dir.0.join("control"));
    let run = invoke(&["--preview"], &session("wayfire", ""), &mut host, &mut Clocked::new(0.0, b"", true));
    assert_eq!(serde_json::from_str::<Value>(&run.out).unwrap()["value"]["canChangeMode"], false);
}

#[test]
fn gui_apply_changes_the_chosen_output_and_mode() {
    let dir = TestDir::new();
    let token = states_fingerprint("marshmallow", &[panel(), monitor()]);
    for (answer, last) in [(&b"KEEP\n"[..], "kept"), (b"REVERT\n", "reverted")] {
        let (state, mut host) = wlr_sim(vec![panel(), monitor()]);
        host.managed = Some(dir.0.join("control"));
        let mut wait = Clocked::new(0.0, answer, false);
        let run = invoke(&["--output", "DP-2", "--mode", "1920x1080@50.000000", "--apply", "--gui-confirm", "--expected-state", &token],
                         &session("marshmallow", ""), &mut host, &mut wait);
        assert_eq!(run.code, 0, "{}", run.err);
        let events: Vec<Value> = run.out.lines().map(|line| serde_json::from_str(line).unwrap()).collect();
        assert_eq!(events[0], json!({"event": "pending", "seconds": 15, "output": "DP-2", "transform": "90", "scale": 1.0, "mode": "1920x1080@50.000000"}));
        assert_eq!(events[1], json!({"event": last}));
        let changed = Output { mode: Some("1920x1080@50.000000".into()), ..monitor() };
        assert_eq!(*state.borrow(), vec![panel(), if last == "kept" { changed } else { monitor() }]);
        assert!(host.writes().iter().all(|command| command[2] == "DP-2"));
    }
    // Only a mode this output advertised, and never on another backend.
    for (backend, argv) in [("marshmallow", ["--output", "DP-2", "--mode", "2256x1504@59.999001"]),
                            ("wayfire", ["--output", "DP-2", "--mode", "1920x1080@50.000000"])] {
        let mut host = Fake::always(vec![monitor()]);
        let run = invoke(&argv, &session(backend, ""), &mut host, &mut Clocked::new(0.0, b"", true));
        assert_eq!(run.code, 1, "{backend}");
        assert!(run.err.contains("advertises"), "{}", run.err);
        assert!(host.runs.is_empty());
    }
    for mode in ["1920x1080", "1920x1080@60Hz", "-1x5@60", "1920x1080@60;reboot"] {
        let run = invoke(&["--output", "DP-2", "--mode", mode], &session("marshmallow", ""), &mut Fake::states(Vec::new()), &mut Clocked::new(0.0, b"", true));
        assert_eq!(run.code, 2, "{mode}");
    }
}

// ---- arrangement (Marshmallow compositor) ---------------------------------------

fn at(state: &Output, position: &str) -> Output {
    Output { position: Some(position.into()), ..state.clone() }
}
fn place(side: Side, anchor: &str) -> Change<'_> {
    Change { scale: 1.0, rotation: "90", mode: None, place: Some(Place { side, anchor }) }
}
fn screen(name: &str, mode: &str, position: &str) -> Output {
    Output { mode: Some(mode.into()), modes: vec![mode.into()], position: Some(position.into()), ..out(name, 1.0, "normal") }
}

#[test]
fn wlr_positions_are_read_for_the_marshmallow_compositor_only() {
    assert_eq!(parse_outputs("marshmallow", WLR_TWO_HEADS).unwrap()[1].position.as_deref(), Some("1504x0"));
    for backend in ["wayfire", "labwc"] {
        assert!(parse_outputs(backend, WLR_TWO_HEADS).unwrap().iter().all(|head| head.position.is_none()), "{backend}");
    }
    // An unreadable position withholds placement but keeps the output.
    for position in ["-20,40", "1,2,3", "x,0", "99999999,0", "1.5,0", ""] {
        let raw = format!("DP-1\n  Enabled: yes\n  Position: {position}\n  Transform: normal\n  Scale: 1.0\n");
        let head = &parse_outputs("marshmallow", &raw).unwrap()[0];
        assert_eq!(head.position.as_deref(), if position == "-20,40" { Some("-20x40") } else { None }, "{position:?}");
    }
    assert!(parse_outputs("marshmallow", "DP-1\n  Enabled: yes\n  Position: 0,0\n  Position: 9,9\n  Transform: normal\n  Scale: 1.0\n").is_err());
}

#[test]
fn logical_rectangles_follow_mode_scale_and_rotation() {
    assert_eq!(logical_rect(&panel()), Some((0, 0, 1504, 1003)));
    assert_eq!(logical_rect(&monitor()), Some((1504, 0, 1080, 1920)));
    assert_eq!(logical_rect(&Output { scale: 1.75, ..screen("DP-3", "2560x1440@60.000000", "7x9") }), Some((7, 9, 1463, 823)));
    assert_eq!(logical_rect(&Output { rotation: "270", scale: 2.0, ..screen("DP-3", "2560x1440@60.000000", "0x0") }), Some((0, 0, 720, 1280)));
    for state in [Output { mode: None, ..panel() }, Output { position: None, ..panel() }, Output { position: Some("0,0".into()), ..panel() }] {
        assert_eq!(logical_rect(&state), None);
    }
}

#[test]
fn layouts_must_not_overlap_and_must_stay_contiguous_from_the_origin() {
    assert_eq!(layout_problem(&[(0, 0, 1504, 1003), (1504, 0, 1080, 1920)]), None);
    assert_eq!(layout_problem(&[(0, 0, 100, 100), (0, 100, 100, 100), (100, 150, 50, 50)]), None);
    assert!(layout_problem(&[(0, 0, 1504, 1003), (1503, 0, 1080, 1920)]).unwrap().contains("overlap"));
    assert!(layout_problem(&[(0, 0, 1504, 1003), (1505, 0, 1080, 1920)]).unwrap().contains("touch"));
    // Corners alone do not join two screens.
    assert!(layout_problem(&[(0, 0, 100, 100), (100, 100, 100, 100)]).unwrap().contains("touch"));
    assert!(layout_problem(&[(-1, 0, 100, 100), (99, 0, 100, 100)]).unwrap().contains("non-negative"));
    assert!(layout_problem(&[(0, 0, 100, 100), (100, 0, 0, 100)]).is_some());
    assert!(layout_problem(&[(0, 0, 100, 100), (100, 0, 70000, 100), (70100, 0, 10, 10)]).unwrap().contains("limit"));
}

#[test]
fn placement_is_edge_aligned_and_starts_the_layout_at_the_origin() {
    let cases = [
        (Side::Left, "0x0", "1080x0"),
        (Side::Right, "1504x0", "0x0"),
        (Side::Above, "0x0", "0x1920"),
        (Side::Below, "0x1003", "0x0"),
    ];
    for (side, chosen, anchor) in cases {
        let (target, others) = arrange(&monitor(), &[panel()], Place { side, anchor: "eDP-1" }).unwrap();
        assert_eq!((target, others), (at(&monitor(), chosen), vec![at(&panel(), anchor)]), "{side:?}");
    }
    // The chosen output's new size counts: at 200% the monitor is 540 wide.
    let (target, others) = arrange(&with(&monitor(), 2.0, "90"), &[panel()], Place { side: Side::Left, anchor: "eDP-1" }).unwrap();
    assert_eq!((target.position.as_deref(), others[0].position.as_deref()), (Some("0x0"), Some("540x0")));
    // Three screens: a move that would strand or cover another is refused.
    let a = screen("A", "1000x1000@60.000000", "0x0");
    let b = screen("B", "1000x1000@60.000000", "1000x0");
    let c = screen("C", "1000x1000@60.000000", "2000x0");
    assert!(message(arrange(&b, &[a.clone(), c.clone()], Place { side: Side::Below, anchor: "A" })).contains("touch"));
    let wide = screen("C", "2000x500@60.000000", "0x1000");
    assert!(message(arrange(&b, &[a.clone(), wide], Place { side: Side::Below, anchor: "A" })).contains("overlap"));
    assert_eq!(arrange(&c, &[a.clone(), b.clone()], Place { side: Side::Above, anchor: "A" }).unwrap().1,
               vec![at(&a, "0x1000"), at(&b, "1000x1000")]);
    // The anchor must be another output whose size is known.
    assert!(message(arrange(&monitor(), &[panel()], Place { side: Side::Left, anchor: "DP-9" })).contains("beside another"));
    assert!(message(arrange(&monitor(), &[Output { mode: None, ..panel() }], Place { side: Side::Left, anchor: "eDP-1" })).contains("mode and position"));
}

#[test]
fn placement_is_one_write_and_rollback_restores_every_moved_position() {
    for keep in [true, false] {
        let (state, mut host) = wlr_sim(vec![panel(), monitor()]);
        assert_eq!(transact_change(&mut host, "marshmallow", &monitor(), &[panel()], &place(Side::Left, "eDP-1"), "", &mut || Ok(keep)), Ok(keep));
        assert_eq!(host.runs[0], strings(&["wlr-randr", "--dryrun", "--output", "DP-2", "--scale", "1", "--transform", "90",
                                           "--pos", "0,0", "--output", "eDP-1", "--pos", "1080,0"]));
        let writes: Vec<Vec<String>> = host.writes().into_iter().cloned().collect();
        assert_eq!(writes[0], host.runs[0].iter().filter(|arg| *arg != "--dryrun").cloned().collect::<Vec<_>>());
        if keep {
            assert_eq!(writes.len(), 1);
            assert_eq!(*state.borrow(), vec![at(&panel(), "1080x0"), at(&monitor(), "0x0")]);
        } else {
            assert_eq!(writes[1], strings(&["wlr-randr", "--output", "DP-2", "--scale", "1", "--transform", "90",
                                            "--pos", "1504,0", "--output", "eDP-1", "--pos", "0,0"]));
            assert_eq!(*state.borrow(), vec![panel(), monitor()]);
        }
    }
    // Placement with a new scale, rolled back to the old scale and position.
    let (state, mut host) = wlr_sim(vec![panel(), monitor()]);
    let change = Change { scale: 2.0, ..place(Side::Below, "eDP-1") };
    assert_eq!(transact_change(&mut host, "marshmallow", &monitor(), &[panel()], &change, "", &mut decline()), Ok(false));
    assert_eq!(*host.writes()[0], strings(&["wlr-randr", "--output", "DP-2", "--scale", "2", "--transform", "90", "--pos", "0,1003"]));
    assert_eq!(*state.borrow(), vec![panel(), monitor()]);
    // Already where it was asked to be: nothing is written.
    let (_, mut host) = wlr_sim(vec![panel(), monitor()]);
    assert_eq!(transact_change(&mut host, "marshmallow", &monitor(), &[panel()], &place(Side::Right, "eDP-1"), "", &mut decline()), Ok(true));
    assert!(host.runs.is_empty());
}

#[test]
fn rollback_skips_an_unplugged_neighbour_and_never_overwrites_a_moved_one() {
    // Unplugged while the confirmation was showing: only the chosen output
    // goes back.
    let (state, mut host) = wlr_sim(vec![panel(), monitor()]);
    let shared = state.clone();
    let mut confirm = move || {
        shared.borrow_mut().remove(0);
        Ok(false)
    };
    assert_eq!(transact_change(&mut host, "marshmallow", &monitor(), &[panel()], &place(Side::Left, "eDP-1"), "", &mut confirm), Ok(false));
    assert_eq!(*host.writes()[1], strings(&["wlr-randr", "--output", "DP-2", "--scale", "1", "--transform", "90", "--pos", "1504,0"]));
    assert_eq!(*state.borrow(), vec![monitor()]);
    // Moved by someone else: neither output is written again.
    let (state, mut host) = wlr_sim(vec![panel(), monitor()]);
    let shared = state.clone();
    let mut confirm = move || {
        shared.borrow_mut()[0].position = Some("1080x500".into());
        Ok(false)
    };
    let error = message(transact_change(&mut host, "marshmallow", &monitor(), &[panel()], &place(Side::Left, "eDP-1"), "", &mut confirm));
    assert!(error.contains("automatic rollback skipped"), "{error}");
    assert_eq!(host.writes().len(), 1);
    assert_eq!(*state.borrow(), vec![at(&panel(), "1080x500"), at(&monitor(), "0x0")]);
    // A neighbour that did not move with the write fails verification, and
    // the chosen output and the moved neighbour are put back.
    let (state, mut host) = wlr_sim(vec![panel(), monitor()]);
    let shared = state.clone();
    let mut act = std::mem::replace(&mut host.act, Box::new(|_| Ok(String::new())));
    host.act = Box::new(move |command| {
        let reply = act(command);
        if command[1] != "--dryrun" && command.iter().any(|arg| arg == "1080,0") {
            shared.borrow_mut()[0].position = Some("0x0".into());
        }
        reply
    });
    assert!(message(transact_change(&mut host, "marshmallow", &monitor(), &[panel()], &place(Side::Left, "eDP-1"), "", &mut accept()))
        .contains("other active outputs changed"));
    assert_eq!(*state.borrow(), vec![panel(), monitor()]);
}

#[test]
fn only_the_marshmallow_compositor_places_outputs() {
    for backend in ["wayfire", "labwc", "kwin", "hyprland"] {
        assert!(message(change_layout(backend, &monitor(), &[panel()], &place(Side::Left, "eDP-1"))).contains("placement"), "{backend}");
        let moved = at(&panel(), "1080x0");
        assert!(message(change_commands(backend, &monitor(), &monitor(), &[panel()], &[moved], "lua")).contains("placement"), "{backend}");
    }
    let mut host = Fake::always(vec![out("DP-1", 1.0, "normal")]);
    assert!(message(transact_change(&mut host, "niri", &out("DP-1", 1.0, "normal"), &[], &place(Side::Left, "DP-2"), "", &mut accept())).contains("placement"));
    assert!(host.runs.is_empty());
}

#[test]
fn command_line_places_one_output_beside_another() {
    let args = parse_args(&strings(&["--output", "DP-2", "--place", "left:eDP-1"])).unwrap();
    assert_eq!(args.place, Some((Side::Left, "eDP-1".to_owned())));
    for bad in ["left", "middle:eDP-1", "left:", "left:DP 1", "LEFT:eDP-1", "left:eDP-1;reboot"] {
        let run = invoke(&["--output", "DP-2", "--place", bad], &session("marshmallow", ""), &mut Fake::states(Vec::new()), &mut Clocked::new(0.0, b"", true));
        assert_eq!(run.code, 2, "{bad}");
    }
    // Preview says whether placement is possible.
    let dir = TestDir::new();
    for (backend, heads, expected) in [("marshmallow", vec![panel(), monitor()], true), ("marshmallow", vec![panel()], false),
                                       ("marshmallow", vec![panel(), Output { position: None, ..monitor() }], false),
                                       ("wayfire", vec![panel(), monitor()], false)] {
        let mut host = Fake::always(heads);
        host.managed = Some(dir.0.join("control"));
        let run = invoke(&["--preview"], &session(backend, ""), &mut host, &mut Clocked::new(0.0, b"", true));
        assert_eq!(serde_json::from_str::<Value>(&run.out).unwrap()["value"]["canArrange"], json!(expected), "{backend}");
    }
    // The dry plan names the write and every resulting position.
    let mut host = Fake::always(vec![panel(), monitor()]);
    let run = invoke(&["--output", "DP-2", "--place", "above:eDP-1"], &session("marshmallow", ""), &mut host, &mut Clocked::new(0.0, b"", true));
    assert_eq!(run.code, 0, "{}", run.err);
    let value: Value = serde_json::from_str(&run.out).unwrap();
    assert_eq!(value["commands"], json!([["wlr-randr", "--output", "DP-2", "--scale", "1", "--transform", "90", "--pos", "0,0",
                                         "--output", "eDP-1", "--pos", "0,1920"]]));
    assert_eq!((value["place"].clone(), value["positions"].clone()), (json!("above:eDP-1"), json!({"DP-2": "0x0", "eDP-1": "0x1920"})));
    assert!(host.runs.is_empty());
    // Never beside itself, an unknown output, or on another backend.
    for (backend, argv) in [("marshmallow", ["--output", "DP-2", "--place", "left:DP-2"]), ("marshmallow", ["--output", "DP-2", "--place", "left:HDMI-A-1"]),
                            ("wayfire", ["--output", "DP-2", "--place", "left:eDP-1"])] {
        let mut host = Fake::always(vec![panel(), monitor()]);
        let run = invoke(&argv, &session(backend, ""), &mut host, &mut Clocked::new(0.0, b"", true));
        assert_eq!(run.code, 1, "{argv:?}");
        assert!(run.err.contains("beside another active output"), "{}", run.err);
    }
    // An impossible layout is refused before any write.
    let a = screen("A", "1000x1000@60.000000", "0x0");
    let b = screen("B", "1000x1000@60.000000", "1000x0");
    let c = screen("C", "1000x1000@60.000000", "2000x0");
    let mut host = Fake::always(vec![a, b, c]);
    let run = invoke(&["--output", "B", "--place", "below:A"], &session("marshmallow", ""), &mut host, &mut Clocked::new(0.0, b"", true));
    assert_eq!(run.code, 1);
    assert!(run.err.contains("touch"), "{}", run.err);
    assert!(host.runs.is_empty());
}

#[test]
fn gui_apply_places_the_chosen_output_and_names_the_placement() {
    let dir = TestDir::new();
    let token = states_fingerprint("marshmallow", &[panel(), monitor()]);
    for (answer, last) in [(&b"KEEP\n"[..], "kept"), (b"REVERT\n", "reverted")] {
        let (state, mut host) = wlr_sim(vec![panel(), monitor()]);
        host.managed = Some(dir.0.join("control"));
        let mut wait = Clocked::new(0.0, answer, false);
        let run = invoke(&["--output", "DP-2", "--place", "left:eDP-1", "--apply", "--gui-confirm", "--expected-state", &token],
                         &session("marshmallow", ""), &mut host, &mut wait);
        assert_eq!(run.code, 0, "{}", run.err);
        let events: Vec<Value> = run.out.lines().map(|line| serde_json::from_str(line).unwrap()).collect();
        assert_eq!(events[0], json!({"event": "pending", "seconds": 15, "output": "DP-2", "transform": "90", "scale": 1.0, "place": "left:eDP-1"}));
        assert_eq!(events[1], json!({"event": last}));
        let expected = if last == "kept" { vec![at(&panel(), "1080x0"), at(&monitor(), "0x0")] } else { vec![panel(), monitor()] };
        assert_eq!(*state.borrow(), expected);
    }
    // A neighbour moved since the preview makes the request stale.
    let mut host = Fake::lists(vec![vec![panel(), monitor()], vec![at(&panel(), "0x1920"), monitor()]]);
    host.managed = Some(dir.0.join("control"));
    let run = invoke(&["--output", "DP-2", "--place", "left:eDP-1", "--apply", "--gui-confirm", "--expected-state", &token],
                     &session("marshmallow", ""), &mut host, &mut Clocked::new(0.0, b"", true));
    assert_eq!(run.code, 1);
    assert_eq!(serde_json::from_str::<Value>(&run.out).unwrap(), json!({"event": "stale"}));
    assert!(host.runs.is_empty());
}

// ---- remembered settings (--restore) --------------------------------------------

#[test]
fn wlr_serial_identifies_a_monitor_when_it_is_reported() {
    let heads = parse_outputs("marshmallow", WLR_TWO_HEADS).unwrap();
    // wlr-randr prints "(null)" for a panel without a serial: no identity.
    assert_eq!((heads[0].serial.as_deref(), heads[1].serial.as_deref()), (None, Some("ABC123")));
    assert!(heads[0].to_json().get("serial").is_none());
    for (line, serial) in [("  Serial: 0x01010101\n", Some("0x01010101")), ("  Serial:   \n", None),
                           ("  Serial: A\u{202e}B\n", None), ("", None)] {
        let raw = format!("DP-1\n  Make: A\n  Model: B\n{line}  Enabled: yes\n  Transform: normal\n  Scale: 1.0\n");
        assert_eq!(parse_outputs("marshmallow", &raw).unwrap()[0].serial.as_deref(), serial, "{line:?}");
    }
    // Another monitor of the same model on the same connector is not the
    // monitor that was observed: never write or restore its settings.
    let other = Output { serial: Some("XYZ789".into()), ..monitor() };
    assert!(check_identity("marshmallow", &monitor(), &other).is_err());
    assert!(check_identity("marshmallow", &monitor(), &monitor()).is_ok());
}

#[test]
fn restore_flag_requires_the_gui_confirmation_path() {
    let token = "a".repeat(64);
    let args = parse_args(&strings(&["--output", "DP-2", "--mode", "1920x1080@50.000000", "--apply", "--gui-confirm", "--restore", "--expected-state", &token])).unwrap();
    assert!(args.restore && args.gui_confirm);
    for argv in [vec!["--output", "DP-2", "--scale", "2", "--restore"], vec!["--output", "DP-2", "--scale", "2", "--apply", "--restore"],
                 vec!["--output", "DP-2", "--scale", "2", "--apply", "--gui-confirm", "--restore=1", "--expected-state", &token]] {
        assert!(parse_args(&strings(&argv)).is_err(), "{argv:?}");
    }
}

#[test]
fn restore_answer_keeps_unless_revert_arrives_in_time() {
    let never = || false;
    // Silence until the deadline keeps the remembered settings.
    let mut wait = Clocked::new(100.0, b"", true);
    assert_eq!(read_restore_answer(&mut wait, 0, 15.0, &never), Ok(true));
    for (input, open, kept) in [(&b"REVERT\n"[..], true, false), (b"KEEP\n", true, true), (b"REVERT\r\n", true, false),
                                (b"", false, false), (b"garbage\n", true, false)] {
        let mut wait = Clocked::new(100.0, input, open);
        assert_eq!(read_restore_answer(&mut wait, 0, 15.0, &never), Ok(kept), "{input:?} open={open}");
    }
    // A revert that is only read after the deadline is too late.
    let mut wait = Clocked::new(100.0, b"REVERT\n", true);
    wait.on_wait = Box::new(|clock, _, ready| {
        *clock += 20.0;
        ready
    });
    assert_eq!(read_restore_answer(&mut wait, 0, 15.0, &never), Ok(true));
    let mut wait = Clocked::new(100.0, b"", true);
    assert_eq!(read_restore_answer(&mut wait, 0, 15.0, &|| true), Err(Fail::Interrupted));
}

#[test]
fn gui_restore_reapplies_without_asking_and_reverts_on_request() {
    let dir = TestDir::new();
    let token = states_fingerprint("marshmallow", &[panel(), monitor()]);
    let argv = ["--output", "DP-2", "--mode", "1920x1080@50.000000", "--scale", "1.5", "--place", "left:eDP-1",
                "--apply", "--gui-confirm", "--restore", "--expected-state", &token];
    for (answer, open, last) in [(&b""[..], true, "kept"), (b"REVERT\n", true, "reverted"), (b"", false, "reverted")] {
        let (state, mut host) = wlr_sim(vec![panel(), monitor()]);
        host.managed = Some(dir.0.join("control"));
        let mut wait = Clocked::new(0.0, answer, open);
        let run = invoke(&argv, &session("marshmallow", ""), &mut host, &mut wait);
        assert_eq!(run.code, 0, "{}", run.err);
        let events: Vec<Value> = run.out.lines().map(|line| serde_json::from_str(line).unwrap()).collect();
        assert_eq!(events[0], json!({"event": "pending", "seconds": 15, "restore": true, "output": "DP-2", "transform": "90",
                                     "scale": 1.5, "mode": "1920x1080@50.000000", "place": "left:eDP-1"}));
        assert_eq!(events[1], json!({"event": last}));
        if last == "kept" {
            let heads = state.borrow();
            assert_eq!((heads[1].mode.as_deref(), heads[1].scale, heads[1].position.as_deref()), (Some("1920x1080@50.000000"), 1.5, Some("0x0")));
            assert_eq!(heads[0].position.as_deref(), Some("720x0"));
        } else {
            assert_eq!(*state.borrow(), vec![panel(), monitor()]);
        }
    }
    // A remembered size that would now cover the neighbour is refused before any write.
    let (state, mut host) = wlr_sim(vec![panel(), monitor()]);
    host.managed = Some(dir.0.join("control"));
    let run = invoke(&["--output", "eDP-1", "--scale", "1", "--apply", "--gui-confirm", "--restore", "--expected-state", &token],
                     &session("marshmallow", ""), &mut host, &mut Clocked::new(0.0, b"", true));
    assert_eq!(run.code, 1);
    assert!(run.err.contains("overlap"), "{}", run.err);
    assert!(host.writes().is_empty());
    assert_eq!(*state.borrow(), vec![panel(), monitor()]);
    // Safe mode and the other backends never re-apply remembered settings.
    for session in [Session { safe_mode: true, ..session("marshmallow", "") }, session("wayfire", "")] {
        let (state, mut host) = wlr_sim(vec![monitor()]);
        host.managed = Some(dir.0.join("control"));
        let token = states_fingerprint(&session.backend, &[monitor()]);
        let run = invoke(&["--output", "DP-2", "--scale", "1.5", "--apply", "--gui-confirm", "--restore", "--expected-state", &token],
                         &session, &mut host, &mut Clocked::new(0.0, b"", true));
        assert_eq!(run.code, 1, "{}", session.backend);
        assert!(run.err.contains("remembered"), "{}", run.err);
        assert!(host.writes().is_empty());
        assert_eq!(*state.borrow(), vec![monitor()]);
    }
}
