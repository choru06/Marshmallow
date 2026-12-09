// SPDX-License-Identifier: GPL-3.0-or-later
//! Explicit, bounded app-ID-only snapshot; never execute data from disk.
use std::{collections::BTreeMap, fs::{self, OpenOptions}, io::{self, Read, Write}, os::{fd::AsRawFd,unix::fs::{MetadataExt, OpenOptionsExt}},
    path::{Path, PathBuf}, sync::atomic::{AtomicU64, Ordering}, time::{Duration, Instant}};
use serde::Deserialize;
use crate::wm::{geometry::{snap_rect, GridCell, SizeLimits, SnapSide, SnapZone, ThirdSpan}, snap_assist::{overlaps, Rect}, stack::WORKSPACE_COUNT};

const MAX_BYTES: usize=32768;
const MAX_MEMBERS: usize=32;
const MAX_ID: usize=256;
type Result<T> = std::result::Result<T, String>;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Member { pub app_id:String, pub side:SnapSide }
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Snapshot { pub workspace:u8, pub members:Vec<Member> }

pub(crate) fn valid_id(id:&str)->bool {
    !id.is_empty() && id.len()<=MAX_ID && id.trim()==id && !id.chars().any(char::is_control)
}
pub fn valid_profile_name(name:&str)->bool {
    !name.is_empty() && name.len()<=32
        && name.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b==b'-' || b==b'_')
}

/// Separate files, retaining compatibility with the original unnamed slot.
pub fn profile_path(legacy:&Path,name:&str)->Option<PathBuf> {
    valid_profile_name(name).then(|| legacy.with_file_name(format!("snap-group-session-{name}.toml")))
}

const LAUNCH_COOLDOWN:Duration=Duration::from_secs(30);
#[derive(Default)]
pub struct LaunchThrottle {
    attempts:BTreeMap<String,Instant>,
}
impl LaunchThrottle {
    pub fn ready(&self, plan:&[(String,Vec<String>)], now:Instant)->bool {
        plan.iter().all(|(id,_)| self.attempts.get(id)
            .map_or(true, |last| now.saturating_duration_since(*last)>=LAUNCH_COOLDOWN))
    }
    pub fn record(&mut self, plan:&[(String,Vec<String>)], now:Instant) {
        self.attempts.retain(|_,last| now.saturating_duration_since(*last)<LAUNCH_COOLDOWN);
        for (id,_) in plan { self.attempts.insert(id.clone(),now); }
    }
}

