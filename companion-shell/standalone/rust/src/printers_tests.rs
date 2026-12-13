// SPDX-License-Identifier: MIT
use super::*;

// Captured in the C locale; dates and paths vary by system.
const QUEUES: &str = "printer HP_LaserJet now printing HP_LaserJet-41.  enabled since Sat 12 Dec 2026 09:10:11 AM KST
\tForm mounted:
\tContent types: any
\tPrinter types: unknown
\tDescription: HP LaserJet Pro M404dn
\tAlerts: toner-low-report media-empty-warning toner-low-warning
\tLocation: 2층 사무실
\tConnection: direct
\tInterface: /etc/cups/ppd/HP_LaserJet.ppd
\tOn fault: no alert
\tAfter fault: continue
\tUsers allowed:
\t\t(all)
\tForms allowed:
\t\t(none)
\tBanner required
\tCharset sets:
\t\t(none)
\tDefault pitch:
\tDefault page size:
\tDefault port settings:
printer Office-Color disabled since Fri 11 Dec 2026 06:00:00 PM KST -
\tAlerts: none
\tDescription: spoofed by the printer's message
\tDescription: Canon iR C3226
\tAlerts: cover-open-error offline-report paused vendor-x-error cups-missing-filter-warning
\tLocation:
printer pdf is idle.  enabled since Thu 10 Dec 2026 08:00:00 AM KST
\tDescription:
\tAlerts: none
\tLocation:
printer held is holding new jobs.  enabled since Thu 10 Dec 2026 08:00:00 AM KST
\tAlerts: hold-new-jobs
";

const JOBS: &str = "HP_LaserJet-41          alice              2048   Sat 12 Dec 2026 09:10:00 AM KST
\tStatus: Spooling job, 50% complete.
\tAlerts: job-printing
\tqueued for HP_LaserJet
HP_LaserJet-42          bob                1024   Sat 12 Dec 2026 09:11:00 AM KST
\tAlerts: job-queued
\tqueued for HP_LaserJet
HP_LaserJet-43          alice            123904   Sat 12 Dec 2026 09:12:00 AM KST
\tAlerts: job-hold-until-specified
\tqueued for HP_LaserJet
Office-Color-7          alice               512   Fri 11 Dec 2026 06:01:00 PM KST
\tAlerts: job-queued printer-stopped
\tqueued for Office-Color
";

const TITLES: &str = "
alice: active                            [job 41 localhost]
        quarterly report.pdf                    2048 bytes

bob: 1st                               [job 42 localhost]
        bobs secret.pdf                         1024 bytes

alice: 2nd                               [job 43 localhost]
        a very long title that lpq cuts at thir 123904 bytes

alice: 3rd                               [job 7 localhost]
        \u{202e}hidden.txt                           512 bytes
";

fn queue<'a>(queues: &'a [Queue], name: &str) -> &'a Queue { queues.iter().find(|queue| queue.name == name).unwrap() }

#[test]
fn queues_have_states_and_stable_reason_codes() {
    let queues = parse_queues(QUEUES).unwrap();
    assert_eq!(queues.iter().map(|queue| queue.name.as_str()).collect::<Vec<_>>(), ["HP_LaserJet", "Office-Color", "pdf", "held"]);
    let hp = queue(&queues, "HP_LaserJet");
    assert_eq!((hp.state, hp.active, hp.description.as_str(), hp.location.as_str()),
               ("printing", Some(41), "HP LaserJet Pro M404dn", "2층 사무실"));
    assert_eq!(hp.reasons, ["toner-low", "paper-out"]);
    let office = queue(&queues, "Office-Color");
    assert_eq!((office.state, office.active, office.description.as_str(), office.location.as_str()), ("stopped", None, "Canon iR C3226", ""));
    assert_eq!(office.reasons, ["door-open", "offline", "paused", "other", "driver-missing"]);
    let pdf = queue(&queues, "pdf");
    assert_eq!((pdf.state, pdf.description.as_str(), pdf.reasons.len()), ("idle", "", 0));
    assert_eq!((queue(&queues, "held").state, queue(&queues, "held").reasons.clone()), ("idle", vec!["paused"]));
    assert_eq!(parse_queues(""), Some(vec![]));
}

#[test]
fn unknown_queue_listings_are_refused() {
    for bad in ["\tAlerts: none\n", "printer a is idle.\nprinter a is idle.\n", "printer a is sleeping.\n", "lpstat: No destinations added.\n",
                "printer -a is idle.\n", "printer a/b is idle.\n", "printer\n", "printer a\u{202e} is idle.\n"] {
        assert_eq!(parse_queues(bad), None, "{bad:?}");
    }
}

#[test]
fn reasons_map_every_severity_and_keep_unknowns_generic() {
    for (keyword, code) in [("media-empty-error", Some("paper-out")), ("media-needed", Some("paper-out")), ("media-low-report", Some("paper-low")),
                            ("media-jam-error", Some("paper-jam")), ("marker-supply-low-warning", Some("toner-low")),
                            ("toner-empty-error", Some("toner-empty")), ("door-open-error", Some("door-open")),
                            ("interlock-open-warning", Some("door-open")), ("offline-report", Some("offline")),
                            ("timed-out", Some("offline")), ("connecting-to-device", Some("connecting")), ("none", None),
                            ("com.vendor-thing", Some("other")), ("Media-Empty", Some("other")), ("", Some("other"))] {
        assert_eq!(reason_code(keyword), code, "{keyword}");
    }
}

