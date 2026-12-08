// SPDX-License-Identifier: GPL-3.0-or-later
//! Real headless server and CLI: isolate both runtime and config directories.
#![allow(clippy::unwrap_used)]
use std::{fs,os::unix::fs::PermissionsExt,path::PathBuf,process::{Child,Command,Stdio},thread,time::{Duration,Instant}};
struct Session { child:Child, root:PathBuf }
impl Drop for Session {
    fn drop(&mut self) { let _=self.child.kill();let _=self.child.wait();let _=fs::remove_dir_all(&self.root); }
}
impl Session {
    fn start(enabled:bool)->Self {
        let root=std::env::temp_dir().join(format!("mm-group-control-{}-{}",std::process::id(),
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        fs::create_dir_all(root.join("config/marshmallow")).unwrap();
        fs::create_dir(root.join("runtime")).unwrap();
        fs::set_permissions(root.join("runtime"),fs::Permissions::from_mode(0o700)).unwrap();
        fs::write(root.join("config/marshmallow/compositor.toml"),format!(
            "snap_group_session = true\nsnap_group_control = {enabled}\nsnap_group_profiles = [\"creative\"]\n")).unwrap();
        let child=Command::new(env!("CARGO_BIN_EXE_marshmallow-compositor"))
            .args(["--backend","headless","--socket","wayland-test","--no-autostart","--exit-after","15"])
            .env("XDG_RUNTIME_DIR",root.join("runtime")).env("XDG_CONFIG_HOME",root.join("config"))
            .env_remove("WAYLAND_DISPLAY").env_remove("WAYLAND_SOCKET").stdin(Stdio::null()).spawn().unwrap();
        let session=Self{child,root};
        let until=Instant::now()+Duration::from_secs(5);
        while !session.root.join("runtime/wayland-test").exists() {
            assert!(Instant::now()<until,"compositor socket unavailable");
            thread::sleep(Duration::from_millis(20));
        }
        session
    }
    fn cli(&self,args:&[&str])->String {
        let output=Command::new(env!("CARGO_BIN_EXE_marshmallow-compositor"))
            .arg("--group-control").args(args)
            .env("XDG_RUNTIME_DIR",self.root.join("runtime"))
            .env("WAYLAND_DISPLAY","wayland-test").env_remove("WAYLAND_SOCKET")
            .output().unwrap();
        assert!(output.status.success());
        String::from_utf8(output.stdout).unwrap()
    }
}
#[test]
fn control_is_opt_in_and_rejects_stale_session_and_missing_profile() {
    let off=Session::start(false);
    assert!(off.cli(&["inspect","creative"]).contains("control-unavailable"));
    drop(off);
    let session=Session::start(true);
    let reply=session.cli(&["inspect","creative"]);
    assert!(reply.contains("\"ok\":true"),"{reply}");
    assert!(reply.contains("\"workspace\":1"));
    assert!(reply.contains("\"count\":0"));
    assert!(reply.contains("\"revision\":\"missing\""));
    let epoch=reply.split("\"epoch\":\"").nth(1).unwrap().split('"').next().unwrap();
    assert_eq!(epoch.len(),16);
    assert!(session.cli(&["inspect","unknown"]).contains("unknown-profile"));
    assert!(session.cli(&["restore","creative","2","","missing",epoch]).contains("stale-workspace"));
    let old=if epoch=="0000000000000000" {"1111111111111111"} else {"0000000000000000"};
    assert!(session.cli(&["restore","creative","1","","missing",old]).contains("stale-session"));
    assert!(session.cli(&["restore","creative","1","","missing",epoch]).contains("missing-profile"));
    thread::sleep(Duration::from_millis(300));
    assert!(session.cli(&["auto-start","creative","1","","missing",epoch]).contains("missing-profile"));
    assert!(session.cli(&["auto-poll","creative","1","0000000000000001","missing",epoch]).contains("auto-ended"));
}
