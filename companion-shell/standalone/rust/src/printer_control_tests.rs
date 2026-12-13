// SPDX-License-Identifier: MIT
use super::*;

// `lpstat -l -p` from CUPS 2.4 with LC_ALL=C.UTF-8.
const PRINTERS: &str = "printer Office_Laser is idle.  enabled since Sat Dec 13 09:12:01 2026
\tForm mounted:
\tContent types: any
\tPrinter types: unknown
\tDescription: 사무실 레이저 프린터
\tAlerts: none
\tLocation: 2층 복도
\tConnection: direct
\tInterface: /etc/cups/ppd/Office_Laser.ppd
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
printer Photo-2 now printing Photo-2-41.  enabled since Sat Dec 13 10:00:00 2026
\tSending data to printer.
\tForm mounted:
\tContent types: any
\tDescription: Photo
\tAlerts: toner-low-warning
\tLocation:
printer Broken disabled since Sat Dec 13 08:00:00 2026 -
\tPaused
\tForm mounted:
\tDescription:
\tAlerts: paused media-empty-error
printer Jammed is idle.  enabled since Sat Dec 13 08:00:00 2026
\tDescription: Jam\u{202e}med\tlabel
\tAlerts: media-jam-error Bad_Reason offline-report
printer Gone disabled since Sat Dec 13 08:00:00 2026 -
\treason unknown
\tDescription: 연결 끊김
";

#[test]
fn printers_read_state_reasons_and_korean_text() {
    let found = parse_printers(PRINTERS);
    assert_eq!((found.truncated, found.skipped), (false, 0));
    let names: Vec<&str> = found.printers.iter().map(|printer| printer.name.as_str()).collect();
    assert_eq!(names, ["Office_Laser", "Photo-2", "Broken", "Jammed", "Gone"]);
    let office = &found.printers[0];
    assert_eq!((office.state, office.message.as_str(), office.reasons.len()), (State::Idle, "", 0));
    assert_eq!((office.description.as_str(), office.location.as_str()), ("사무실 레이저 프린터", "2층 복도"));
    let photo = &found.printers[1];
    assert_eq!((photo.state, photo.message.as_str(), photo.reasons.as_slice()), (State::Printing, "Sending data to printer.", &["toner-low-warning".to_owned()][..]));
    let broken = &found.printers[2];
    assert_eq!((broken.state, broken.message.as_str(), broken.reasons.as_slice(), broken.description.as_str()),
        (State::Stopped, "Paused", &["paused".to_owned(), "media-empty-error".to_owned()][..], ""));
    // Invisible and bidi characters never reach the shell; unknown reason words are dropped.
    let jammed = &found.printers[3];
    assert_eq!((jammed.description.as_str(), jammed.reasons.as_slice()),
        ("Jam med label", &["media-jam-error".to_owned(), "offline-report".to_owned()][..]));
    let gone = &found.printers[4];
    assert_eq!((gone.state, gone.message.as_str(), gone.description.as_str()), (State::Stopped, "", "연결 끊김"));
}

#[test]
fn unusual_queue_names_are_kept_and_unusable_ones_skipped() {
    let text = "printer 프린터-한글 is idle.  enabled since x\n\tDescription: a\n\
                printer -option is idle.  enabled since x\n\
                printer a#b is idle.  enabled since x\n\
                printer 12 is holding new jobs.  enabled since x\n\tAlerts: hold-new-jobs\n\
                printer odd.name_with+chars@x is idle.  enabled since x\n\
                printer ODD.NAME_WITH+CHARS@X is idle.  enabled since x\n\
                printer strange is doing something new\n\
                printer\n";
    let found = parse_printers(text);
    let rows: Vec<(&str, State)> = found.printers.iter().map(|printer| (printer.name.as_str(), printer.state)).collect();
    assert_eq!(rows, [("프린터-한글", State::Idle), ("12", State::Idle), ("odd.name_with+chars@x", State::Idle), ("strange", State::Unknown)]);
    assert_eq!(found.printers[1].reasons, ["hold-new-jobs"]);
    // Rejected names and a case-insensitive duplicate.
    assert_eq!(found.skipped, 3);
    for good in ["a", "프린터", "x-1", "Brother_HL-L2350DW_series"] { assert!(queue_name(good), "{good}"); }
    for bad in ["", "-a", "a b", "a/b", "a#b", "a\u{200b}b", "a\"b", "a".repeat(128).as_str()] { assert!(!queue_name(bad), "{bad:?}"); }
}

