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
