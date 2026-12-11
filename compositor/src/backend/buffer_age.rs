// SPDX-License-Identifier: GPL-3.0-or-later
//! Buffer age for the double-buffered direct scanout path.
//!
//! The two scanout buffers keep their pixels between frames, so a frame only
//! has to redraw what changed since that buffer was last drawn. Smithay's
//! `OutputDamageTracker` does this when it is told the buffer's age: how many
//! of its frames ago the buffer was drawn (0 means unknown contents, which
//! forces a full redraw).
//!
//! Every call into the tracker is counted, including frames that found no
//! damage and drew nothing. Counting those can only make an age larger than
//! needed, which redraws a little more and never too little.
//!
//! The tracker does not see a change of the clear colour (locking the session
//! or a new appearance), so such a frame is drawn in full.

/// Per-buffer frame numbers of the last draw, for `N` scanout buffers.
#[derive(Debug, Clone)]
pub(crate) struct BufferAges<const N: usize> {
    /// Tracker frames started so far.
    frame: u64,
    /// The frame that last drew into each buffer, or `None` if its contents
    /// are unknown (new buffers, a modeset, a failed frame).
    drawn: [Option<u64>; N],
    /// Clear colour of the last frame, as RGBA components.
    background: Option<[f32; 4]>,
}

impl<const N: usize> Default for BufferAges<N> {
    fn default() -> Self {
        Self { frame: 0, drawn: [None; N], background: None }
    }
}

impl<const N: usize> BufferAges<N> {
    /// Start a tracker frame that draws into buffer `index` over `background`
    /// and return the age to pass to the tracker. Unknown buffers report 0.
    pub(crate) fn begin(&mut self, index: usize, background: [f32; 4]) -> usize {
        if self.background.is_some_and(|last| last != background) {
            self.invalidate();
        }
        self.background = Some(background);
        self.frame = self.frame.saturating_add(1);
        self.drawn
            .get(index)
            .copied()
            .flatten()
            .and_then(|drawn| usize::try_from(self.frame.saturating_sub(drawn)).ok())
            .unwrap_or(0)
    }

    /// The frame started by the last `begin` drew into buffer `index`.
    pub(crate) fn drawn(&mut self, index: usize) {
        if let Some(slot) = self.drawn.get_mut(index) {
            *slot = Some(self.frame);
        }
    }

    /// Buffer contents can no longer be trusted, for example after a failed
    /// frame or when the damage tracker itself was replaced.
    pub(crate) fn invalidate(&mut self) {
        self.drawn = [None; N];
    }
}

#[cfg(test)]
const PLUM: [f32; 4] = [0.1, 0.05, 0.1, 1.0];

#[cfg(test)]
impl<const N: usize> BufferAges<N> {
    fn next(&mut self, index: usize) -> usize {
        self.begin(index, PLUM)
    }
}

#[cfg(test)]
mod tests {
    use super::{BufferAges, PLUM};

    #[test]
    fn fresh_buffers_are_drawn_in_full() {
        let mut ages = BufferAges::<2>::default();
        assert_eq!(ages.next(1), 0);
        ages.drawn(1);
        assert_eq!(ages.next(0), 0);
        ages.drawn(0);
    }

    #[test]
    fn alternating_buffers_are_two_frames_old() {
        let mut ages = BufferAges::<2>::default();
        for index in [1, 0] {
            ages.begin(index);
            ages.drawn(index);
        }
        for index in [1, 0, 1, 0] {
            assert_eq!(ages.begin(index), 2);
            ages.drawn(index);
        }
    }

    #[test]
    fn frame_without_damage_makes_the_buffer_older_not_younger() {
        let mut ages = BufferAges::<2>::default();
        ages.next(1);
        ages.drawn(1);
        ages.next(0);
        ages.drawn(0);
        // Nothing changed: the tracker drew nothing and nothing was flipped,
        // so the same back buffer is used again next time.
        assert_eq!(ages.next(1), 2);
        assert_eq!(ages.next(1), 3);
        ages.drawn(1);
        assert_eq!(ages.next(0), 3);
    }

    #[test]
    fn invalidated_buffers_are_drawn_in_full_again() {
        let mut ages = BufferAges::<2>::default();
        ages.next(1);
        ages.drawn(1);
        ages.invalidate();
        assert_eq!(ages.next(1), 0);
        assert_eq!(ages.next(0), 0);
    }

    #[test]
    fn unknown_index_reports_unknown_contents() {
        let mut ages = BufferAges::<2>::default();
        ages.drawn(5);
        assert_eq!(ages.next(5), 0);
    }

    #[test]
    fn new_clear_colour_draws_the_whole_frame() {
        let mut ages = BufferAges::<2>::default();
        for index in [1, 0] {
            ages.next(index);
            ages.drawn(index);
        }
        let locked = [0.0, 0.0, 0.0, 1.0];
        assert_eq!(ages.begin(1, locked), 0);
        ages.drawn(1);
        assert_eq!(ages.begin(0, locked), 0);
        ages.drawn(0);
        assert_eq!(ages.begin(1, locked), 2);
        assert_eq!(ages.next(0), 0);
    }
}
