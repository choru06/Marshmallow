# Sugar Choice Reading

Baseline a71d92b0f9588771014f91f1316386182dcb86b1. Shared ToolChoice previously elided the committed label and every option, used a fixed 56px row independently of actual font size, and retained an open popup when its underlying model was replaced. It is used by everyday tools and settings.

- Closed value and popup option use wrapped plain text and actual content height with 48px minimum. Existing popup cap, scrolling, highlighted vs committed state and keyboard contract preserved. Fixed trailing stamp uses existing shape-based ControlTileMark instead of a font glyph. On exceptionally narrow rows the mark is omitted, but Accessible.selected remains.
- Accessible description exposes the entire committed value. No new animation or timer.
- Close a prospective selection on model replacement and on hidden/disabled/minimized presentation. Never intentionally reuse an old highlighted index as a new choice. Model owners still decide their actual selection; programmatic replacement must not emit activation.
- Add Qt regression for long Korean value, actual row bounds, RTL mark and model/presentation changes. Existing keyboard and popup tests unchanged. Qt CI pending; no pixel evidence claimed.

Self-review: explicit vertical padding, stable text ID for font metrics, popup viewport accounts for the committed wrapped row while retaining the existing cap. Paired evidence records 380/180px, RTL, light/dark, actual keyboard activation once, popup replacement outcome and callback timing. Candidate geometry is covered by QtTest. Evidence not yet executed.
