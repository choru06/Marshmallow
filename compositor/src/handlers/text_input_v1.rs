// SPDX-License-Identifier: GPL-3.0-or-later
//! `zwp_text_input_v1` for Chromium and Electron, bridged to the running
//! `zwp_input_method_v2` (fcitx5 and similar).
//!
//! Smithay 0.7 connects input-method v2 only to text-input v3, and the calls
//! that activate the input method are crate-private. This module therefore
//! wraps Smithay's input-method dispatch instead of replacing it:
//!
//! * `zwp_input_method_manager_v2` and `zwp_input_method_v2` requests go
//!   through `State`'s own `Dispatch` impls, which observe them and then call
//!   Smithay's handlers unchanged. text-input v3 keeps working as before.
//! * The input-method object Smithay registers is found after dispatch by its
//!   protocol id: `New<I>` exposes no handle, and the object's user data is
//!   only attached once the creating request returns.
//! * Every batch this module sends to the input method ends with `done`.
//!   Smithay does not count those, so the `serial` of the input method's
//!   `commit` is reduced by our count before Smithay compares it with its own.
//!
//! The behaviour follows the text-input-unstable-v1 and
//! input-method-unstable-v2 protocol descriptions; no compositor code was
//! copied (see PROVENANCE.md).

use smithay::{
    reexports::{
        wayland_protocols::wp::text_input::{
            zv1::server::{
                zwp_text_input_manager_v1::{self, ZwpTextInputManagerV1},
                zwp_text_input_v1::{self, PreeditStyle, ZwpTextInputV1},
            },
            zv3::server::zwp_text_input_v3::{ContentHint, ContentPurpose},
        },
        wayland_protocols_misc::zwp_input_method_v2::server::{
            zwp_input_method_manager_v2::{self, ZwpInputMethodManagerV2},
            zwp_input_method_v2::{self, ZwpInputMethodV2},
        },
        wayland_server::{
            backend::{ClientId, ObjectId},
            protocol::wl_surface::WlSurface,
            Client, DataInit, Dispatch, DisplayHandle, GlobalDispatch, New, Resource, WEnum,
        },
    },
    utils::{Logical, Rectangle},
    wayland::{
        input_method::{
            InputMethodHandler, InputMethodManagerState, InputMethodUserData, PopupParent,
            PopupSurface,
        },
        text_input::TextInputSeat,
    },
};
use tracing::{debug, warn};

use crate::state::State;

/// `zwp_text_input_manager_v1` has a single version.
const MANAGER_VERSION: u32 = 1;

/// Upper bound for the protocol-id search of a new input method. Client ids
/// are allocated densely from 1, so a real input method is found after a few
/// lookups; the bound only stops a broken search.
const INPUT_METHOD_ID_SEARCH_LIMIT: u32 = 1 << 18;

/// The v1 and v3 `content_hint` bits share their meaning up to `multiline`.
const SHARED_HINT_BITS: u32 = 0x3ff;

pub fn register(dh: &DisplayHandle) {
    // Like text-input v3, any client may ask for input; only the focused
    // client's requests reach the input method.
    dh.create_global::<State, ZwpTextInputManagerV1, _>(MANAGER_VERSION, ());
}

/// Bridge state. Only one v1 text input is active at a time, on the
/// keyboard-focused client.
#[derive(Debug, Default)]
pub struct TextInputV1State {
    active: Option<Active>,
    input_method: Option<TrackedInputMethod>,
    /// Every input-method object seen so far, so the search for a new one
    /// skips objects Smithay already made unavailable.
    seen_input_methods: Vec<ZwpInputMethodV2>,
    /// Clients that created an input method during the current dispatch.
    pending_search: Vec<Client>,
    batch: ImBatch,
    popup: Option<PopupSurface>,
}

#[derive(Debug)]
struct Active {
    text_input: ZwpTextInputV1,
    surface: WlSurface,
    /// Last `commit_state` serial, echoed in preedit and commit events.
    serial: u32,
    has_preedit: bool,
    cursor_rectangle: Option<Rectangle<i32, Logical>>,
}