#[test]
fn jobs_keep_owner_size_and_reasons() {
    let jobs = parse_jobs(JOBS).unwrap();
    assert_eq!(jobs.iter().map(|job| (job.printer.as_str(), job.id, job.user.as_str(), job.bytes)).collect::<Vec<_>>(),
               [("HP_LaserJet", 41, "alice", Some(2048)), ("HP_LaserJet", 42, "bob", Some(1024)),
                ("HP_LaserJet", 43, "alice", Some(123_904)), ("Office-Color", 7, "alice", Some(512))]);
    let queues = parse_queues(QUEUES).unwrap();
    let states: Vec<_> = jobs.iter().map(|job| job_state(job, queues.iter().find(|queue| queue.name == job.printer))).collect();
    assert_eq!(states, ["printing", "pending", "held", "stopped"]);
    assert_eq!(job_state(&jobs[1], None), "pending");
    assert_eq!(parse_jobs(""), Some(vec![]));
    for bad in ["\tAlerts: x\n", "nodash 1 2\n", "a-0 alice 1\n", "a-01 alice 1\n", "a-1 x 1\na-1 y 2\n", "a/b-1 x 1\n"] {
        assert_eq!(parse_jobs(bad), None, "{bad:?}");
    }
}

#[test]
fn titles_are_only_the_users_own() {
    let titles = parse_titles(TITLES, "alice");
    assert_eq!(titles.get(&41), Some(&Title { text: "quarterly report.pdf".into(), cut: false }));
    assert_eq!(titles.get(&43), Some(&Title { text: "a very long title that lpq cuts at thir".into(), cut: true }));
    assert_eq!(titles.get(&7), Some(&Title { text: "hidden.txt".into(), cut: false }));
    assert!(!titles.contains_key(&42));
    assert!(parse_titles(TITLES, "bob").values().all(|title| title.text == "bobs secret.pdf"));
    assert!(parse_titles("no entries\n", "alice").is_empty());
}

#[test]
fn accepting_default_and_scheduler_lines_are_exact() {
    let text = "HP_LaserJet accepting requests since Sat 12 Dec 2026 09:10:11 AM KST\n\
                Office-Color not accepting requests since Fri 11 Dec 2026 06:00:00 PM KST -\n\treason unknown\n";
    let accepting = parse_accepting(text).unwrap();
    assert_eq!((accepting.get("HP_LaserJet"), accepting.get("Office-Color"), accepting.len()), (Some(&true), Some(&false), 2));
    assert_eq!(parse_accepting(""), Some(BTreeMap::new()));
    for bad in ["a sleeping\n", "a\n", "a accepting requests\na accepting requests\n"] { assert_eq!(parse_accepting(bad), None, "{bad:?}"); }
    assert_eq!(parse_default("system default destination: HP_LaserJet\n").as_deref(), Some("HP_LaserJet"));
    assert_eq!(parse_default("system default destination: HP_LaserJet/duplex\n").as_deref(), Some("HP_LaserJet"));
    assert_eq!(parse_default("no system default destination\n"), None);
    assert_eq!(parse_default("system default destination: a b\n"), None);
    assert_eq!(parse_scheduler("scheduler is running\n"), Some(true));
    assert_eq!(parse_scheduler("scheduler is not running.\n"), Some(false));
    assert_eq!(parse_scheduler("lpstat: Bad file descriptor\n"), None);
}

#[test]
fn names_ids_and_request_replies_are_validated() {
    for good in ["HP_LaserJet", "Office-Color", "pdf", "프린터"] { assert!(printer_name(good), "{good}"); }
    for bad in ["", "-d", "a b", "a/b", "a#b", "a@host", "a'b", "a\"b", "a?b", "a\\b", "a\u{202e}", &"a".repeat(128)] {
        assert!(!printer_name(bad), "{bad:?}");
    }
    assert_eq!(job_id("42"), Some(42));
    for bad in ["", "0", "042", "-1", "+1", "1e3", "2147483648", "99999999999", " 1"] { assert_eq!(job_id(bad), None, "{bad:?}"); }
    assert_eq!(parse_request_id("request id is HP_LaserJet-44 (1 file(s))\n", "HP_LaserJet"), Some(44));
    assert_eq!(parse_request_id("request id is Other-44 (1 file(s))\n", "HP_LaserJet"), None);
    assert_eq!(parse_request_id("lp: Error\n", "HP_LaserJet"), None);
}

#[test]
fn scanners_come_from_the_tab_separated_format_only() {
    let text = "epson2:libusb:001:004\tEpson\tPID 0x084a\tflatbed scanner\n\
                airscan:e0:Canon MF240\teSCL\tCanon MF240 ip=192.168.1.20\tip scanner\n\
                epson2:libusb:001:004\tEpson\tduplicate\tflatbed scanner\n\
                device `v4l:/dev/video0' is a Noname Integrated Camera virtual device\n\
                bad\u{202e}\tx\ty\tz\n\
                \tno\tdevice\tname\n";
    assert_eq!(parse_scanners(text), [
        Scanner { device: "epson2:libusb:001:004".into(), vendor: "Epson".into(), model: "PID 0x084a".into(), kind: "flatbed scanner".into() },
        Scanner { device: "airscan:e0:Canon MF240".into(), vendor: "eSCL".into(), model: "Canon MF240 ip=192.168.1.20".into(), kind: "ip scanner".into() },
    ]);
    assert!(parse_scanners("\nNo scanners were identified.\n").is_empty());
    let many: String = (0..40).map(|at| format!("test:{at}\tv\tm\tt\n")).collect();
    assert_eq!(parse_scanners(&many).len(), MAX_SCANNERS);
}
