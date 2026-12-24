# SPDX-License-Identifier: MIT
"""Recovery witnesses shared by the disposable nested Wayland tests."""
import subprocess
import unittest


def run_required(case):
    # The CI gate is the entire case, never a selection of methods or a skip.
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(case)
    expected = suite.countTestCases()
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if (not expected or result.testsRun != expected or result.skipped
            or result.expectedFailures or not result.wasSuccessful()):
        raise SystemExit(1)


def ipc(session, method, *args, target="marshmallow"):
    """One IPC call only. A lost reply to a mutation must not trigger replay."""
    session.check()
    try:
        reply = subprocess.run(["qs", "ipc", "--path", session.shell, "call",
                                target, method, *args], cwd=session.work, env=session.env,
                               stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, errors="replace", timeout=4)
    except subprocess.TimeoutExpired:
        return None
    return reply.stdout.strip() if reply.returncode == 0 else None


def check_pair(session, pair):
    session.check()
    for role, child in zip(("shell", "daemon"), pair):
        live = session.find(role)
        if live is None or live.pid != child.pid or child.poll() is not None:
            raise AssertionError(f"{role} changed during recovery observation")
    if session.find("fallback") is not None:
        raise AssertionError("premature fallback")


def ready(session):
    def connected():
        shell = session.find("shell")
        daemon = session.find("daemon") if shell else None
        if daemon and ipc(session, "activeOutput"):
            return shell, daemon

    pair = session.wait("guarded shell + interactive daemon + output IPC", connected)
    check_pair(session, pair)
    return pair


def _lose(session, pair, role, after_crash=None):
    check_pair(session, pair)
    shell, daemon = pair
    session.crash(role, {"shell": shell, "daemon": daemon}[role])
    # Retain the original pidfds: a new process tree alone cannot rule out
    # a leaked helper that outlived its parent when the stdin pipe closed.
    victim = shell if role == "shell" else daemon
    session.wait(f"old {role} exited", lambda: victim.poll() is not None, timeout=8)
    if after_crash is not None:
        after_crash()  # e.g. check the pending preview before its normal timeout
    if role == "shell":
        session.wait("old daemon exited", lambda: daemon.poll() is not None, timeout=8)


def restart(session, pair, role, *, after_crash=None):
    _lose(session, pair, role, after_crash)
    shell, daemon = ready(session)
    if daemon.pid == pair[1].pid:
        raise AssertionError("expected a new interactive daemon")
    if role == "daemon":
        if pair[0].poll() is not None or shell.pid != pair[0].pid:
            raise AssertionError("daemon loss replaced the shell")
    elif shell.pid == pair[0].pid:
        raise AssertionError("expected a new shell")
    return shell, daemon


def window_feed(session, pair):
    # NativeSwitcher.open returns 'opened' only with an activatable row
    # from the live daemon. The editor is the sole ordinary window here.
    # Opening an empty strip also shows it; dismiss before another probe.
    def sees_editor():
        check_pair(session, pair)
        state = ipc(session, "switcher", "next")
        if state not in ("opened", "empty"):
            raise AssertionError("switcher open not acknowledged")
        dismissed = ipc(session, "switcher", "cancel")
        if dismissed != "cancelled" and not (state == "empty" and dismissed == "closed"):
            raise AssertionError("switcher dismissal not acknowledged")
        return state == "opened"

    session.wait("fresh switcher row from the interactive daemon", sees_editor)
    check_pair(session, pair)


def check_fallback(session, child):
    session.check()
    current = session.find("fallback")
    if not current or current.pid != child.pid or child.poll() is not None:
        raise AssertionError("recovery process changed")
    if session.find("shell") or session.find("daemon"):
        raise AssertionError("unexpected shell retry during fallback")


def fallback(session, pair):
    _lose(session, pair, "shell")

    def recovery_only():
        if session.find("shell"):
            raise AssertionError("automatic shell retry exceeded its budget")
        return session.find("fallback")

    child = session.wait("owned recovery window process", recovery_only)
    check_fallback(session, child)
    return child