#[derive(Debug)]
struct TrackedInputMethod {
    object: ZwpInputMethodV2,
    /// `done` events sent by this module that Smithay's serial lacks.
    extra_dones: u32,
}

/// Input-method state that becomes visible on its next `commit`.
#[derive(Debug, Default, Clone, PartialEq, Eq)]
pub struct ImBatch {
    pub commit: Option<String>,
    /// Text, cursor begin and cursor end in bytes (-1 hides the cursor).
    pub preedit: Option<(String, i32, i32)>,
    /// Bytes before and after the cursor.
    pub delete: Option<(u32, u32)>,
}

/// One text-input v1 event, in the order it must be sent.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum V1Event {
    DeleteSurrounding { index: i32, length: u32 },
    Commit(String),
    PreeditStyling { index: u32, length: u32, selection: bool },
    PreeditCursor(i32),
    Preedit(String),
}

/// Translates one input-method commit into text-input v1 events.
///
/// input-method v2 replaces the whole preedit on every commit, while v1 only
/// clears it on `commit_string` or a new `preedit_string`. `had_preedit` says
/// whether the client still shows an older preedit; the returned flag is the
/// new value.
pub fn translate_batch(batch: ImBatch, had_preedit: bool) -> (Vec<V1Event>, bool) {
    let mut events = Vec::new();
    let mut has_preedit = had_preedit;
    if batch.delete.is_some() || batch.commit.is_some() {
        if let Some((before, after)) = batch.delete {
            // v1 deletes relative to the cursor and applies the deletion with
            // the following commit_string.
            let before = before.min(i32::MAX as u32);
            events.push(V1Event::DeleteSurrounding {
                index: -(before as i32),
                length: before.saturating_add(after),
            });
        }
        events.push(V1Event::Commit(batch.commit.unwrap_or_default()));
        // commit_string removes any composing text on the client.
        has_preedit = false;
    }
    match batch.preedit {
        Some((text, begin, end)) if !text.is_empty() => {
            let len = u32::try_from(text.len()).unwrap_or(u32::MAX);
            let clamp = |value: i32| u32::try_from(value).ok().map(|value| value.min(len));
            events.push(V1Event::PreeditStyling { index: 0, length: len, selection: false });
            if let (Some(begin), Some(end)) = (clamp(begin), clamp(end)) {
                if begin < end {
                    events.push(V1Event::PreeditStyling {
                        index: begin,
                        length: end - begin,
                        selection: true,
                    });
                }
            }
            let caret = clamp(end).or_else(|| clamp(begin)).unwrap_or(len);
            events.push(V1Event::PreeditCursor(i32::try_from(caret).unwrap_or(i32::MAX)));
            events.push(V1Event::Preedit(text));
            has_preedit = true;
        }
        _ if has_preedit => {
            events.push(V1Event::Preedit(String::new()));
            has_preedit = false;
        }
        _ => {}
    }
    (events, has_preedit)
}

/// Maps v1 `content_hint`/`content_purpose` values to the v3 values that
/// input-method v2 carries. The purposes differ from `date` on, where v3
/// inserted `pin`.
pub fn content_type_to_v3(hint: u32, purpose: u32) -> (ContentHint, ContentPurpose) {
    let hint = ContentHint::from_bits_truncate(hint & SHARED_HINT_BITS);
    let purpose = match purpose {
        0..=8 => purpose,
        9..=12 => purpose + 1,
        _ => 0,
    };
    (hint, ContentPurpose::try_from(purpose).unwrap_or(ContentPurpose::Normal))
}

fn same_client(a: &impl Resource, b: &impl Resource) -> bool {
    a.id().same_client_as(&b.id())
}

impl State {
    fn keyboard_focus(&self) -> Option<WlSurface> {
        self.seat.get_keyboard().and_then(|keyboard| keyboard.current_focus())
    }

    /// A v3 text input owns the input method while it is enabled.
    fn text_input_v3_active(&self) -> bool {
        let mut active = false;
        self.seat.text_input().with_active_text_input(|_, _| active = true);
        active
    }

