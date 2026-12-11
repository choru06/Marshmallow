import sys, pathlib
p = pathlib.Path(sys.argv[1]) / "compositor/tests/headless/shift_drag.rs"
s = p.read_text()
old = """        assert!(
            Instant::now() < deadline,
            "{change} at {point:?}: expected {expected:?}, got {actual:?}"
        );"""
new = """        if Instant::now() >= deadline {
            let _ = std::fs::create_dir_all("/tmp/diag");
            let name = change.replace(' ', "_");
            let _ = Command::new("import").args(["-window", "root", &format!("/tmp/diag/{name}-root.png")]).status();
            let _ = Command::new("import").args(["-window", host_window, &format!("/tmp/diag/{name}-host.png")]).status();
            let _ = Command::new("sh").args(["-c", &format!("xwininfo -root -tree > /tmp/diag/{name}-tree.txt 2>&1")]).status();
        }
        assert!(
            Instant::now() < deadline,
            "{change} at {point:?}: expected {expected:?}, got {actual:?}"
        );"""
assert old in s, "pattern"
p.write_text(s.replace(old, new))
h = pathlib.Path(sys.argv[1]) / "compositor/tests/headless.rs"
t = h.read_text()
t = t.replace('.env("RUST_LOG", "warn")', '.env("RUST_LOG", "info")', 1)
h.write_text(t)
