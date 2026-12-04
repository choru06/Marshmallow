// SPDX-License-Identifier: MIT
//! wl_output v4 read-only telemetry. Publish only complete done batches.
use crate::display_detail;
use serde_json::Value;
use std::collections::BTreeSet;
use wayland_client::{WEnum,protocol::wl_output};

#[derive(Clone,Default)]
struct Data {
    name: String,
    mode: Option<(u64,u64,f64)>,
    scale: Option<f64>,
    transform: Option<&'static str>,
}

#[derive(Default)]
pub(crate) struct OutputState {
    pending: Data,
    current: Option<Data>,
}
fn transform(raw: u32) -> Option<&'static str> {
    ["normal","90","180","270","flipped","flipped-90","flipped-180","flipped-270"].get(raw as usize).copied()
}
impl OutputState {
    pub(crate) fn event(&mut self,event:wl_output::Event) {
        match event {
            wl_output::Event::Name{name} => self.pending.name=name,
            wl_output::Event::Mode{flags,width,height,refresh} => {
                if let WEnum::Value(flags)=flags {
                    if flags.contains(wl_output::Mode::Current) {
                        self.pending.mode=if width>0 && height>0 && refresh>0 {
                            Some((width as u64,height as u64,refresh as f64 / 1000.0))
                        } else {None};
                    }
                }
            }
            wl_output::Event::Scale{factor} => self.pending.scale=Some(factor as f64),
            wl_output::Event::Geometry{transform:orientation,..} => {
                self.pending.transform=match orientation {WEnum::Value(v)=>transform(v as u32),WEnum::Unknown(_)=>None};
            }
            wl_output::Event::Done => self.current=Some(self.pending.clone()),
            _=>()
        }
    }
    pub(crate) fn name(&self)->Option<&str> {
        self.current.as_ref().map(|data|data.name.as_str()).filter(|name|!name.is_empty())
    }
    pub(crate) fn detail(&self)->Option<Value> {
        let current=self.current.as_ref()?;
        let (width,height,hz)=current.mode?;
        // wl_output scale is an integer buffer scale, not necessarily the
        // compositor's fractional UI scale. Make this distinction explicit.
        let mut row=display_detail(&current.name,width,height,current.scale?,hz,current.transform?).ok()?;
        row["scaleKind"]=serde_json::json!("integer-buffer");
        Some(row)
    }
}
pub(crate) fn details<'a>(outputs:impl Iterator<Item=&'a OutputState>)->Option<Vec<Value>> {
    let mut names=BTreeSet::new();
    let mut rows=Vec::new();
    for output in outputs {
        let row=output.detail()?;
        if !names.insert(row["name"].as_str()?.to_owned()) || rows.len()>=128 {return None;}
        rows.push(row);
    }
    rows.sort_by(|a,b|a["name"].as_str().cmp(&b["name"].as_str()));
    Some(rows)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn commits_only_on_done_and_preserves_current_mode() {
        let mut output=OutputState::default();
        output.event(wl_output::Event::Name{name:"DP-1".into()});
        output.event(wl_output::Event::Scale{factor:2});
        output.pending.transform=transform(1);
        output.event(wl_output::Event::Mode{flags:WEnum::Value(wl_output::Mode::Current),width:2560,height:1440,refresh:119880});
        assert!(output.detail().is_none()); assert!(output.name().is_none());
        output.event(wl_output::Event::Done);
        assert_eq!(output.name(),Some("DP-1"));
        let first=output.detail().unwrap();
        assert_eq!(first["refreshHz"],119.88); assert_eq!(first["transform"],"90");
        assert_eq!(first["scaleKind"],"integer-buffer");
        output.event(wl_output::Event::Mode{flags:WEnum::Value(wl_output::Mode::Preferred),width:1920,height:1080,refresh:60000});
        output.event(wl_output::Event::Scale{factor:1});
        assert_eq!(output.detail().unwrap(),first);
        output.event(wl_output::Event::Done);
        assert_eq!(output.detail().unwrap()["scale"],1.0);
        assert_eq!(output.detail().unwrap()["width"],2560);
        assert!(details([&output,&output].into_iter()).is_none());
        output.event(wl_output::Event::Mode{flags:WEnum::Value(wl_output::Mode::Current),width:0,height:0,refresh:0});
        output.event(wl_output::Event::Done);
        assert!(output.detail().is_none());
    }
}