#[test]
fn printers_are_bounded_and_truncated_output_is_safe() {
    let many: String = (0..MAX_PRINTERS + 5).map(|index| format!("printer p{index} is idle.  enabled since x\n")).collect();
    let found = parse_printers(&many);
    assert_eq!((found.printers.len(), found.truncated), (MAX_PRINTERS, true));
    // Output cut in the middle of a header or a detail never invents a state or a description.
    let cut = parse_printers("printer A is idle.  enabled since x\n\tDescrip");
    assert_eq!((cut.printers.len(), cut.printers[0].description.as_str(), cut.printers[0].message.as_str()), (1, "", "Descrip"));
    let cut = parse_printers("printer B is id");
    assert_eq!(cut.printers[0].state, State::Unknown);
    assert_eq!(parse_printers("").printers.len(), 0);
    assert_eq!(parse_printers("\tDescription: orphan\nlpstat: No destinations added.\n").printers.len(), 0);
}

#[test]
fn default_and_scheduler_lines() {
    assert_eq!(parse_default("system default destination: Office_Laser\n").as_deref(), Some("Office_Laser"));
    assert_eq!(parse_default("system default destination: Office_Laser/duplex\n").as_deref(), Some("Office_Laser"));
    assert_eq!(parse_default("system default destination: 프린터\n").as_deref(), Some("프린터"));
    for none in ["no system default destination\n", "", "system default destination: -x\n", "system default destination: \n"] {
        assert_eq!(parse_default(none), None, "{none:?}");
    }
    assert_eq!(parse_scheduler("scheduler is running\n"), Some(true));
    assert_eq!(parse_scheduler("scheduler is not running\n"), Some(false));
    assert_eq!(parse_scheduler("planificateur en cours\n"), None);
    assert_eq!(parse_scheduler(""), None);
}

const JOBS: &str = "Office_Laser-12          me            123456   Sat Dec 13 10:01:02 2026
Photo-2-41              other          2048   Sat Dec 13 10:02:00 2026
프린터-한글-7            me                 0   Sat Dec  6 23:59:59 2026
\tStatus: printing
Office_Laser-013        me              10   Sat Dec 13 10:01:02 2026
Office_Laser-14         me             1.5   Sat Dec 13 10:01:02 2026
-opt-15                 me              10   Sat Dec 13 10:01:02 2026
Office_Laser-16         me              10
Office_Laser-12         me              99   Sat Dec 13 10:01:02 2026
Office_Laser-17         me              10   someday
Office_Laser-18         me              10   Sat Dec 13 10:0";

#[test]
fn jobs_are_read_exactly() {
    let jobs = parse_jobs(JOBS);
    let rows: Vec<(&str, u32, &str, u64)> = jobs.iter().map(|job| (job.printer.as_str(), job.id, job.user.as_str(), job.size)).collect();
    assert_eq!(rows, [("Office_Laser", 12, "me", 123_456), ("Photo-2", 41, "other", 2048), ("프린터-한글", 7, "me", 0),
                      ("Office_Laser", 17, "me", 10), ("Office_Laser", 18, "me", 10)]);
    assert_eq!(jobs[0].submitted, Some((12, 13, 10, 1)));
    assert_eq!(jobs[2].submitted, Some((12, 6, 23, 59)));
    // An unreadable or cut date is not guessed; the job itself is still listed.
    assert_eq!((jobs[3].submitted, jobs[4].submitted), (None, None));
    assert_eq!(jobs[4].stamp, "Sat Dec 13 10:0");
}

fn snapshot(user: &str) -> Snapshot {
    Snapshot::assemble(true, parse_printers(PRINTERS), parse_default("system default destination: photo-2\n"), parse_jobs(JOBS), user)
}