    /// Whether the keyboard-focused client has an enabled text input, v3 or
    /// v1. Smithay 0.7 delivers text-input v3 only while an input method is
    /// connected, so a v3 client counts from then on; v1 does not depend on it.
    pub(crate) fn text_input_active(&self) -> bool {
        self.text_input_v3_active()
            || self.text_input_v1.active.as_ref().is_some_and(|active| {
                self.keyboard_focus().is_some_and(|focus| same_client(&focus, &active.surface))
            })
    }

    /// Sends one batch to the input method, terminated by `done`.
    fn send_to_input_method(&mut self, send: impl FnOnce(&ZwpInputMethodV2)) {
        if let Some(tracked) = self.text_input_v1.input_method.as_mut() {
            if tracked.object.is_alive() {
                send(&tracked.object);
                tracked.object.done();
                tracked.extra_dones = tracked.extra_dones.wrapping_add(1);
            }
        }
    }

    fn activate_input_method_for_v1(&mut self) {
        let Some(active) = self.text_input_v1.active.as_ref() else { return };
        let surface = active.surface.clone();
        let rectangle = active.cursor_rectangle;
        self.text_input_v1.batch = ImBatch::default();
        self.send_to_input_method(|im| im.activate());
        // Re-parent the candidate popup to the v1 surface, as Smithay does
        // for v3 activation.
        if let Some(mut popup) = self.text_input_v1.popup.clone().filter(PopupSurface::alive) {
            if popup.get_parent().is_some() {
                self.dismiss_popup(popup.clone());
            }
            let location = self.parent_geometry(&surface);
            popup.set_parent(Some(PopupParent { surface, location }));
            if let Some(rect) = rectangle {
                popup.set_text_input_rectangle(rect.loc.x, rect.loc.y, rect.size.w, rect.size.h);
            }
            self.new_popup(popup);
        }
    }

    /// Ends the active v1 session. `notify_input_method` is false when
    /// Smithay already deactivated the input method (keyboard focus change).
    fn deactivate_text_input_v1(&mut self, notify_input_method: bool) {
        let Some(active) = self.text_input_v1.active.take() else { return };
        if active.text_input.is_alive() {
            if active.has_preedit {
                active.text_input.preedit_string(active.serial, String::new(), String::new());
            }
            active.text_input.leave();
        }
        self.text_input_v1.batch = ImBatch::default();
        if notify_input_method {
            self.send_to_input_method(|im| im.deactivate());
        }
        if let Some(mut popup) = self.text_input_v1.popup.clone() {
            if popup.get_parent().is_some() {
                self.dismiss_popup(popup.clone());
            }
            popup.set_parent(None);
            self.text_input_v1.popup = Some(popup);
        }
    }

