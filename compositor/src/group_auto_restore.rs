// SPDX-License-Identifier: GPL-3.0-or-later
//! One bounded client-driven restore transaction. No autonomous placement.
use std::{sync::atomic::{AtomicU64,Ordering},time::{Duration,Instant}};
use crate::group_session::Snapshot;
use rustix::time::{clock_gettime,ClockId};

// Expiry must count suspended time, but a suspended window is not evidence
// of active-time stability. Keep these two clocks deliberately separate.
#[derive(Clone,Copy)]
pub struct RestoreClock {
    elapsed:Duration,
    active:Instant,
}
impl RestoreClock {
    pub fn now()->Self {
        let active=Instant::now();
        let boot=clock_gettime(ClockId::Boottime);
        Self {elapsed:Duration::new(boot.tv_sec as u64,boot.tv_nsec as u32),active}
    }
}

const DEADLINE:Duration=Duration::from_secs(30);
const LEASE:Duration=Duration::from_secs(6);
const MIN_POLL:Duration=Duration::from_millis(500);
const STABLE:Duration=Duration::from_millis(700);

#[derive(Debug,PartialEq,Eq)]
pub enum Observation { Waiting, Ready }

pub struct Job {
    pub token:String,
    pub profile:String,
    pub snapshot:Snapshot,
    pub launched:usize,
    revision:String,
    started:RestoreClock,
    last_poll:RestoreClock,
    stable:Option<(Instant,Vec<String>)>,
}
impl Job {
    pub fn new(profile:&str,snapshot:Snapshot,revision:&str,launched:usize,now:RestoreClock)->Self {
        static NEXT:AtomicU64=AtomicU64::new(1);
        Self { token:format!("{:016x}",NEXT.fetch_add(1,Ordering::Relaxed)),profile:profile.into(),
            snapshot,launched,revision:revision.into(),started:now,last_poll:now,stable:None }
    }
    pub fn matches(&self,profile:&str,workspace:u32,token:&str,revision:&str)->bool {
        self.profile==profile && u32::from(self.snapshot.workspace)==workspace
            && self.token==token && self.revision==revision
    }
    pub fn expired(&self,now:RestoreClock)->bool {
        now.elapsed.saturating_sub(self.started.elapsed)>=DEADLINE
            || now.elapsed.saturating_sub(self.last_poll.elapsed)>=LEASE
    }
    pub fn poll_due(&self,now:RestoreClock)->bool {
        now.active.saturating_duration_since(self.last_poll.active)>=MIN_POLL
    }
    pub fn observe(&mut self,now:RestoreClock,ids:Vec<String>)->Observation {
        self.last_poll=now;
        if ids.len()!=self.snapshot.members.len() {
            self.stable=None;
            return Observation::Waiting;
        }
        if let Some((since,previous))=&self.stable {
            if *previous==ids {
                return if now.active.saturating_duration_since(*since)>=STABLE { Observation::Ready }
                    else { Observation::Waiting };
            }
        }
        self.stable=Some((now.active,ids));
        Observation::Waiting
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    use crate::{group_session::Member,wm::geometry::SnapSide};
    impl std::ops::Add<Duration> for RestoreClock {
        type Output=Self;
        fn add(self,dt:Duration)->Self {
            Self {elapsed:self.elapsed+dt,active:self.active+dt}
        }
    }
    fn test_clock()->RestoreClock {
        RestoreClock {elapsed:Duration::from_secs(100),active:Instant::now()}
    }
    fn job(now:RestoreClock)->Job {
        let snapshot=Snapshot::new(3,vec![Member{app_id:"one".into(),side:SnapSide::Left},
            Member{app_id:"two".into(),side:SnapSide::Right}]).unwrap();
        Job::new("creative",snapshot,"0123456789abcdef",2,now)
    }
    #[test]
    fn stable_window_identities_required_before_ready() {
        let t=test_clock(); let mut j=job(t);
        let ids=||vec!["a".into(),"b".into()];
        assert_eq!(j.observe(t+Duration::from_secs(1),vec!["a".into()]),Observation::Waiting);
        assert_eq!(j.observe(t+Duration::from_secs(2),ids()),Observation::Waiting);
        assert_eq!(j.observe(t+Duration::from_secs(3),vec!["a".into(),"c".into()]),Observation::Waiting);
        assert_eq!(j.observe(t+Duration::from_secs(4),ids()),Observation::Waiting);
        assert_eq!(j.observe(t+Duration::from_secs(5),ids()),Observation::Ready);
    }
    #[test]
    fn missing_window_resets_stability_and_lease_is_bounded() {
        let t=test_clock(); let mut j=job(t);
        let ids=||vec!["a".into(),"b".into()];
        assert!(!j.poll_due(t+Duration::from_millis(499)));
        assert!(j.poll_due(t+MIN_POLL));
        assert_eq!(j.observe(t+Duration::from_secs(1),ids()),Observation::Waiting);
        assert_eq!(j.observe(t+Duration::from_secs(2),vec![]),Observation::Waiting);
        assert_eq!(j.observe(t+Duration::from_secs(3),ids()),Observation::Waiting);
        assert!(j.expired(t+Duration::from_secs(9)));
        for n in 4..30 { j.observe(t+Duration::from_secs(n),vec![]); }
        assert!(j.expired(t+DEADLINE));
        assert!(j.matches("creative",3,&j.token,"0123456789abcdef"));
        assert!(!j.matches("creative",2,&j.token,"0123456789abcdef"));
        assert!(!j.matches("creative",3,"wrong","0123456789abcdef"));
    }

    #[test]
    fn suspended_time_expires_lease_and_does_not_count_as_stability() {
        let start=test_clock();
        let mut j=job(start);
        let ids=||vec!["a".into(),"b".into()];
        let first=start+Duration::from_secs(1);
        assert_eq!(j.observe(first,ids()),Observation::Waiting);
        let resumed=RestoreClock {elapsed:first.elapsed+Duration::from_secs(3),
            active:first.active+Duration::from_millis(100)};
        assert!(!j.expired(resumed));
        assert!(!j.poll_due(resumed));
        assert_eq!(j.observe(resumed,ids()),Observation::Waiting);
        let later=RestoreClock {elapsed:resumed.elapsed+Duration::from_secs(6),
            active:resumed.active+Duration::from_millis(100)};
        assert!(j.expired(later));
        assert!(!j.poll_due(later));
        let fresh=job(start);
        assert!(!fresh.expired(RestoreClock {elapsed:start.elapsed+LEASE-Duration::from_nanos(1),active:start.active}));
        assert!(fresh.expired(RestoreClock {elapsed:start.elapsed+LEASE,active:start.active}));
    }
}
