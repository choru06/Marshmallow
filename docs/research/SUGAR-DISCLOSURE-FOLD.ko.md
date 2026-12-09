# Sugar Disclosure Fold

Baseline a71d92b0f9588771014f91f1316386182dcb86b1. Shared DisclosureSection header had no maximum width on live summary. Large type and narrow sheets could push the title out of the action or clip state text. External `expanded=false` also bypassed `close()`'s focus return. Modified Escape was consumed without checking composition/modifiers.

- Reserve icon, title, live summary and chevron using natural text widths and actual viewport. On narrow widths the SAME summary moves into a wrapped second row, with title wrapping and constant 48px minimum header. No extra controls, no new animation, RTL layout uses existing mirroring.
- Keep the fixed header action and original disclosure controller/transition. Returning focus on external collapse only when the body owned focus, never steal a different control's focus; hidden/disabled surfaces do not acquire focus. Modified Escape and IME composition are left to the current control.
- Pure geometry: 2 tests, 4326 V8 assertions; new Qt HIG cases cover 220/620px, enlarged type, RTL, external close and modified Escape. New helper added to start.sh inventory. Actual Qt screenshots/runtime pending.

Self-review: measure symbol/summary presence independently of parent visibility, and guard initial body focus signal. Actual Node v22.16.0 2/2 pass (92.2ms, remote production/test/loader Git blobs 35cf1438… / 3fa3a210… / bd58a850… byte-for-byte identical). Paired Qt workflow captures 620/220px and RTL at 130% text, true click readback, header geometry, external collapse focus, light/dark PNG and MP4, warning JSON. Uses precise event loop rather than qWait for the timing pass. CI not yet observed.