    fn text_input_v1_request(&mut self, text_input: &ZwpTextInputV1, request: zwp_text_input_v1::Request) {
        self.resolve_pending_input_methods();
        let is_active = self
            .text_input_v1
            .active
            .as_ref()
            .is_some_and(|active| &active.text_input == text_input);
        match request {
            zwp_text_input_v1::Request::Activate { seat: _, surface } => {
                let focused = self
                    .keyboard_focus()
                    .is_some_and(|focus| same_client(&focus, &surface) && same_client(&surface, text_input));
                if !focused {
                    debug!("ignoring text-input v1 activation from an unfocused client");
                    return;
                }
                if self.text_input_v3_active() {
                    debug!("ignoring text-input v1 activation while a v3 text input is enabled");
                    return;
                }
                if is_active
                    && self.text_input_v1.active.as_ref().is_some_and(|active| active.surface == surface)
                {
                    return;
                }
                self.deactivate_text_input_v1(true);
                text_input.enter(&surface);
                self.text_input_v1.active = Some(Active {
                    text_input: text_input.clone(),
                    surface,
                    serial: 0,
                    has_preedit: false,
                    cursor_rectangle: None,
                });
                self.activate_input_method_for_v1();
            }
            zwp_text_input_v1::Request::Deactivate { seat: _ } if is_active => {
                self.deactivate_text_input_v1(true);
            }
            zwp_text_input_v1::Request::SetSurroundingText { text, cursor, anchor } if is_active => {
                self.send_to_input_method(|im| im.surrounding_text(text, cursor, anchor));
            }
            zwp_text_input_v1::Request::SetContentType { hint, purpose } if is_active => {
                let hint = match hint {
                    WEnum::Value(hint) => hint.bits(),
                    WEnum::Unknown(raw) => raw,
                };
                let purpose = match purpose {
                    WEnum::Value(purpose) => u32::from(purpose),
                    WEnum::Unknown(raw) => raw,
                };
                let (hint, purpose) = content_type_to_v3(hint, purpose);
                self.send_to_input_method(|im| im.content_type(hint, purpose));
            }
            zwp_text_input_v1::Request::SetCursorRectangle { x, y, width, height } if is_active => {
                let rect = Rectangle::new((x, y).into(), (width, height).into());
                let mut typed_on = None;
                if let Some(active) = self.text_input_v1.active.as_mut() {
                    active.cursor_rectangle = Some(rect);
                    typed_on = Some(active.surface.clone());
                }
                // A magnified view keeps the text being typed in sight.
                if let Some(surface) = typed_on {
                    self.zoom_follow_caret(&surface, rect);
                }
                if let Some(mut popup) = self.text_input_v1.popup.clone().filter(PopupSurface::alive) {
                    if popup.get_parent().is_some() {
                        popup.set_text_input_rectangle(x, y, width, height);
                        self.popup_repositioned(popup);
                    }
                }
            }
            zwp_text_input_v1::Request::CommitState { serial } if is_active => {
                if let Some(active) = self.text_input_v1.active.as_mut() {
                    active.serial = serial;
                }
            }
            zwp_text_input_v1::Request::Reset if is_active => {
                // input-method v2 has no reset. The client drops its own
                // preedit, so only forget that it had one.
                if let Some(active) = self.text_input_v1.active.as_mut() {
                    active.has_preedit = false;
                }
            }
            // show/hide_input_panel, preferred language and invoke_action
            // have no input-method v2 counterpart.
            _ => {}
        }
    }

    /// Remembers the clients whose new input method must be looked up once
    /// the creating request has finished.
    fn queue_input_method_search(&mut self, client: &Client) {
        if self.text_input_v1.pending_search.is_empty() {
            self.loop_handle.insert_idle(|state| state.resolve_pending_input_methods());
        }
        self.text_input_v1.pending_search.push(client.clone());
    }

    pub(crate) fn resolve_pending_input_methods(&mut self) {
        let clients = std::mem::take(&mut self.text_input_v1.pending_search);
        if clients.is_empty() {
            return;
        }
        self.text_input_v1.seen_input_methods.retain(Resource::is_alive);
        let dh = self.display_handle.clone();
        for client in clients {
            let seen: Vec<ObjectId> =
                self.text_input_v1.seen_input_methods.iter().map(Resource::id).collect();
            let found = (1..INPUT_METHOD_ID_SEARCH_LIMIT).find_map(|id| {
                let im = client.object_from_protocol_id::<ZwpInputMethodV2>(&dh, id).ok()?;
                let ours = im.data::<InputMethodUserData<State>>().is_some();
                (ours && !seen.contains(&im.id())).then_some(im)
            });
            let Some(im) = found else {
                warn!("cannot find the new input method for text-input v1");
                continue;
            };
            self.text_input_v1.seen_input_methods.push(im.clone());
            match self.text_input_v1.input_method.as_mut() {
                // Smithay keeps the first live input method, marks the newer
                // one unavailable and resets the serial of the kept one.
                Some(tracked) if tracked.object.is_alive() => tracked.extra_dones = 0,
                _ => {
                    self.text_input_v1.input_method = Some(TrackedInputMethod { object: im, extra_dones: 0 });
                    if self.text_input_v1.active.is_some() {
                        self.activate_input_method_for_v1();
                    }
                }
            }
        }
    }

