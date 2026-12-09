# Bridge CLI test isolation

Baseline a71d92b0f9588771014f91f1316386182dcb86b1; actual #1416 runtime services job 148034110376, 78/79 tests passed, `test_bridge_errors_reach_the_shell_as_json` returned exit 0 instead of 1. The previous test only mocked subprocess.run but production output() uses bounded Popen and quiet() queries real busctl. The notifier's idempotent no-owner path returned success when the runner did not have a Plasma notification owner. This is a fixture defect, not a reason to weaken output bounding or modify notifier policy.

Run the actual bridge.py executable under an isolated PATH/HOME with private busctl wrapper that emits the requested envelope and records every exact argv. It exercises bounded output, D-Bus envelope decode, notifier policy and final CLI JSON/exit. No real systemctl/busctl or desktop action. Cover panel/unmanaged/unreadable errors, already-owned success and standalone refusal before any subprocess. Assert command order, full script payload, return codes, JSON fields and no stderr. Timeout prevents hung fixture.

No production bridge changes. Full CI pending; local Git clone DNS and Qt absent. Do not infer full runtime green from fixture-only validation.
