// SPDX-License-Identifier: GPL-3.0-or-later
//! Keyboard focus policy.
//!
//! Precedence, highest first:
//! 1. While the session is locked only a lock surface may hold focus.
//! 2. The topmost `exclusive` layer surface on the top or overlay layer.
//! 3. An `on_demand` layer surface the user explicitly interacted with.
//! 4. The topmost visible toplevel window.
//!
//! Exclusive interactivity on the background and bottom layers does not steal
//! focus: the layer-shell protocol lets compositors use normal focus semantics
//! there.

use smithay::utils::{Logical, Rectangle};

/// Physical direction in logical output coordinates, independent of z-order.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FocusDirection {
    Left,
    Right,
    Up,
    Down,
}

/// Intersect with the output before scoring; i64 avoids coordinate overflow.
fn clipped_edges(rect: Rectangle<i32, Logical>, output: Rectangle<i32, Logical>) -> Option<[i64; 4]> {
    let edges = |r: Rectangle<i32, Logical>| {
        let x = i64::from(r.loc.x);
        let y = i64::from(r.loc.y);
        [x, y, x + i64::from(r.size.w), y + i64::from(r.size.h)]
    };
    let [l, t, r, b] = edges(rect);
    let [ol, ot, or, ob] = edges(output);
    let bounds = [l.max(ol), t.max(ot), r.min(or), b.min(ob)];
    (bounds[0] < bounds[2] && bounds[1] < bounds[3]).then_some(bounds)
}

/// Choose the spatial neighbor of the focused window. Candidates arrive
/// topmost first; identical scores keep the first (topmost) window.
/// Prefer the same row/column, then the shortest rectangle-to-rectangle
/// distance, then the shortest center distance. No wrap or same-center pick.
/// Rectangles need only be mapped, not completely unobscured.
pub fn directional_focus<Id>(
    source: Rectangle<i32, Logical>,
    output: Rectangle<i32, Logical>,
    candidates: impl IntoIterator<Item = (Id, Rectangle<i32, Logical>)>,
    direction: FocusDirection,
) -> Option<Id> {
    // Transform every direction into increasing primary coordinates.
    let axes = |[l, t, r, b]: [i64; 4]| match direction {
        FocusDirection::Right => [l, r, t, b],
        FocusDirection::Left => [-r, -l, t, b],
        FocusDirection::Down => [t, b, l, r],
        FocusDirection::Up => [-b, -t, l, r],
    };
    let [a, b, c, d] = axes(clipped_edges(source, output)?);
    let squared = |x: i64, y: i64| i128::from(x).pow(2) + i128::from(y).pow(2);
    candidates.into_iter().filter_map(|(id, rect)| {
        let [p, q, r, s] = axes(clipped_edges(rect, output)?);
        let forward = p + q - a - b; // doubled center delta, no rounding
        if forward <= 0 {
            return None;
        }
        let perpendicular = r + s - c - d;
        let aligned = c.max(r) < d.min(s);
        let gap = (p - b).max(0);
        let cross_gap = (r - d).max(c - s).max(0);
        Some(((!aligned, squared(gap, cross_gap), squared(forward, perpendicular)), id))
    }).min_by_key(|(score, _)| *score).map(|(_, id)| id)
}

/// Layer-shell stacking layers, bottom to top.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum LayerLevel {
    Background,
    Bottom,
    Top,
    Overlay,
}

/// Keyboard interactivity requested by a layer surface.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Interactivity {
    None,
    Exclusive,
    OnDemand,
}

/// A mapped layer surface as seen by the focus policy.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LayerCandidate<Id> {
    pub id: Id,
    pub level: LayerLevel,
    pub interactivity: Interactivity,
}

/// Snapshot of everything the policy needs to decide.
#[derive(Debug, Clone)]
pub struct FocusInputs<'a, Id> {
    pub locked: bool,
    /// Lock surface of the output the user interacts with, if one exists yet.
    pub lock_surface: Option<Id>,
    /// Layer surfaces in mapping order (later entries are above earlier ones
    /// within the same layer).
    pub layers: &'a [LayerCandidate<Id>],
    /// The `on_demand` layer surface the user last clicked or tapped.
    pub requested_layer: Option<Id>,
    /// Topmost visible toplevel window.
    pub top_window: Option<Id>,
}