    /// Applies one input-method request to the v1 bridge. Returns the request
    /// to pass on to Smithay, with the commit serial corrected.
    fn observe_input_method_request(
        &mut self,
        input_method: &ZwpInputMethodV2,
        request: zwp_input_method_v2::Request,
    ) -> (zwp_input_method_v2::Request, bool) {
        self.resolve_pending_input_methods();
        let Some(tracked) = self
            .text_input_v1
            .input_method
            .as_ref()
            .filter(|tracked| &tracked.object == input_method)
        else {
            return (request, false);
        };
        let batch = &mut self.text_input_v1.batch;
        match request {
            zwp_input_method_v2::Request::CommitString { text } => {
                batch.commit = Some(text.clone());
                (zwp_input_method_v2::Request::CommitString { text }, false)
            }
            zwp_input_method_v2::Request::SetPreeditString { text, cursor_begin, cursor_end } => {
                batch.preedit = Some((text.clone(), cursor_begin, cursor_end));
                (zwp_input_method_v2::Request::SetPreeditString { text, cursor_begin, cursor_end }, false)
            }
            zwp_input_method_v2::Request::DeleteSurroundingText { before_length, after_length } => {
                batch.delete = Some((before_length, after_length));
                (
                    zwp_input_method_v2::Request::DeleteSurroundingText { before_length, after_length },
                    false,
                )
            }
            zwp_input_method_v2::Request::Commit { serial } => {
                let serial = serial.wrapping_sub(tracked.extra_dones);
                (zwp_input_method_v2::Request::Commit { serial }, true)
            }
            other => (other, false),
        }
    }

    /// Delivers the input method's committed batch to the active v1 client.
    fn flush_input_method_batch(&mut self) {
        let batch = std::mem::take(&mut self.text_input_v1.batch);
        if self.text_input_v3_active() {
            return;
        }
        let Some(active) = self.text_input_v1.active.as_mut() else { return };
        if !active.text_input.is_alive() {
            return;
        }
        let (events, has_preedit) = translate_batch(batch, active.has_preedit);
        active.has_preedit = has_preedit;
        let serial = active.serial;
        for event in events {
            match event {
                V1Event::DeleteSurrounding { index, length } => {
                    active.text_input.delete_surrounding_text(index, length)
                }
                V1Event::Commit(text) => active.text_input.commit_string(serial, text),
                V1Event::PreeditStyling { index, length, selection } => {
                    let style = if selection { PreeditStyle::Selection } else { PreeditStyle::Underline };
                    active.text_input.preedit_styling(index, length, style);
                }
                V1Event::PreeditCursor(index) => active.text_input.preedit_cursor(index),
                V1Event::Preedit(text) => active.text_input.preedit_string(serial, text, String::new()),
            }
        }
    }

    /// Called from `InputMethodHandler::new_popup`.
    pub(crate) fn remember_input_method_popup(&mut self, popup: &PopupSurface) {
        let mut popup = popup.clone();
        if let Some(rect) = self.text_input_v1.active.as_ref().and_then(|active| active.cursor_rectangle) {
            if popup.get_parent().is_some() {
                popup.set_text_input_rectangle(rect.loc.x, rect.loc.y, rect.size.w, rect.size.h);
            }
        }
        self.text_input_v1.popup = Some(popup);
    }

    /// Called from `SeatHandler::focus_changed`. Smithay has already sent the
    /// input method `deactivate` when the focused surface changed.
    pub(crate) fn text_input_v1_focus_changed(&mut self, focused: Option<&WlSurface>) {
        let keep = self
            .text_input_v1
            .active
            .as_ref()
            .is_some_and(|active| focused == Some(&active.surface));
        if !keep {
            self.deactivate_text_input_v1(false);
        }
    }
}

impl GlobalDispatch<ZwpTextInputManagerV1, ()> for State {
    fn bind(
        _: &mut Self,
        _: &DisplayHandle,
        _: &Client,
        resource: New<ZwpTextInputManagerV1>,
        _: &(),
        init: &mut DataInit<'_, Self>,
    ) {
        init.init(resource, ());
    }
}

impl Dispatch<ZwpTextInputManagerV1, ()> for State {
    fn request(
        _: &mut Self,
        _: &Client,
        _: &ZwpTextInputManagerV1,
        request: zwp_text_input_manager_v1::Request,
        _: &(),
        _: &DisplayHandle,
        init: &mut DataInit<'_, Self>,
    ) {
        if let zwp_text_input_manager_v1::Request::CreateTextInput { id } = request {
            init.init(id, ());
        }
    }
}

