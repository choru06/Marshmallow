# Wave 13-A integration

Base: `691d0c89f7e279f2bb720123eda46a503e0ee50a`.
Branch: `w13-a`. All 18 PRs were fetched with
`git fetch origin pull/<N>/head:pr-<N>` and integrated using
`git merge --no-edit pr-<N>`. The merge tip is
`fe4f338778fdd2e58bf537d512ff2021b8f2c0bb`.
Every assigned PR tip is an ancestor of the resulting branch. No PR was
superseded or replaced with a squash/cherry-pick. No push or GitHub PR state
change was performed.

## Per-PR outcome

| PR | Outcome | Merge commit | Change |
| --- | --- | --- | --- |
| 1841 | MERGED | `8693b68d` | Retire controller frames across ownership boundaries |
| 1854 | MERGED | `c92dda61` | Recover paired visual evidence fixtures |
| 1860 | MERGED | `992cf841` | Preserve idle inhibitor shutdown ownership |
| 1863 | MERGED | `470c56f7` | Share native absolute pointer/direct input mapping |
| 1866 | MERGED | `f1412f4c` | Bound compositor IPC stdout/stderr during collection |
| 1868 | MERGED | `f1d0af1f` | Drain contacts after malformed touch down |
| 1870 | MERGED | `d9137adb` | Reject unowned tablet side-button presses |
| 1897 | MERGED | `9fb65966` | Reject malformed relative pointer vectors |
| 1900 | MERGED | `4e565807` | Preserve workspace restore move ownership |
| 1906 | MERGED | `a89aeeae` | Preserve pending native lock across provider changes |
| 1910 | MERGED | `cb169bc8` | Keep nested activation environment local |
| 1913 | MERGED | `c97311b0` | Preserve night-light helper retirement and retry limits |
| 1917 | MERGED | `8891f372` | Connect native compositor to guarded shell launch |
| 1919 | MERGED | `457dbbf1` | Retire conflicting output confirmation leases |
| 1922 | MERGED | `a3a3120d` | Verify checkpoint publication and preserve replaced stages |
| 1924 | MERGED | `a5ade67d` | Reject retired polkit prompt responses |
| 1929 | MERGED | `f438c7f3` | Enforce probe deadline after ignored TERM |
| 1934 | MERGED | `fe4f3387` | Keep launch and IPC executable selection consistent |

All merges completed without manual conflict resolution. Overlapping changes
were compared and retained together, including all regression tests:

- 1863/1868/1897: native absolute mapping, malformed contact draining, and
  relative vector validation remain separate branches of the input router.
- 1866/1934: executable identity selection precedes bounded stream capture.
- 1910/1934: selected executable paths propagate to clients while only native
  login sessions publish D-Bus/systemd activation environment variables.
- 1917/1929: the Marshmallow backend launch boundary retains the probe's
  bounded TERM-to-KILL cleanup.

## Preservation and follow-up

Cargo manifests and lockfiles are unchanged from the base: no new Cargo
dependencies, compositor MSRV `1.80.1`, and `unsafe_code = "deny"` remain intact.
All Cargo checks below used `--locked` and `RUSTFLAGS="-D warnings"`.

The base rendering/effects implementation and installer starter configuration
are unchanged. Preserved features include `ext_background_effect_manager_v1`
backdrop blur, shadows, rounded corners, liquid-glass focus ring, open/close
scale motion, workspace slide, and modal dimming. Existing pixel/protocol,
render lifecycle, and starter-default regression tests remain present.

Two test-only integration corrections were committed in `525d6ed7`:

- The existing daemon lock-release test failed in the parallel suite but passed
  alone and with one test thread. Other tests fork helper processes, which can
  briefly retain copies of the held flock descriptor before exec. The test now
  runs its original assertions in a dedicated child process, retaining the
  immediate reacquisition assertion after dropping the held file. The parent
  checks both child success and completion of the assertions. The default
  parallel Cargo suite passes with this isolation.
