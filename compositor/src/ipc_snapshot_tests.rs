// SPDX-License-Identifier: GPL-3.0-or-later

//! Deterministic snapshot checks: no network, timing sleeps or live compositor.

use super::*;

struct Reply(&'static [u8], Option<io::ErrorKind>);

impl Read for Reply {
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        if self.0.is_empty() {
            if let Some(kind) = self.1 {
                return Err(kind.into());
            }
        }
        self.0.read(buffer)
    }
}

const RESET: Option<io::ErrorKind> = Some(io::ErrorKind::ConnectionReset);

#[test]
fn status_outputs_and_windows_recover_one_empty_reset_in_the_same_budget() {
    for (query, frame) in [
        (IpcRequest::Status, "status\n"),
        (IpcRequest::Outputs, "outputs\n"),
        (IpcRequest::Windows, "windows\n"),
    ] {
        let mut deadlines = Vec::new();
        let response = send_request_with(&query, |line, deadline| {
            assert_eq!(line, frame.as_bytes());
            deadlines.push(deadline);
            match deadlines.len() {
                1 => Ok(Reply(b"", RESET)),
                2 => Ok(Reply(b"{\"ok\":true}\n", None)),
                _ => Err("unexpected third exchange".into()),
            }
        });
        assert_eq!(response.as_deref(), Ok("{\"ok\":true}"));
        assert_eq!(deadlines.len(), 2);
        assert_eq!(deadlines[0], deadlines[1]);
    }
}

#[test]
fn persistent_reset_stops_after_two_attempts_only_for_snapshots() {
    use IpcRequest::*;
    for (query, expected) in [
        (Status, 2),
        (Outputs, 2),
        (Windows, 2),
        (Action("show-launcher".into()), 1),
        (Subscribe, 1),
        (Reload, 1),
        (StatsReset, 1),
        (Workspaces, 1),
        (Binds, 1),
        (Stats, 1),
    ] {
        let mut attempts = 0;
        let response = send_request_with(&query, |_, _| {
            attempts += 1;
            assert!(attempts <= expected, "extra exchange for {query:?}");
            Ok(Reply(b"", RESET))
        });
        assert!(response.is_err());
        assert_eq!(attempts, expected, "{query:?}");
    }
}

#[test]
fn partial_response_timeout_eof_and_setup_failure_are_not_replayed() {
    for query in [IpcRequest::Status, IpcRequest::Outputs, IpcRequest::Windows] {
        for reply in [
            Ok(Reply(b"{\"ok\":", RESET)),
            Ok(Reply(b"{\"ok\":", None)),
            Ok(Reply(b"", Some(io::ErrorKind::TimedOut))),
            Ok(Reply(b"", Some(io::ErrorKind::BrokenPipe))),
            Ok(Reply(b"", None)),
            Err("could not connect to IPC socket".to_owned()),
        ] {
            let mut once = Some(reply);
            let response = send_request_with(&query, |_, _| {
                assert!(once.is_some(), "unexpected second exchange for {query:?}");
                once.take().ok_or_else(|| "no reply left".to_owned())?
            });
            assert!(response.is_err(), "{query:?}");
            assert!(once.is_none(), "{query:?}");
        }
    }
}

#[test]
fn complete_replies_including_server_errors_are_delivered_once() {
    for query in [IpcRequest::Outputs, IpcRequest::Windows] {
        for reply in [
            "{\"ok\":true}\n",
            "{\"ok\":false,\"error\":\"not ready\"}\n",
        ] {
            let mut attempts = 0;
            let response = send_request_with(&query, |_, _| {
                attempts += 1;
                Ok(Reply(reply.as_bytes(), None))
            });
            assert_eq!(response.as_deref(), Ok(reply.trim_end()), "{query:?}");
            assert_eq!(attempts, 1);
        }
    }
}

#[test]
fn exhausted_budget_does_not_become_an_unbounded_timeout() {
    assert!(remaining_time(Duration::ZERO).is_err());
}
