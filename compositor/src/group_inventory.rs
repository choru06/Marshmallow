// SPDX-License-Identifier: GPL-3.0-or-later
//! Read-only shell inventory. No Wayland connection, file writes or launches.
use std::{fs, io, path::Path};
use smithay::input::keyboard::xkb;
use crate::{config::{self, Action, Config, KeyCombo}, group_session::{self, Snapshot},
    wm::{geometry::{snap_rect, SizeLimits, SnapSide}, snap_assist::Rect}};

// Only JSON strings need escaping; all other fields are numeric, boolean or
// fixed tokens. Do not include config error contents or executable argv.
pub(crate) fn quoted(value:&str)->String {
    let mut out=String::from("\"");
    for ch in value.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            c if (c as u32)<32 => out.push_str(&format!("\\u{:04x}",c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn chord(combo:&KeyCombo)->String {
    let mut parts=Vec::new();
    let m=combo.modifiers;
    if m.logo { parts.push("Super".to_owned()); }
    if m.ctrl { parts.push("Ctrl".to_owned()); }
    if m.alt { parts.push("Alt".to_owned()); }
    if m.shift { parts.push("Shift".to_owned()); }
    parts.push(xkb::keysym_get_name(combo.keysym));
    parts.join("+")
}

fn keys(config:&Config, action:&Action)->String {
    let labels:Vec<_>=config.bindings.iter().filter(|binding| &binding.action==action)
        .map(|binding| chord(&binding.combo)).filter(|label| !label.is_empty() && label.len()<=128)
        .take(16).map(|label| quoted(&label)).collect();
    format!("[{}]",labels.join(","))
}

fn bounds(side:SnapSide)->Option<[u16;4]> {
    if matches!(side,SnapSide::Viewport(_)) { return None; }
    // Inventory bounds are a normalized preview only. Persistence retains
    // exact thirds/grid fractions so restore never uses these rounded edges.
    let rect=snap_rect(Rect::new((0,0).into(),(10000,10000).into()),side,SizeLimits::default())?;
    Some([rect.loc.x as u16,rect.loc.y as u16,
        (rect.loc.x+rect.size.w) as u16,(rect.loc.y+rect.size.h) as u16])
}

pub(crate) fn read_snapshot(path:&Path)->(&'static str,Option<Snapshot>) {
    match fs::symlink_metadata(path) {
        Err(e) if e.kind()==io::ErrorKind::NotFound => ("missing",None),
        Err(_) => ("invalid",None),
        Ok(_) => match group_session::load(path) {
            Ok(snapshot)=>("saved",Some(snapshot)),
            Err(_)=>("invalid",None),
        }
    }
}

fn row(config:&Config, path:&Path, name:Option<&str>)->String {
    let (status,snapshot)=read_snapshot(path);
    let revision=snapshot.as_ref().map_or_else(||status.to_owned(),group_session::revision);
    let (save,restore,launch)=match name {
        None=>(Action::SnapGroupSaveSession,Action::SnapGroupRestoreSession,None),
        Some(n)=>(Action::SnapGroupSaveProfile(n.into()),Action::SnapGroupRestoreProfile(n.into()),
            Some(Action::SnapGroupLaunchProfile(n.into()))),
    };
    let allowed=name.and_then(|n|config.snap_group_launch.get(n));
    let workspace=snapshot.as_ref().map_or(0,|s|s.workspace);
    let members:Vec<_>=snapshot.iter().flat_map(|s|s.members.iter()).filter_map(|m| {
        let [l,t,r,b]=bounds(m.side)?;
        Some(format!("{{\"appId\":{},\"bounds\":[{l},{t},{r},{b}],\"allowed\":{}}}",
            quoted(&m.app_id),allowed.is_some_and(|a|a.contains_key(&m.app_id))))
    }).collect();
    let launch_keys=launch.filter(|_|allowed.is_some()).map_or("[]".into(),|a|keys(config,&a));
    format!("{{\"name\":{},\"status\":\"{status}\",\"workspace\":{workspace},\"members\":[{}],\"save\":{},\"launch\":{},\"restore\":{},\"revision\":{}}}",
        quoted(name.unwrap_or("")),members.join(","),keys(config,&save),launch_keys,keys(config,&restore),quoted(&revision))
}

fn inventory(config:&Config, base:&Path)->String {
    if !config.snap_group_session {
        return "{\"ok\":true,\"enabled\":false,\"profiles\":[]}".into();
    }
    let mut rows=vec![row(config,base,None)];
    for name in &config.snap_group_profiles {
        if let Some(path)=group_session::profile_path(base,name) {
            rows.push(row(config,&path,Some(name)));
        }
    }
    format!("{{\"ok\":true,\"enabled\":true,\"profiles\":[{}]}}",rows.join(","))
}

pub fn default_inventory()->String {
    let Some(path)=config::default_path().filter(|p|p.is_absolute()) else {
        return "{\"ok\":false,\"error\":\"config-path\"}".into();
    };
    match config::load(&path) {
        Ok(config)=>inventory(&config,&path.with_file_name("snap-group-session.toml")),
        Err(_)=>"{\"ok\":false,\"error\":\"invalid-config\"}".into(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::group_session::Member;
    use crate::wm::geometry::{GridCell, ThirdSpan, viewport_plan, SizeLimits};

    #[test]
    fn static_tiling_preview_bounds_keep_existing_normalized_coordinates() {
        for (side,expected) in [
            (SnapSide::Columns(ThirdSpan::Middle),[3333,0,6666,10000]),
            (SnapSide::Rows(ThirdSpan::LastTwo),[0,3333,10000,10000]),
            (SnapSide::Fill,[0,0,10000,10000]),
            (SnapSide::Grid(GridCell::new(2,3,3,7).unwrap()),[6666,4285,10000,5714]),
        ] { assert_eq!(bounds(side),Some(expected)); }
    }

    #[test]
    fn dynamic_viewports_have_no_saved_inventory_bounds() {
        let area=crate::wm::snap_assist::Rect::new((0,0).into(),(1000,800).into());
        for side in viewport_plan(area,&[SizeLimits::default();3],0,2).unwrap() {
            assert_eq!(bounds(side),None);
        }
    }
    #[test]
    fn json_strings_and_region_bounds() {
        assert_eq!(quoted("한글\"\\\n\u{0001}"), "\"한글\\\"\\\\\\u000a\\u0001\"");
        assert_eq!(bounds(SnapSide::BottomRight),Some([5000,5000,10000,10000]));
        assert_eq!(bounds(SnapSide::Zone(crate::wm::geometry::SnapZone::new([100,200,300,400]).unwrap())),Some([100,200,300,400]));
    }
    #[test]
    fn inventory_respects_opt_in_and_effective_bindings_and_never_reports_argv() {
        let root=std::env::temp_dir().join(format!("mm-inventory-{}-{}",std::process::id(),
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        fs::create_dir(&root).unwrap();
        struct Cleanup(std::path::PathBuf);
        impl Drop for Cleanup { fn drop(&mut self){let _=fs::remove_dir_all(&self.0);} }
        let _cleanup=Cleanup(root.clone());
        let base=root.join("snap-group-session.toml");
        let snapshot=Snapshot::new(3,vec![Member{app_id:"app.one".into(),side:SnapSide::Left},
            Member{app_id:"app.two".into(),side:SnapSide::Right}]).unwrap();
        let named=group_session::profile_path(&base,"creative").unwrap();
        group_session::save(&named,&snapshot).unwrap();
        assert_eq!(inventory(&Config::default(),&base),"{\"ok\":true,\"enabled\":false,\"profiles\":[]}");
        let cfg=config::parse(r#"
            snap_group_session = true
            snap_group_profiles = ["creative", "dev"]
            [snap_group_launch.creative]
            "app.one" = ["private-command"]
            [[binding]]
            keys = "Super+Ctrl+F1"
            action = "snap-group-save-profile-creative"
            [[binding]]
            keys = "Super+Ctrl+F2"
            action = "snap-group-launch-profile-creative"
            [[binding]]
            keys = "Super+Ctrl+F1"
            action = "close"
        "#).unwrap();
        let output=inventory(&cfg,&base);
        assert!(output.contains("\"name\":\"creative\",\"status\":\"saved\",\"workspace\":3"));
        assert!(output.contains("\"name\":\"dev\",\"status\":\"missing\""));
        assert!(output.contains("\"appId\":\"app.one\",\"bounds\":[0,0,5000,10000],\"allowed\":true"));
        assert!(output.contains("\"appId\":\"app.two\",\"bounds\":[5000,0,10000,10000],\"allowed\":false"));
        assert!(output.contains("\"save\":[],\"launch\":[\"Super+Ctrl+F2\"]"));
        assert!(!output.contains("private-command"));
        fs::write(&named,"invalid").unwrap();
        assert!(inventory(&cfg,&base).contains("\"name\":\"creative\",\"status\":\"invalid\""));
    }
}