- The legacy IPC override fixture inherited the higher-priority
  `MARSHMALLOW_COMPOSITOR_BIN` introduced by 1934. Failure was reproduced with
  `/bin/false` inherited; clearing the fixture environment preserves the legacy
  override assertion and passes under the same inherited environment.

Windows checkout had converted shell files to CRLF. Restoring their original
LF bytes fixed WSL `/bin/sh` failures without a committed shell-content change.

## Verification

Executed in WSL `Marshmallow` from `/mnt/d/_Dev/Marshmallow-w13a`, using:

```sh
export PATH=/home/dev/.venvs/marshmallow/bin:/home/dev/.cargo/bin:/home/dev/.local/bin:/usr/local/bin:/usr/bin:/bin
export CARGO_TARGET_DIR=/mnt/d/_Dev/.marshmallow-cargo-target-v1
export RUSTFLAGS="-D warnings"
```

| Command / group | Passed | Ignored / skipped |
| --- | ---: | ---: |
| `cargo test --locked --manifest-path compositor/Cargo.toml` | 1291 | 27 ignored |
| `cargo test --locked --features native-session --manifest-path compositor/Cargo.toml --bin marshmallow-compositor` | 1218 | 6 ignored |
| `cargo test --locked --features native-session --manifest-path compositor/Cargo.toml --test prototype_protocols` | 27 | 4 ignored |
| `cargo +1.80.1 check --locked --tests --manifest-path compositor/Cargo.toml` | check passed | n/a |
| `cargo +1.80.1 check --locked --features native-session --tests --manifest-path compositor/Cargo.toml` | check passed | n/a |
| `cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml` | 135 | 37 ignored |
| `node --test tests/test_*.js` | 1651 | 0 |
| Required Python unittest group (below) | 88 | 0 |
| Added/extended Python unittest group (below) | 40 | 0 |
| `python3 -B tests/test_sugar_evidence.py` | 5 | 0 |
| `python3 -B -W error::ResourceWarning tests/test_compositor_ipc.py -v` | 20 | 0 |
| Explicit Mesa GLES `prototype_protocols gles_ -- --ignored --test-threads=1` | 4 | 0 |
| `python3 -B tests/shell_components.py --require-runtime` | 2519 (108 suites) | 0 |
| `python3 -B tests/test_ci_coverage.py` | 3 | 0 |

The required Python group was exactly:

```sh
python3 -m unittest tests/test_install_compositor.py tests/test_compositor_ipc.py tests/test_standalone_start.py tests/test_standalone_install.py tests/test_session_profile_marshmallow.py -v
```

Additional PR Python coverage was:

```sh
python3 -m unittest tests/test_marshmallow_launch_boundary.py tests/test_compositor_binary_identity.py tests/test_probe_deadline.py tests/test_outputctl_safety.py tests/test_touch_rollback.py -v
```

The four explicit GLES tests used `LIBGL_ALWAYS_SOFTWARE=1
EGL_PLATFORM=surfaceless` and `--features native-session`. They cover real blur
pixels, local toplevel regions, transparent automatic layers, and rounded layer
silhouettes/holes.

All three repaired render fixtures (`render_sugar_beads.py`,
`render_sugar_ratio_frame.py`, `render_sugar_pin_continuity.py`) executed with
`--repo /mnt/d/_Dev/Marshmallow-w13a --output-dir <temporary workspace directory>`
in Qt 6.12.1 offscreen/software mode. All six light/dark runs completed with
empty warning and binding-error lists. These are fixture/rendering results,
not physical-display or native-login acceptance tests.

Qt totals use the runner's reported pass counts, including setup/cleanup cases.
Repeated targeted runs and overlapping Cargo groups are not unique test counts.
Ignored tests are not counted as passes. No real native login, physical device,
or full desktop session was exercised.

Temporary verification scripts/logs/render artifacts and `compositor/assist.png`
are removed before delivery. All retained changes are committed on `w13-a`.