/// Resolve only missing apps. The snapshot provides IDs, never argv. A
/// missing allowlist entry or ambiguous existing ID rejects the whole plan.
pub fn launch_plan(snapshot:&Snapshot, existing:&[String], allowed:&BTreeMap<String,Vec<String>>)
    -> Result<Vec<(String,Vec<String>)>> {
    let mut plan=Vec::new();
    for member in &snapshot.members {
        match existing.iter().filter(|id| *id==&member.app_id).count() {
            0=>{
                let argv=allowed.get(&member.app_id).filter(|argv| !argv.is_empty())
                    .ok_or("missing app is not explicitly allowed for this profile")?;
                plan.push((member.app_id.clone(),argv.clone()));
            },
            1=>{},
            _=>return Err("ambiguous existing app id".into()),
        }
    }
    Ok(plan)
}
fn hex(id:&str)->String { id.as_bytes().iter().map(|b|format!("{b:02x}")).collect() }
fn unhex(s:&str)->Option<String> {
    if s.is_empty() || s.len()>MAX_ID*2 || s.len()%2!=0 || !s.bytes().all(|b|b.is_ascii_hexdigit()) { return None; }
    let bytes=(0..s.len()).step_by(2).map(|i|u8::from_str_radix(&s[i..i+2],16).ok()).collect::<Option<Vec<_>>>()?;
    String::from_utf8(bytes).ok().filter(|id|valid_id(id))
}
fn side_name(side:SnapSide)->(String,Option<[u16;4]>) {
    use SnapSide::*;
    let name=match side {
        Left=>("left",None),Right=>("right",None),Top=>("top",None),Bottom=>("bottom",None),
        TopLeft=>("top-left",None),TopRight=>("top-right",None),BottomLeft=>("bottom-left",None),
        BottomRight=>("bottom-right",None),Zone(z)=>("zone",Some(z.bounds())),
        Columns(ThirdSpan::First)=>("column-first",None),
        Columns(ThirdSpan::Middle)=>("column-middle",None),
        Columns(ThirdSpan::Last)=>("column-last",None),
        Columns(ThirdSpan::FirstTwo)=>("column-first-two",None),
        Columns(ThirdSpan::LastTwo)=>("column-last-two",None),
        Rows(ThirdSpan::First)=>("row-first",None),
        Rows(ThirdSpan::Middle)=>("row-middle",None),
        Rows(ThirdSpan::Last)=>("row-last",None),
        Rows(ThirdSpan::FirstTwo)=>("row-first-two",None),
        Rows(ThirdSpan::LastTwo)=>("row-last-two",None),
        Fill=>("fill",None),
        Grid(cell)=>return (cell.action_name().trim_start_matches("snap-").to_owned(),None),
        // Snapshot::new/save reject these. Keep encoding total for manually
        // constructed public Snapshots without ever inventing static geometry.
        Viewport(_)=>("viewport",None),
    };
    (name.0.to_owned(),name.1)
}
fn parse_side(name:&str,bounds:Option<[u16;4]>)->Option<SnapSide> {
    use SnapSide::*;
    if name=="zone" { return Some(Zone(SnapZone::new(bounds?)?)); }
    if bounds.is_some() { return None; }
    Some(match name {
        "left"=>Left,"right"=>Right,"top"=>Top,"bottom"=>Bottom,"top-left"=>TopLeft,
        "top-right"=>TopRight,"bottom-left"=>BottomLeft,"bottom-right"=>BottomRight,
        "column-first"=>Columns(ThirdSpan::First),"column-middle"=>Columns(ThirdSpan::Middle),
        "column-last"=>Columns(ThirdSpan::Last),"column-first-two"=>Columns(ThirdSpan::FirstTwo),
        "column-last-two"=>Columns(ThirdSpan::LastTwo),
        "row-first"=>Rows(ThirdSpan::First),"row-middle"=>Rows(ThirdSpan::Middle),
        "row-last"=>Rows(ThirdSpan::Last),"row-first-two"=>Rows(ThirdSpan::FirstTwo),
        "row-last-two"=>Rows(ThirdSpan::LastTwo),"fill"=>Fill,
        grid if grid.starts_with("grid-")=>Grid(GridCell::parse(&format!("snap-{grid}"))?),
        _=>return None,
    })
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Raw { version:u8, workspace:u8, member:Vec<RawMember> }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RawMember { app_id_hex:String, side:String, bounds:Option<[u16;4]> }

impl Snapshot {
    pub fn new(workspace:u8,members:Vec<Member>)->Result<Self> {
        if !(1..=WORKSPACE_COUNT).contains(&workspace) || !(2..=MAX_MEMBERS).contains(&members.len())
            || members.iter().enumerate().any(|(i,m)|!valid_id(&m.app_id)
                || members[..i].iter().any(|other|other.app_id==m.app_id)) {
            return Err("invalid group workspace, count or app ids".into());
        }
        if members.iter().any(|m|matches!(m.side,SnapSide::Viewport(_))) {
            return Err("dynamic viewport layouts cannot be saved as static groups".into());
        }
        Ok(Self{workspace,members})
    }

    pub(crate) fn encode(&self)->String {
        let mut text=format!("version = 1\nworkspace = {}\n",self.workspace);
        for member in &self.members {
            let (side,bounds)=side_name(member.side);
            text.push_str(&format!("\n[[member]]\napp_id_hex = \"{}\"\nside = \"{side}\"\n",hex(&member.app_id)));
            if let Some([l,t,r,b])=bounds { text.push_str(&format!("bounds = [{l}, {t}, {r}, {b}]\n")); }
        }
        text
    }

    fn decode(text:&str)->Result<Self> {
        if text.len()>MAX_BYTES { return Err("oversized group session".into()); }
        let raw:Raw=toml::from_str(text).map_err(|_|"invalid group session TOML".to_string())?;
        if raw.version!=1 { return Err("unsupported group session version".into()); }
        let members=raw.member.into_iter().map(|m| {
            let app_id=unhex(&m.app_id_hex).ok_or("invalid app id")?;
            let side=parse_side(&m.side,m.bounds).ok_or("invalid snap side")?;
            Ok(Member{app_id,side})
        }).collect::<std::result::Result<Vec<_>,&str>>().map_err(str::to_owned)?;
        Self::new(raw.workspace,members)
    }

    /// Search every mapped window, even hidden ones: an ambiguous app id
    /// must never silently resolve to the topmost or first matching window.
    pub fn resolve<T:Clone>(&self,windows:&[(String,T)])->Option<Vec<(T,SnapSide)>> {
        let mut result=Vec::new();
        for member in &self.members {
            let mut matches=windows.iter().filter(|(id,_)|id==&member.app_id);
            let (_,window)=matches.next()?;
            if matches.next().is_some() { return None; }
            result.push((window.clone(),member.side));
        }
        Some(result)
    }
}

/// Validate the entire placement before any caller mutates a window.
pub fn fits(usable:Rect, placements:&[(SnapSide,SizeLimits)], occupied:&[Rect])->bool {
    let mut targets=Vec::with_capacity(placements.len());
    for &(side,limits) in placements {
        // Viewport rectangles may be parked outside the output, and depend
        // on transient focus/scroll state absent from the session format.
        if matches!(side,SnapSide::Viewport(_)) { return false; }
        let Some(rect)=snap_rect(usable,side,limits) else { return false; };
        if occupied.iter().chain(targets.iter()).any(|other|overlaps(rect,*other)) { return false; }
        targets.push(rect);
    }
    true
}

/// A short optimistic concurrency marker, not an authentication secret.
pub fn revision(snapshot:&Snapshot)->String {
    use std::hash::{Hash,Hasher};
    let mut hash=std::collections::hash_map::DefaultHasher::new();
    snapshot.encode().hash(&mut hash);
    format!("{:016x}",hash.finish())
}

fn regular_snapshot(meta:&fs::Metadata)->bool {
    meta.is_file() && meta.len()<=MAX_BYTES as u64
}

// Ignore atime (a read may change it), but bind the observation to both
// inode identity and content generation. A replacement is not the file
// inspected before open, even if it has the same length or valid TOML.
fn same_generation(before:&fs::Metadata,after:&fs::Metadata)->bool {
    regular_snapshot(before) && regular_snapshot(after)
        && (before.dev(),before.ino(),before.len(),before.mtime(),before.mtime_nsec(),before.ctime(),before.ctime_nsec())
            == (after.dev(),after.ino(),after.len(),after.mtime(),after.mtime_nsec(),after.ctime(),after.ctime_nsec())
}

fn observed_generation(path:&Path,opened:&fs::File,before:&fs::Metadata)->Result<()> {
    let current=opened.metadata().map_err(|e|e.to_string())?;
    let named=fs::symlink_metadata(path).map_err(|e|e.to_string())?;
    if !same_generation(before,&current) || !same_generation(before,&named) {
        return Err("group session changed while reading".into());
    }
    Ok(())
}

fn reopen_regular(pinned:&fs::File,before:&fs::Metadata)->Result<fs::File> {
    let metadata=pinned.metadata().map_err(|e|e.to_string())?;
    if !same_generation(before,&metadata) { return Err("invalid group session inode".into()); }
    // Follow only the procfs link of our own verified, still-open descriptor.
    // It cannot redirect to a replacement at the original pathname.
    let fd_path=format!("/proc/self/fd/{}",pinned.as_raw_fd());
    let file=fs::File::from(rustix::fs::open(fd_path.as_str(),
        rustix::fs::OFlags::RDONLY | rustix::fs::OFlags::NONBLOCK | rustix::fs::OFlags::CLOEXEC,
        rustix::fs::Mode::empty()).map_err(|e|e.to_string())?);
    if !same_generation(before,&file.metadata().map_err(|e|e.to_string())?) {
        return Err("group session changed while reopening".into());
    }
    Ok(file)
}

pub fn load(path:&Path)->Result<Snapshot> {
    // Reject known special files before pinning; the pin is not an I/O open.
    let before=fs::symlink_metadata(path).map_err(|e|e.to_string())?;
    load_observed(path,&before)
}

fn load_observed(path:&Path,before:&fs::Metadata)->Result<Snapshot> {
    if !regular_snapshot(before) { return Err("invalid group session file".into()); }
    // O_PATH pins the object without opening a device or FIFO for I/O.
    // Even a replacement between lstat and this open is only inspected.
    let pinned=fs::File::from(rustix::fs::open(path,
        rustix::fs::OFlags::PATH | rustix::fs::OFlags::NOFOLLOW | rustix::fs::OFlags::CLOEXEC,
        rustix::fs::Mode::empty()).map_err(|e|e.to_string())?);
    observed_generation(path,&pinned,before)?;
    let file=reopen_regular(&pinned,before)?;
    observed_generation(path,&file,before)?;
    let mut text=String::new();
    (&file).take(MAX_BYTES as u64+1).read_to_string(&mut text).map_err(|e|e.to_string())?;
    let snapshot=Snapshot::decode(&text)?;
    observed_generation(path,&file,before)?;
    Ok(snapshot)
}

pub fn save(path:&Path,snapshot:&Snapshot)->Result<()> {
    let snapshot=Snapshot::new(snapshot.workspace,snapshot.members.clone())?;
    let text=snapshot.encode();
    if text.len()>MAX_BYTES { return Err("oversized group session".into()); }
    let parent=path.parent().ok_or("missing session directory")?;
    fs::create_dir_all(parent).map_err(|e|e.to_string())?;
    match fs::symlink_metadata(path) {
        Ok(meta) if !meta.is_file()=>return Err("refusing non-regular group session".into()),
        Ok(_)=>{},
        Err(e) if e.kind()==io::ErrorKind::NotFound=>{},
        Err(e)=>return Err(e.to_string()),
    }
    static NEXT:AtomicU64=AtomicU64::new(0);
    let temporary=parent.join(format!(".snap-group-{}-{}.tmp",std::process::id(),NEXT.fetch_add(1,Ordering::Relaxed)));
    let mut file=OpenOptions::new().write(true).create_new(true).mode(0o600).open(&temporary).map_err(|e|e.to_string())?;
    let written=(||->io::Result<()> {
        file.write_all(text.as_bytes())?;
        file.sync_all()?;
        fs::rename(&temporary,path)?;
        Ok(())
    })();
    if written.is_err() { let _=fs::remove_file(&temporary); }
    written.map_err(|e|e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::wm::geometry::{GridCell, ThirdSpan, viewport_plan};

    #[test]
    fn static_tiling_sides_roundtrip_without_changing_pixel_boundaries() {
        use ThirdSpan::*;
        let mut sides=vec![SnapSide::Fill];
        for span in [First,Middle,Last,FirstTwo,LastTwo] {
            sides.extend([SnapSide::Columns(span),SnapSide::Rows(span)]);
        }
        sides.push(SnapSide::Grid(GridCell::new(2,3,3,7).unwrap()));
        for side in sides {
            let snapshot=Snapshot::new(3,vec![Member{app_id:"one".into(),side},
                Member{app_id:"two".into(),side:SnapSide::Right}]).unwrap();
            let restored=Snapshot::decode(&snapshot.encode()).unwrap();
            assert_eq!(restored,snapshot);
            // 3-way splits cannot be serialized as rounded 1/10_000 zones:
            // e.g. 3 * 3333 / 10000 is zero, while 3 / 3 is one pixel.
            for width in [3,7,1001,10003] {
                let area=Rect::new((-30,40).into(),(width,701).into());
                assert_eq!(snap_rect(area,restored.members[0].side,SizeLimits::default()),
                    snap_rect(area,side,SizeLimits::default()));
            }
        }
    }

    #[test]
    fn dynamic_viewport_members_are_rejected_even_on_the_visible_page() {
        let area=Rect::new((0,0).into(),(1000,800).into());
        let plan=viewport_plan(area,&[SizeLimits::default();3],0,2).unwrap();
        for side in plan {
            assert!(Snapshot::new(3,vec![Member{app_id:"one".into(),side},
                Member{app_id:"two".into(),side:SnapSide::Right}]).is_err());
            assert!(!fits(area,&[(side,SizeLimits::default())],&[]));
        }
    }

    #[test]
    fn new_side_tokens_are_canonical_and_reject_unrelated_bounds() {
        let base=sample().encode();
        for token in ["column-first","column-middle","column-last","column-first-two","column-last-two",
            "row-first","row-middle","row-last","row-first-two","row-last-two","fill","grid-3-3-4-7"] {
            let text=base.replace("side = \"left\"",&format!("side = \"{token}\""));
            let snapshot=Snapshot::decode(&text).unwrap();
            assert_eq!(snapshot.encode(),text);
            assert!(Snapshot::decode(&text.replacen(&format!("side = \"{token}\""),
                &format!("side = \"{token}\"\nbounds = [0, 0, 10000, 10000]"),1)).is_err());
        }
        for token in ["grid-0-3-1-1","grid-1-0-1-1","grid-4-3-1-1","grid-1-17-1-1",
            "grid-01-3-1-1","grid-1-3-1-1-extra","viewport","column-fourth"] {
            assert!(Snapshot::decode(&base.replace("side = \"left\"",&format!("side = \"{token}\""))).is_err());
        }
    }

    #[test]
    fn legacy_half_and_zone_encoding_remains_byte_for_byte_compatible() {
        let snapshot=Snapshot::new(3,vec![Member{app_id:"one".into(),side:SnapSide::Left},
            Member{app_id:"two".into(),side:SnapSide::Zone(SnapZone::new([5000,0,10000,10000]).unwrap())}]).unwrap();
        assert_eq!(snapshot.encode(),concat!("version = 1\nworkspace = 3\n",
            "\n[[member]]\napp_id_hex = \"6f6e65\"\nside = \"left\"\n",
            "\n[[member]]\napp_id_hex = \"74776f\"\nside = \"zone\"\nbounds = [5000, 0, 10000, 10000]\n"));
    }
    fn sample()->Snapshot {
        Snapshot::new(3,vec![Member{app_id:"org.blender.Blender".into(),side:SnapSide::Left},
            Member{app_id:"한글-app".into(),side:SnapSide::Zone(SnapZone::new([5000,0,10000,10000]).unwrap())}]).unwrap()
    }
    #[test]
    fn named_paths_cannot_escape_or_overwrite_the_legacy_slot() {
        let base=Path::new("/home/test/.config/marshmallow/snap-group-session.toml");
        assert_eq!(profile_path(base,"creative").unwrap(),base.with_file_name("snap-group-session-creative.toml"));
        assert_ne!(profile_path(base,"creative"),profile_path(base,"dev"));
        for name in ["","../dev","/tmp/x","a/b","a.b","대화","UPPER"] {
            assert!(profile_path(base,name).is_none());
        }
    }

    #[test]
    fn launch_plan_uses_only_profile_allowlist_and_never_relaunches_open_apps() {
        let snapshot=sample();
        let mut allowed=BTreeMap::new();
        allowed.insert("org.blender.Blender".into(),vec!["blender".into()]);
        assert!(launch_plan(&snapshot,&[],&allowed).is_err());
        assert_eq!(launch_plan(&snapshot,&["한글-app".into()],&allowed).unwrap(),
            vec![("org.blender.Blender".into(),vec!["blender".into()])]);
        assert!(launch_plan(&snapshot,&["한글-app".into(),"한글-app".into()],&allowed).is_err());
        assert!(launch_plan(&snapshot,&["한글-app".into(),"org.blender.Blender".into()],&allowed).unwrap().is_empty());
    }

    #[test]
    fn launch_throttle_blocks_repeat_across_profiles_until_cooldown() {
        let mut throttle=LaunchThrottle::default();
        let start=Instant::now();
        let plan=vec![("app".into(),vec!["one".into()])];
        let other=vec![("app".into(),vec!["two".into()])];
        assert!(throttle.ready(&plan,start));
        throttle.record(&plan,start);
        assert!(!throttle.ready(&other,start+Duration::from_secs(29)));
        assert!(throttle.ready(&other,start+LAUNCH_COOLDOWN));
        throttle.record(&other,start+LAUNCH_COOLDOWN);
        assert!(!throttle.ready(&plan,start+LAUNCH_COOLDOWN));
    }

    #[test]
    fn roundtrip_unicode_and_custom_region() {
        let s=sample();
        assert_eq!(Snapshot::decode(&s.encode()).unwrap(),s);
        assert!(!s.encode().contains("한글"));
        for bad in ["","00","ff","abc","zz","20","0a"] { assert!(unhex(bad).is_none()); }
    }
    #[test]
    fn invalid_schema_and_duplicate_ids_are_rejected() {
        let s=sample();
        assert!(Snapshot::new(0,s.members.clone()).is_err());
        assert!(Snapshot::new(3,vec![s.members[0].clone();2]).is_err());
        assert!(Snapshot::decode(&s.encode().replace("version = 1","version = 2")).is_err());
        assert!(Snapshot::decode(&s.encode().replace("10000, 10000","10001, 10000")).is_err());
        assert!(Snapshot::decode(&format!("{}\ncommand = \"bad\"\n",s.encode())).is_err());
        assert!(Snapshot::decode(&"x".repeat(MAX_BYTES+1)).is_err());
    }
    #[test]
    fn matching_requires_exact_unique_ids_and_preserves_order() {
        let s=sample();
        let mut windows=vec![("한글-app".into(),2),("org.blender.Blender".into(),1)];
        assert_eq!(s.resolve(&windows).unwrap().iter().map(|(w,_)|*w).collect::<Vec<_>>(),vec![1,2]);
        windows.push(("org.blender.Blender".into(),3));
        assert!(s.resolve(&windows).is_none());
        windows.pop(); windows[1].0="org.blender.blender".into();
        assert!(s.resolve(&windows).is_none());
    }
    #[test]
    fn placement_preflight_rejects_conflicts_and_size_limits() {
        let usable=Rect::new((-30,40).into(),(1001,701).into());
        let limits=SizeLimits::default();
        let pair=[(SnapSide::Left,limits),(SnapSide::Right,limits)];
        assert!(fits(usable,&pair,&[]));
        assert!(!fits(usable,&pair,&[Rect::new((0,50).into(),(20,20).into())]));
        assert!(!fits(usable,&[(SnapSide::Left,limits),(SnapSide::Top,limits)],&[]));
        let too_large=SizeLimits {min:(502,1).into(),max:(0,0).into()};
        assert!(!fits(usable,&[(SnapSide::Right,too_large)],&[]));
    }

    #[test]
    fn atomic_save_roundtrip_and_symlink_rejection() {
        use std::os::unix::fs::{symlink,PermissionsExt};
        let root=std::env::temp_dir().join(format!("mm-group-session-{}-{}",std::process::id(),
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        fs::create_dir(&root).unwrap();
        struct Cleanup(std::path::PathBuf);
        impl Drop for Cleanup { fn drop(&mut self){let _=fs::remove_dir_all(&self.0);} }
        let _cleanup=Cleanup(root.clone());
        let path=root.join("session.toml");
        let s=sample();
        save(&path,&s).unwrap();
        assert_eq!(load(&path).unwrap(),s);
        assert_eq!(fs::metadata(&path).unwrap().permissions().mode()&0o777,0o600);
        let mut changed=s.clone();changed.workspace=4;
        save(&path,&changed).unwrap();
        assert_eq!(load(&path).unwrap(),changed);
        // Saving and replacing a named profile must not mutate either the
        // unnamed slot or another named profile.
        let creative=profile_path(&path,"creative").unwrap();
        let dev=profile_path(&path,"dev").unwrap();
        save(&creative,&s).unwrap();
        save(&dev,&changed).unwrap();
        save(&creative,&changed).unwrap();
        assert_eq!(load(&creative).unwrap(),changed);
        assert_eq!(load(&dev).unwrap(),changed);
        save(&dev,&s).unwrap();
        assert_eq!(load(&creative).unwrap(),changed);
        assert_eq!(load(&dev).unwrap(),s);
        assert_eq!(load(&path).unwrap(),changed);
        let target=root.join("other");
        fs::rename(&path,&target).unwrap();symlink(&target,&path).unwrap();
        assert!(load(&path).is_err());assert!(save(&path,&s).is_err());
        assert_eq!(load(&target).unwrap(),changed);
    }

    #[test]
    fn group_session_read_rejects_replaced_or_changed_generation() {
        let root=std::env::temp_dir().join(format!("mm-group-observation-{}-{}",std::process::id(),
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        fs::create_dir(&root).unwrap();
        struct Cleanup(PathBuf);
        impl Drop for Cleanup { fn drop(&mut self){let _=fs::remove_dir_all(&self.0);} }
        let _cleanup=Cleanup(root.clone());
        let path=root.join("session.toml");
        let original=sample();
        save(&path,&original).unwrap();
        let before=fs::symlink_metadata(&path).unwrap();
        let file=fs::File::open(&path).unwrap();
        assert!(observed_generation(&path,&file,&before).is_ok());
        let mut replacement=original.clone();replacement.workspace=4;
        save(&path,&replacement).unwrap();
        assert!(load_observed(&path,&before).is_err());
        assert!(observed_generation(&path,&file,&before).is_err());
        assert_eq!(load(&path).unwrap(),replacement);
        let before=fs::symlink_metadata(&path).unwrap();
        let file=fs::File::open(&path).unwrap();
        // Ensure a deterministic metadata change even on coarse filesystems.
        fs::OpenOptions::new().append(true).open(&path).unwrap().write_all(b"\n").unwrap();
        assert!(observed_generation(&path,&file,&before).is_err());
        assert!(load_observed(&path,&before).is_err());
        assert_eq!(load(&path).unwrap(),replacement);
        assert!(load(&root).is_err());
        let socket=root.join("socket");
        let _listener=std::os::unix::net::UnixListener::bind(&socket).unwrap();
        assert!(load(&socket).is_err());
        assert!(load(Path::new("/dev/null")).is_err());
    }

    #[test]
    fn pinned_snapshot_reopens_only_verified_regular_inode() {
        use rustix::fs::{open,Mode,OFlags};
        let pin=|path:&Path|fs::File::from(open(path,OFlags::PATH|OFlags::NOFOLLOW|OFlags::CLOEXEC,Mode::empty()).unwrap());
        let root=std::env::temp_dir().join(format!("mm-group-pin-{}-{}",std::process::id(),
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        fs::create_dir(&root).unwrap();
        struct Cleanup(PathBuf);
        impl Drop for Cleanup {fn drop(&mut self){let _=fs::remove_dir_all(&self.0);}}
        let _cleanup=Cleanup(root.clone());
        let path=root.join("session.toml");
        save(&path,&sample()).unwrap();
        let before=fs::symlink_metadata(&path).unwrap();
        let pinned=pin(&path);
        // Move the original inode to another name, then install a device
        // symlink. The symlink is never opened for I/O.
        fs::rename(&path,root.join("retired.toml")).unwrap();
        std::os::unix::fs::symlink("/dev/null",&path).unwrap();
        let retired=fs::symlink_metadata(root.join("retired.toml")).unwrap();
        let mut text=String::new();
        reopen_regular(&pinned,&retired).unwrap().read_to_string(&mut text).unwrap();
        assert_eq!(Snapshot::decode(&text).unwrap(),sample());
        assert!(observed_generation(&path,&pinned,&before).is_err());
        assert!(load_observed(&path,&before).is_err());
        let link=pin(&path);
        assert!(reopen_regular(&link,&link.metadata().unwrap()).is_err());
        let device=pin(Path::new("/dev/null"));
        assert!(reopen_regular(&device,&device.metadata().unwrap()).is_err());
    }
}