#[test]
fn only_this_users_jobs_are_offered() {
    let value = snapshot("me").value(true);
    assert_eq!(value["scheduler"], "running");
    let defaults: Vec<&str> = value["printers"].as_array().unwrap().iter()
        .filter(|row| row["isDefault"] == true).map(|row| row["name"].as_str().unwrap()).collect();
    assert_eq!(defaults, ["Photo-2"]);
    let ids: Vec<Value> = value["jobs"].as_array().unwrap().iter().map(|row| row["id"].clone()).collect();
    assert_eq!((ids, &value["otherJobs"]), (vec![json!(12), json!(7), json!(17), json!(18)], &json!(1)));
    assert_eq!(value["jobs"][0]["submitted"], json!({"month": 12, "day": 13, "hour": 10, "minute": 1}));
    assert!(value["jobs"].as_array().unwrap().iter().all(|row| row["cancelToken"].as_str().is_some_and(is_token)));
    // Without the cancel tool nothing is offered; nobody else's job is ever listed.
    let value = snapshot("me").value(false);
    assert!(value["jobs"].as_array().unwrap().iter().all(|row| row.get("cancelToken").is_none()));
    let other = snapshot("other").value(true);
    assert_eq!(other["jobs"].as_array().unwrap().len(), 1);
    assert_eq!(other["otherJobs"], 4);
    let many: String = (1..=MAX_JOBS + 3).map(|id| format!("Q-{id} me 1 Sat Dec 13 10:00:00 2026\n")).collect();
    let value = Snapshot::assemble(true, Printers::default(), None, parse_jobs(&many), "me").value(true);
    assert_eq!((value["jobs"].as_array().unwrap().len(), &value["jobsTruncated"]), (MAX_JOBS, &json!(true)));
}

#[test]
fn a_cancel_needs_the_exact_row_of_this_user() {
    let mine = snapshot("me");
    let job = mine.jobs.iter().find(|job| job.id == 12).unwrap();
    let token = job_token(job);
    assert_eq!(cancellable(&mine, 12, &token).map(|job| job.id), Some(12));
    // Another job's token, another user, or a job that changed or left the queue.
    assert!(cancellable(&mine, 7, &token).is_none());
    let other = job_token(mine.jobs.iter().find(|job| job.id == 41).unwrap());
    assert!(cancellable(&mine, 41, &other).is_none());
    assert!(cancellable(&snapshot("other"), 12, &token).is_none());
    let changed = Snapshot::assemble(true, Printers::default(), None,
        parse_jobs("Office_Laser-12 me 999 Sat Dec 13 10:01:02 2026\n"), "me");
    assert!(cancellable(&changed, 12, &token).is_none());
    let gone = Snapshot::assemble(true, Printers::default(), None, Vec::new(), "me");
    assert!(cancellable(&gone, 12, &token).is_none());
}

#[test]
fn cancel_arguments_are_one_job_id() {
    for good in [("1", 1), ("12", 12), ("4294967295", u32::MAX)] { assert_eq!(job_id(good.0), Some(good.1), "{}", good.0); }
    for bad in ["", "0", "012", "-1", "+1", "1 ", "1e3", "4294967296", "Office-12", "a"] { assert_eq!(job_id(bad), None, "{bad}"); }
    // Never a queue name (that would cancel its current job) and never an option.
    let argument = cancel_argument(12);
    assert_eq!(argument, "/-12");
    assert!(!queue_name(&argument) && !argument.starts_with('-'));
    for bad in ["", "A".repeat(64).as_str(), "g".repeat(64).as_str(), "a".repeat(63).as_str()] { assert!(!is_token(bad), "{bad}"); }
    assert!(is_token(&"0a".repeat(32)));
}

#[test]
fn only_a_local_scheduler_opens_the_web_page() {
    for local in ["/run/cups/cups.sock\n", "/var/run/cups/cups.sock", "localhost:631", "127.0.0.1:631", "[::1]:631", "localhost"] {
        assert!(local_server(local), "{local}");
    }
    for remote in ["print.example.com:631", "192.0.2.4:631", "localhost.example.com:631", "", "evil:localhost"] {
        assert!(!local_server(remote), "{remote}");
    }
}

#[test]
fn only_exact_requests_are_dispatched() {
    for bad in [&[][..], &["list", "x"], &["cancel", "12"], &["cancel-all"], &["manage", "x"], &["tools", "x"]] {
        assert!(dispatch(bad).is_none(), "{bad:?}");
    }
}