/// What should receive keyboard focus.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum FocusTarget<Id> {
    Lock(Id),
    Layer(Id),
    Window(Id),
}

pub fn choose_focus<Id: Clone + PartialEq>(inputs: &FocusInputs<'_, Id>) -> Option<FocusTarget<Id>> {
    if inputs.locked {
        return inputs.lock_surface.clone().map(FocusTarget::Lock);
    }

    let exclusive = inputs
        .layers
        .iter()
        .enumerate()
        .filter(|(_, layer)| {
            layer.interactivity == Interactivity::Exclusive && layer.level >= LayerLevel::Top
        })
        // Highest layer wins; within a layer the most recently mapped one.
        .max_by_key(|(index, layer)| (layer.level, *index));
    if let Some((_, layer)) = exclusive {
        return Some(FocusTarget::Layer(layer.id.clone()));
    }

    if let Some(requested) = &inputs.requested_layer {
        let still_wants_focus = inputs.layers.iter().any(|layer| {
            &layer.id == requested && layer.interactivity != Interactivity::None
        });
        if still_wants_focus {
            return Some(FocusTarget::Layer(requested.clone()));
        }
    }

    inputs.top_window.clone().map(FocusTarget::Window)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn layer(id: u32, level: LayerLevel, interactivity: Interactivity) -> LayerCandidate<u32> {
        LayerCandidate {
            id,
            level,
            interactivity,
        }
    }

    fn inputs(layers: &[LayerCandidate<u32>]) -> FocusInputs<'_, u32> {
        FocusInputs {
            locked: false,
            lock_surface: None,
            layers,
            requested_layer: None,
            top_window: Some(1),
        }
    }

    #[test]
    fn top_window_gets_focus_without_layers() {
        assert_eq!(choose_focus(&inputs(&[])), Some(FocusTarget::Window(1)));
    }

    #[test]
    fn no_window_means_no_focus() {
        let mut state = inputs(&[]);
        state.top_window = None;
        assert_eq!(choose_focus(&state), None);
    }

    #[test]
    fn locked_session_focuses_lock_surface() {
        let mut state = inputs(&[]);
        state.locked = true;
        state.lock_surface = Some(7);
        assert_eq!(choose_focus(&state), Some(FocusTarget::Lock(7)));
    }

    #[test]
    fn locked_session_without_lock_surface_focuses_nothing() {
        let layers = [layer(5, LayerLevel::Overlay, Interactivity::Exclusive)];
        let mut state = inputs(&layers);
        state.locked = true;
        assert_eq!(choose_focus(&state), None);
    }

    #[test]
    fn exclusive_top_layer_beats_window() {
        let layers = [layer(5, LayerLevel::Top, Interactivity::Exclusive)];
        assert_eq!(choose_focus(&inputs(&layers)), Some(FocusTarget::Layer(5)));
    }

    #[test]
    fn exclusive_bottom_layer_does_not_steal_focus() {
        let layers = [layer(5, LayerLevel::Bottom, Interactivity::Exclusive)];
        assert_eq!(choose_focus(&inputs(&layers)), Some(FocusTarget::Window(1)));
    }

    #[test]
    fn overlay_exclusive_beats_top_exclusive_regardless_of_order() {
        let layers = [
            layer(6, LayerLevel::Overlay, Interactivity::Exclusive),
            layer(5, LayerLevel::Top, Interactivity::Exclusive),
        ];
        assert_eq!(choose_focus(&inputs(&layers)), Some(FocusTarget::Layer(6)));
    }

    #[test]
    fn newest_exclusive_wins_within_same_layer() {
        let layers = [
            layer(5, LayerLevel::Top, Interactivity::Exclusive),
            layer(6, LayerLevel::Top, Interactivity::Exclusive),
        ];
        assert_eq!(choose_focus(&inputs(&layers)), Some(FocusTarget::Layer(6)));
    }

    #[test]
    fn requested_on_demand_layer_beats_window() {
        let layers = [layer(5, LayerLevel::Top, Interactivity::OnDemand)];
        let mut state = inputs(&layers);
        state.requested_layer = Some(5);
        assert_eq!(choose_focus(&state), Some(FocusTarget::Layer(5)));
    }

    #[test]
    fn on_demand_layer_is_not_focused_unless_requested() {
        let layers = [layer(5, LayerLevel::Top, Interactivity::OnDemand)];
        assert_eq!(choose_focus(&inputs(&layers)), Some(FocusTarget::Window(1)));
    }

    #[test]
    fn requested_layer_that_dropped_interactivity_loses_focus() {
        let layers = [layer(5, LayerLevel::Top, Interactivity::None)];
        let mut state = inputs(&layers);
        state.requested_layer = Some(5);
        assert_eq!(choose_focus(&state), Some(FocusTarget::Window(1)));
    }

    #[test]
    fn requested_layer_that_was_unmapped_loses_focus() {
        let mut state = inputs(&[]);
        state.requested_layer = Some(5);
        assert_eq!(choose_focus(&state), Some(FocusTarget::Window(1)));
    }
}

