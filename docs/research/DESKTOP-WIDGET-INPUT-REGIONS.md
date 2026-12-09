# Desktop widget input regions

The old window mask was one bounding rectangle. Multi-column layouts include
transparent gutters, padding inside that rectangle and unused tails under
shorter columns. Those pixels unnecessarily blocked input to the desktop.

Use a fixed, bounded union of regions for the eleven supported card identities
and the empty-state card. Geometry is mapped from the live Loader into the
window content item, with explicit transform dependencies, and clipped to the
actual surface size. The mask is empty for hidden, omitted, unloaded or fully
transparent cards and while the desktop board is covered. No persisted settings,
card order or widget state are changed. Rectangles deliberately retain the
card's full rectangular touch target rather than cutting off rounded corners.

Verification: Node geometry tests cover column gutters, empty geometry,
surface clipping and fractional pixels; the Qt test checks delegate lifetime,
hidden, covered and omitted states. Actual Wayland click-through and animated
mask updates still require a native compositor test.

API: https://quickshell.org/docs/v0.3.2/types/Quickshell/Region/