impl Dispatch<ZwpTextInputV1, ()> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        resource: &ZwpTextInputV1,
        request: zwp_text_input_v1::Request,
        _: &(),
        _: &DisplayHandle,
        _: &mut DataInit<'_, Self>,
    ) {
        state.text_input_v1_request(resource, request);
    }

    fn destroyed(state: &mut Self, _: ClientId, resource: &ZwpTextInputV1, _: &()) {
        if state.text_input_v1.active.as_ref().is_some_and(|active| &active.text_input == resource) {
            state.deactivate_text_input_v1(true);
        }
    }
}

// The input-method globals keep Smithay's implementation; only the manager
// and the input-method object are observed on the way through.
smithay::reexports::wayland_server::delegate_global_dispatch!(State: [
    ZwpInputMethodManagerV2: smithay::wayland::input_method::InputMethodManagerGlobalData
] => InputMethodManagerState);
smithay::reexports::wayland_server::delegate_dispatch!(State: [
    smithay::reexports::wayland_protocols_misc::zwp_input_method_v2::server::zwp_input_method_keyboard_grab_v2::ZwpInputMethodKeyboardGrabV2:
    smithay::wayland::input_method::InputMethodKeyboardUserData<State>
] => InputMethodManagerState);
smithay::reexports::wayland_server::delegate_dispatch!(State: [
    smithay::reexports::wayland_protocols_misc::zwp_input_method_v2::server::zwp_input_popup_surface_v2::ZwpInputPopupSurfaceV2:
    smithay::wayland::input_method::InputMethodPopupSurfaceUserData
] => InputMethodManagerState);

impl Dispatch<ZwpInputMethodManagerV2, ()> for State {
    fn request(
        state: &mut Self,
        client: &Client,
        resource: &ZwpInputMethodManagerV2,
        request: zwp_input_method_manager_v2::Request,
        data: &(),
        dh: &DisplayHandle,
        init: &mut DataInit<'_, Self>,
    ) {
        let creates = matches!(request, zwp_input_method_manager_v2::Request::GetInputMethod { .. });
        <InputMethodManagerState as Dispatch<ZwpInputMethodManagerV2, (), State>>::request(
            state, client, resource, request, data, dh, init,
        );
        if creates {
            state.queue_input_method_search(client);
        }
    }

    fn destroyed(state: &mut Self, client: ClientId, resource: &ZwpInputMethodManagerV2, data: &()) {
        <InputMethodManagerState as Dispatch<ZwpInputMethodManagerV2, (), State>>::destroyed(
            state, client, resource, data,
        );
    }
}

impl Dispatch<ZwpInputMethodV2, InputMethodUserData<State>> for State {
    fn request(
        state: &mut Self,
        client: &Client,
        resource: &ZwpInputMethodV2,
        request: zwp_input_method_v2::Request,
        data: &InputMethodUserData<State>,
        dh: &DisplayHandle,
        init: &mut DataInit<'_, Self>,
    ) {
        let (request, commit) = state.observe_input_method_request(resource, request);
        <InputMethodManagerState as Dispatch<ZwpInputMethodV2, InputMethodUserData<State>, State>>::request(
            state, client, resource, request, data, dh, init,
        );
        if commit {
            state.flush_input_method_batch();
        }
    }

    fn destroyed(state: &mut Self, client: ClientId, resource: &ZwpInputMethodV2, data: &InputMethodUserData<State>) {
        if state.text_input_v1.input_method.as_ref().is_some_and(|tracked| &tracked.object == resource) {
            state.text_input_v1.input_method = None;
            state.text_input_v1.batch = ImBatch::default();
        }
        <InputMethodManagerState as Dispatch<ZwpInputMethodV2, InputMethodUserData<State>, State>>::destroyed(
            state, client, resource, data,
        );
    }
}

#[cfg(test)]
#[path = "text_input_v1_tests.rs"]
mod tests;