#[cfg(test)]
mod direction_tests {
    use super::*;
    fn rect(x: i32, y: i32, w: i32, h: i32) -> Rectangle<i32, Logical> {
        Rectangle::new((x, y).into(), (w, h).into())
    }
    const RIGHT: FocusDirection = FocusDirection::Right;
    fn pick(source: Rectangle<i32, Logical>, candidates: &[(u8, Rectangle<i32, Logical>)], dir: FocusDirection) -> Option<u8> {
        directional_focus(source, rect(0, 0, 800, 600), candidates.iter().copied(), dir)
    }
    #[test]
    fn spatial_focus_all_four_directions() {
        let s = rect(300, 200, 100, 100);
        let c = [(1, rect(100, 200, 100, 100)), (2, rect(500, 200, 100, 100)),
                 (3, rect(300, 50, 100, 100)), (4, rect(300, 400, 100, 100))];
        for (dir, id) in [(FocusDirection::Left, 1), (RIGHT, 2), (FocusDirection::Up, 3), (FocusDirection::Down, 4)] {
            assert_eq!(pick(s, &c, dir), Some(id));
        }
    }
    #[test]
    fn spatial_focus_prefers_same_row_over_diagonal() {
        let s = rect(100, 200, 100, 100);
        assert_eq!(pick(s, &[(1, rect(205, 70, 100, 100)), (2, rect(400, 220, 100, 100))], RIGHT), Some(2));
    }
    #[test]
    fn spatial_focus_chooses_nearer_aligned_window() {
        let s = rect(100, 200, 100, 100);
        assert_eq!(pick(s, &[(1, rect(500, 200, 100, 100)), (2, rect(230, 210, 100, 100))], RIGHT), Some(2));
    }
    #[test]
    fn spatial_focus_falls_back_to_nearest_diagonal() {
        let s = rect(100, 200, 100, 100);
        assert_eq!(pick(s, &[(1, rect(500, 20, 100, 100)), (2, rect(220, 320, 100, 100))], RIGHT), Some(2));
    }
    #[test]
    fn spatial_focus_ignores_outside_and_same_center_and_does_not_wrap() {
        let s = rect(300, 200, 100, 100);
        assert_eq!(pick(s, &[(1, rect(100, 200, 100, 100)), (2, s), (3, rect(800, 200, 100, 100)),
            (4, rect(500, 200, 0, 100))], RIGHT), None);
        assert_eq!(pick(s, &[(1, rect(780, 220, 100, 100))], RIGHT), Some(1));
    }
    #[test]
    fn spatial_focus_stable_topmost_tie_and_overlapping_neighbor() {
        let s = rect(300, 200, 100, 100);
        let overlapping = rect(320, 200, 100, 100);
        assert_eq!(pick(s, &[(7, overlapping), (2, overlapping), (3, rect(420, 200, 100, 100))], RIGHT), Some(7));
    }
    #[test]
    fn spatial_focus_uses_wide_arithmetic_and_clips_source() {
        let output = rect(i32::MIN, i32::MIN, i32::MAX, i32::MAX);
        let s = rect(i32::MIN, i32::MIN, 1, 1);
        let c = rect(-100, -100, 20, 20);
        assert_eq!(directional_focus(s, output, [(1, c)], RIGHT), Some(1));
        assert_eq!(pick(rect(-200, 0, 100, 100), &[(1, rect(200, 0, 100, 100))], RIGHT), None);
    }
}
