// SPDX-License-Identifier: GPL-3.0-or-later
//! ext-image-copy-capture-v1 with ext-image-capture-source-v1 output and
//! toplevel sources, restricted to trusted clients like wlr-screencopy.
//!
//! This is the capture API that xdg-desktop-portal backends move to. A
//! session captures one output or one window. Output frames come from the
//! same retained, damage-tracked targets as wlr-screencopy, so both
//! protocols share the rendering, the read-back and the server-wide quota.
//! Window frames come from a retained target per window that holds the
//! window's own surfaces only: no other window, layer, cursor or
//! compositor decoration, and nothing outside the window geometry.
//!
//! - The first frame of a session completes at once. Later frames wait until
//!   the output changed since the session's previous frame, so a static
//!   desktop costs nothing and clients are paced by real changes.
//! - Output buffers are in the output's buffer orientation (mode size); the
//!   frame's `transform` event carries the output transform. Window buffers
//!   are upright, the window geometry at the scale of the output it is on.
//! - SHM buffers may be ARGB8888 or XRGB8888 with any stride that holds a
//!   row. Dmabufs are offered when the output renders with GLES and EGL names
//!   a render node; they are filled by a GPU blit without a read-back.
//! - Nothing is captured while the session is locking or locked. Frames
//!   asked for meanwhile wait and complete with post-unlock content.
//! - A session stops when its output goes away or its window closes. A
//!   changed mode or window size resends the buffer constraints and fails a
//!   frame whose buffer no longer fits.
//! - Cursor sessions are not offered as content: their capture session is
//!   stopped at once. `paint_cursors` paints the cursor into output frames.

use smithay::{
    backend::allocator::{dmabuf::Dmabuf, Buffer as _, Fourcc},
    output::Output,
    reexports::{
        wayland_protocols::ext::{
            foreign_toplevel_list::v1::server::ext_foreign_toplevel_handle_v1::ExtForeignToplevelHandleV1,
            image_capture_source::v1::server::{
                ext_foreign_toplevel_image_capture_source_manager_v1::{
                    self, ExtForeignToplevelImageCaptureSourceManagerV1,
                },
                ext_image_capture_source_v1::{self, ExtImageCaptureSourceV1},
                ext_output_image_capture_source_manager_v1::{self, ExtOutputImageCaptureSourceManagerV1},
            },
            image_copy_capture::v1::server::{
                ext_image_copy_capture_cursor_session_v1::{self, ExtImageCopyCaptureCursorSessionV1},
                ext_image_copy_capture_frame_v1::{self, ExtImageCopyCaptureFrameV1, FailureReason},
                ext_image_copy_capture_manager_v1::{self, ExtImageCopyCaptureManagerV1},
                ext_image_copy_capture_session_v1::{self, ExtImageCopyCaptureSessionV1},
            },
        },
        wayland_server::{
            backend::{ClientId, ObjectId},
            protocol::{wl_buffer::WlBuffer, wl_shm},
            Client, DataInit, Dispatch, DisplayHandle, GlobalDispatch, New, Resource,
        },
    },
    desktop::Window,
    utils::Transform,
    wayland::{dmabuf::get_dmabuf, foreign_toplevel_list::ForeignToplevelHandle, shm::with_buffer_contents},
};
use std::sync::Mutex;

use super::screencopy::{self, split_timestamp, validate_region, Lease, ShmStride};
use crate::{backend::ScreencopyCapture, render::screencopy_target::window_capture_layout, state::State};

/// Register the source managers and the capture manager. Sandboxed clients
/// see none of them.
pub fn register(dh: &DisplayHandle) {
    dh.create_global::<State, ExtOutputImageCaptureSourceManagerV1, _>(1, ());
    dh.create_global::<State, ExtForeignToplevelImageCaptureSourceManagerV1, _>(1, ());
    dh.create_global::<State, ExtImageCopyCaptureManagerV1, _>(1, ());
}

/// What an `ext_image_capture_source_v1` captures. `None` in [`SourceData`]
/// means the source was made from an output or window that no longer exists.
#[derive(Clone, Debug, PartialEq)]
pub(crate) enum CaptureSource {
    Output(Output),
    /// The ext-foreign-toplevel-list identifier of a window.
    Toplevel(String),
}

/// Where a source's frames come from right now.
enum Resolved {
    Output { output: Output, index: usize },
    Toplevel { id: String, window: Window, index: usize, scale: f64 },
}

impl Resolved {
    fn index(&self) -> usize {
        match self {
            Self::Output { index, .. } | Self::Toplevel { index, .. } => *index,
        }
    }
}

fn find_window(state: &State, id: &str) -> Option<Window> {
    state.stack.all().find(|window| State::foreign_identifier(window).as_deref() == Some(id)).cloned()
}

/// A window is drawn with the renderer, and at the scale, of the first
/// output it is on; windows on no output use the primary output.
fn resolve(state: &State, source: &CaptureSource) -> Option<Resolved> {
    match source {
        CaptureSource::Output(output) => {
            let index = screencopy::output_index(state, output)?;
            Some(Resolved::Output { output: output.clone(), index })
        }
        CaptureSource::Toplevel(id) => {
            let window = find_window(state, id)?;
            let output = state.space.outputs_for_element(&window).into_iter()
                .find(|output| screencopy::output_index(state, output).is_some())
                .unwrap_or_else(|| state.layout_primary());
            let index = screencopy::output_index(state, &output)?;
            let scale = output.current_scale().fractional_scale();
            Some(Resolved::Toplevel { id: id.clone(), window, index, scale })
        }
    }
}

pub struct SourceData(Option<CaptureSource>);

/// Live sessions. Stopped and destroyed sessions are removed.
#[derive(Default)]
pub struct ImageCopyCaptureState {
    sessions: Vec<Session>,
    /// Scratch indices for readers sharing a target during one repaint.
    readers: Vec<usize>,
    /// Retained window targets by toplevel identifier and the index of the
    /// output whose renderer drew them.
    toplevel_captures: Vec<(String, usize, ScreencopyCapture)>,
}

/// Buffer constraints the session advertised last.
#[derive(Clone, Debug, PartialEq, Eq)]
struct Constraints {
    size: (i32, i32),
    /// Render node `dev_t` and the dmabuf formats with their modifiers.
    dmabuf: Option<(u64, Vec<(Fourcc, Vec<u64>)>)>,
}

struct Session {
    resource: ExtImageCopyCaptureSessionV1,
    source: CaptureSource,
    paint_cursors: bool,
    constraints: Constraints,
    /// Generation of the session's previous frame; `None` before the first.
    seen: Option<u64>,
    /// The frame object created and not yet destroyed, if any.
    frame: Option<ExtImageCopyCaptureFrameV1>,
    /// The frame whose capture was requested and is not complete yet.
    waiting: Option<Waiting>,
    _lease: Lease,
}

impl Session {
    fn fail_waiting(&mut self, reason: FailureReason) {
        if let Some(waiting) = self.waiting.take() {
            if waiting.frame.is_alive() {
                waiting.frame.failed(reason);
            }
        }
    }

    fn update_constraints(&mut self, current: Constraints) {
        send_constraints(&self.resource, &current);
        self.constraints = current;
        self.seen = None;
        self.fail_waiting(FailureReason::BufferConstraints);
    }
}

struct Waiting {
    frame: ExtImageCopyCaptureFrameV1,
    buffer: WlBuffer,
    /// Set when `buffer` is a dmabuf; SHM otherwise.
    dmabuf: Option<Dmabuf>,
}

/// Requests a frame object accepts before and after `capture`.
#[derive(Default)]
struct FrameStage {
    buffer: Option<WlBuffer>,
    captured: bool,
}

pub struct FrameData {
    session: ObjectId,
    stage: Mutex<FrameStage>,
}

pub struct SessionData;

pub struct CursorSessionData {
    session_created: Mutex<bool>,
}

fn constraints(state: &mut State, resolved: &Resolved) -> Option<Constraints> {
    let size = match resolved {
        Resolved::Output { output, .. } => output.current_mode()?.size,
        Resolved::Toplevel { window, scale, .. } => window_capture_layout(window.geometry(), *scale)?.0,
    };
    // Same size limit as wlr-screencopy read-backs.
    validate_region((size.w, size.h), (0, 0, size.w, size.h))?;
    let info = state.screencopy_dmabuf_info(resolved.index());
    let dmabuf = match info.device {
        Some(device) if !info.formats.is_empty() => Some((device, info.formats)),
        _ => None,
    };
    Some(Constraints { size: (size.w, size.h), dmabuf })
}

fn send_constraints(session: &ExtImageCopyCaptureSessionV1, constraints: &Constraints) {
    session.buffer_size(constraints.size.0 as u32, constraints.size.1 as u32);
    session.shm_format(wl_shm::Format::Argb8888);
    session.shm_format(wl_shm::Format::Xrgb8888);
    if let Some((device, formats)) = &constraints.dmabuf {
        session.dmabuf_device(device.to_ne_bytes().to_vec());
        for (format, modifiers) in formats {
            session.dmabuf_format(*format as u32, modifier_bytes(modifiers));
        }
    }
    session.done();
}

/// Modifiers as the protocol's array of native-endian u64 values.
fn modifier_bytes(modifiers: &[u64]) -> Vec<u8> {
    modifiers.iter().flat_map(|modifier| modifier.to_ne_bytes()).collect()
}

/// Whether a client buffer matches the advertised constraints.
fn buffer_fits(buffer: &WlBuffer, dmabuf: Option<&Dmabuf>, constraints: &Constraints) -> bool {
    if let Some(dmabuf) = dmabuf {
        let size = dmabuf.size();
        let format = dmabuf.format();
        return dmabuf_fits((size.w, size.h), format.code, u64::from(format.modifier), constraints);
    }
    with_buffer_contents(buffer, |_, _, spec| {
        shm_fits((spec.width, spec.height), spec.stride, spec.format, constraints)
    })
    .unwrap_or(false)
}

fn dmabuf_fits(size: (i32, i32), code: Fourcc, modifier: u64, constraints: &Constraints) -> bool {
    size == constraints.size
        && constraints.dmabuf.as_ref().is_some_and(|(_, formats)| {
            formats.iter().any(|(format, modifiers)| *format == code && modifiers.contains(&modifier))
        })
}

fn shm_fits(size: (i32, i32), stride: i32, format: wl_shm::Format, constraints: &Constraints) -> bool {
    size == constraints.size
        && matches!(format, wl_shm::Format::Argb8888 | wl_shm::Format::Xrgb8888)
        && size.0.checked_mul(4).is_some_and(|row| stride >= row)
}

fn session_position(state: &State, id: &ObjectId) -> Option<usize> {
    state.image_copy_capture.sessions.iter().position(|session| session.resource.id() == *id)
}

/// Send `stopped`, fail a waiting frame and forget the session.
fn stop_session(state: &mut State, position: usize) {
    let mut session = state.image_copy_capture.sessions.swap_remove(position);
    session.fail_waiting(FailureReason::Stopped);
    if session.resource.is_alive() {
        session.resource.stopped();
    }
}

/// Refresh a target once for all its waiting readers. Positions are in
/// descending order so stopping a session cannot invalidate the next one.
fn attempt(state: &mut State, resolved: Resolved, positions: &[usize]) {
    let Some(current) = constraints(state, &resolved) else {
        for &position in positions {
            stop_session(state, position);
        }
        return;
    };
    let mut needed = false;
    for &position in positions {
        let session = &mut state.image_copy_capture.sessions[position];
        if session.waiting.as_ref().is_some_and(|waiting| !waiting.frame.is_alive()) {
            session.waiting = None;
        } else if session.constraints != current {
            session.update_constraints(current.clone());
        } else {
            needed = true;
        }
    }
    if !needed {
        return;
    }
    // constraints() already validated the entire buffer against the read-back limit.
    let region = screencopy::Region { x: 0, y: 0, width: current.size.0, height: current.size.1 };
    let transform = match &resolved {
        Resolved::Output { output, .. } => output.current_transform(),
        Resolved::Toplevel { .. } => Transform::Normal,
    };
    let deliver = |state: &mut State, index: usize, capture: &mut ScreencopyCapture| {
        #[cfg(test)]
        output_capture_tests::REFRESHES.with(|count| count.set(count.get() + 1));
        for &position in positions {
            let session = &mut state.image_copy_capture.sessions[position];
            let Some(waiting) = session.waiting.take() else { continue };
            let seen = session.seen;
            match deliver_frame(state, index, capture, &waiting, seen, region, transform) {
                Ok(Some(generation)) => state.image_copy_capture.sessions[position].seen = Some(generation),
                Ok(None) => state.image_copy_capture.sessions[position].waiting = Some(waiting),
                Err(error) => {
                    tracing::debug!(%error, "image copy capture failed");
                    waiting.frame.failed(FailureReason::Unknown);
                }
            }
        }
    };
    let result = match resolved {
        Resolved::Output { output, .. } => {
            let paint_cursors = state.image_copy_capture.sessions[positions[0]].paint_cursors;
            screencopy::with_refreshed_capture(state, &output, paint_cursors, deliver)
        }
        Resolved::Toplevel { id, window, index, scale } => {
            with_toplevel_capture(state, id, index, &window, scale, deliver)
        }
    };
    if let Err(error) = result {
        tracing::debug!(%error, "image copy capture refresh failed");
        for &position in positions {
            state.image_copy_capture.sessions[position].fail_waiting(FailureReason::Unknown);
        }
    }
}

/// Damage and completion remain relative to each session's last successful frame.
fn deliver_frame(
    state: &mut State,
    index: usize,
    capture: &mut ScreencopyCapture,
    waiting: &Waiting,
    seen: Option<u64>,
    region: screencopy::Region,
    transform: Transform,
) -> Result<Option<u64>, String> {
    let pixels = capture.pixels().ok_or("no screencopy target")?;
    let size = pixels.size();
    if (size.w, size.h) != (region.width, region.height) {
        return Err("target size differs from the constraints".to_string());
    }
    let generation = pixels.generation();
    let damage = pixels.damage_since(seen);
    if seen.is_some() && damage.as_ref().is_some_and(|rects| rects.is_empty()) {
        return Ok(None);
    }
    screencopy::deliver_buffer(state, index, capture, &waiting.buffer, waiting.dmabuf.as_ref(), region, ShmStride::AtLeastRow)?;
    let frame = &waiting.frame;
    frame.transform(transform.into());
    match damage {
        Some(rects) => {
            for rect in rects {
                frame.damage(rect.loc.x, rect.loc.y, rect.size.w, rect.size.h);
            }
        }
        None => frame.damage(0, 0, region.width, region.height),
    }
    let (hi, lo, nsec) = split_timestamp(state.clock.now().into());
    frame.presentation_time(hi, lo, nsec);
    frame.ready();
    Ok(Some(generation))
}

/// Like [`screencopy::with_refreshed_capture`], for a window's own target.
/// A target drawn by another output's renderer is dropped, not reused.
fn with_toplevel_capture(
    state: &mut State,
    id: String,
    index: usize,
    window: &Window,
    scale: f64,
    use_target: impl FnOnce(&mut State, usize, &mut ScreencopyCapture),
) -> Result<(), String> {
    let captures = &mut state.image_copy_capture.toplevel_captures;
    let mut capture = captures
        .iter()
        .position(|(entry, _, _)| entry == &id)
        .map(|position| captures.swap_remove(position))
        .filter(|(_, drawn_by, _)| *drawn_by == index)
        .map(|(_, _, capture)| capture)
        .unwrap_or_default();
    state.refresh_toplevel_capture(index, window, scale, &mut capture)?;
    use_target(state, index, &mut capture);
    state.image_copy_capture.toplevel_captures.push((id, index, capture));
    Ok(())
}

/// Retry frames of sessions on the output at `index`, just before it is
/// repainted. Called from wlr-screencopy's hook of the same name.
pub fn service_waiting(state: &mut State, index: usize) {
    if state.image_copy_capture.sessions.is_empty() || state.lock.is_locked() {
        // Pre-lock targets are gone. New requests wait for post-unlock content.
        return;
    }
    let mut readers = std::mem::take(&mut state.image_copy_capture.readers);
    for position in (0..state.image_copy_capture.sessions.len()).rev() {
        let sessions = &state.image_copy_capture.sessions;
        let session = &sessions[position];
        if session.waiting.is_none() {
            continue;
        }
        // Let the lowest matching index service the group, even if unchanged
        // frames stay pending. Window targets never include a cursor.
        let same_target = |other: &Session| {
            other.waiting.is_some() && other.source == session.source
                && (other.paint_cursors == session.paint_cursors || matches!(session.source, CaptureSource::Toplevel(_)))
        };
        if sessions[..position].iter().any(same_target) {
            continue;
        }
        let resolved = resolve(state, &session.source);
        if resolved.as_ref().is_some_and(|target| target.index() != index) {
            continue;
        }
        readers.clear();
        readers.extend((position..sessions.len()).rev().filter(|&i| same_target(&sessions[i])));
        if let Some(resolved) = resolved {
            attempt(state, resolved, &readers);
        } else {
            for &reader in &readers {
                stop_session(state, reader);
            }
        }
    }
    state.image_copy_capture.readers = readers;
}

/// Retire outstanding requests before locking. The session stays usable:
/// a new request made while locked waits for fresh post-unlock content.
pub fn invalidate(state: &mut State) {
    state.image_copy_capture.toplevel_captures.clear();
    for session in &mut state.image_copy_capture.sessions {
        session.seen = None;
        session.fail_waiting(FailureReason::Unknown);
    }
}

/// Stop window sessions whose window closed. Cheap when nobody captures a
/// window; called from every state refresh.
pub fn prune_closed(state: &mut State) {
    let captures = &state.image_copy_capture;
    let any_window = !captures.toplevel_captures.is_empty()
        || captures.sessions.iter().any(|session| matches!(session.source, CaptureSource::Toplevel(_)));
    if any_window {
        prune_outputs(state);
    }
}

/// Reconcile sessions without waiting for a repaint on a retired or resized output.
pub fn prune_outputs(state: &mut State) {
    let mut position = state.image_copy_capture.sessions.len();
    while position > 0 {
        position -= 1;
        let session = &state.image_copy_capture.sessions[position];
        let Some(resolved) = resolve(state, &session.source) else {
            stop_session(state, position);
            continue;
        };
        if let Resolved::Output { output, .. } = &resolved {
            if output.current_mode().map(|mode| (mode.size.w, mode.size.h)) == Some(session.constraints.size) {
                continue;
            }
            if let Some(current) = constraints(state, &resolved) {
                state.image_copy_capture.sessions[position].update_constraints(current);
            } else {
                stop_session(state, position);
            }
        }
    }
    let ImageCopyCaptureState { sessions, toplevel_captures, .. } = &mut state.image_copy_capture;
    toplevel_captures.retain(|(id, _, _)| {
        sessions.iter().any(|session| matches!(&session.source, CaptureSource::Toplevel(live) if live == id))
    });
}

impl GlobalDispatch<ExtOutputImageCaptureSourceManagerV1, ()> for State {
    fn can_view(client: Client, _: &()) -> bool {
        crate::state::is_trusted(&client)
    }

    fn bind(
        _: &mut Self,
        _: &DisplayHandle,
        _: &Client,
        resource: New<ExtOutputImageCaptureSourceManagerV1>,
        _: &(),
        init: &mut DataInit<'_, Self>,
    ) {
        init.init(resource, ());
    }
}

impl Dispatch<ExtOutputImageCaptureSourceManagerV1, ()> for State {
    fn request(
        _: &mut Self,
        _: &Client,
        _: &ExtOutputImageCaptureSourceManagerV1,
        request: ext_output_image_capture_source_manager_v1::Request,
        _: &(),
        _: &DisplayHandle,
        init: &mut DataInit<'_, Self>,
    ) {
        if let ext_output_image_capture_source_manager_v1::Request::CreateSource { source, output } = request {
            let output = Output::from_resource(&output).map(CaptureSource::Output);
            init.init(source, SourceData(output));
        }
    }
}

impl GlobalDispatch<ExtForeignToplevelImageCaptureSourceManagerV1, ()> for State {
    fn can_view(client: Client, _: &()) -> bool {
        crate::state::is_trusted(&client)
    }

    fn bind(
        _: &mut Self,
        _: &DisplayHandle,
        _: &Client,
        resource: New<ExtForeignToplevelImageCaptureSourceManagerV1>,
        _: &(),
        init: &mut DataInit<'_, Self>,
    ) {
        init.init(resource, ());
    }
}

impl Dispatch<ExtForeignToplevelImageCaptureSourceManagerV1, ()> for State {
    fn request(
        _: &mut Self,
        _: &Client,
        _: &ExtForeignToplevelImageCaptureSourceManagerV1,
        request: ext_foreign_toplevel_image_capture_source_manager_v1::Request,
        _: &(),
        _: &DisplayHandle,
        init: &mut DataInit<'_, Self>,
    ) {
        if let ext_foreign_toplevel_image_capture_source_manager_v1::Request::CreateSource { source, toplevel_handle } =
            request
        {
            init.init(source, SourceData(toplevel_source(&toplevel_handle)));
        }
    }
}

/// A closed or foreign handle makes a source whose sessions stop at once.
fn toplevel_source(handle: &ExtForeignToplevelHandleV1) -> Option<CaptureSource> {
    let handle = ForeignToplevelHandle::from_resource(handle)?;
    (!handle.is_closed()).then(|| CaptureSource::Toplevel(handle.identifier()))
}

impl Dispatch<ExtImageCaptureSourceV1, SourceData> for State {
    fn request(
        _: &mut Self,
        _: &Client,
        _: &ExtImageCaptureSourceV1,
        _: ext_image_capture_source_v1::Request,
        _: &SourceData,
        _: &DisplayHandle,
        _: &mut DataInit<'_, Self>,
    ) {
        // Only `destroy`, which does not affect sessions made from the source.
    }
}

impl GlobalDispatch<ExtImageCopyCaptureManagerV1, ()> for State {
    fn can_view(client: Client, _: &()) -> bool {
        crate::state::is_trusted(&client)
    }

    fn bind(
        _: &mut Self,
        _: &DisplayHandle,
        _: &Client,
        resource: New<ExtImageCopyCaptureManagerV1>,
        _: &(),
        init: &mut DataInit<'_, Self>,
    ) {
        init.init(resource, ());
    }
}

impl Dispatch<ExtImageCopyCaptureManagerV1, ()> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        manager: &ExtImageCopyCaptureManagerV1,
        request: ext_image_copy_capture_manager_v1::Request,
        _: &(),
        _: &DisplayHandle,
        init: &mut DataInit<'_, Self>,
    ) {
        match request {
            ext_image_copy_capture_manager_v1::Request::CreateSession { session, source, options } => {
                let Ok(options) = options.into_result() else {
                    manager.post_error(ext_image_copy_capture_manager_v1::Error::InvalidOption, "unknown capture option");
                    return;
                };
                let paint_cursors = options.contains(ext_image_copy_capture_manager_v1::Options::PaintCursors);
                let session = init.init(session, SessionData);
                start_session(state, session, source_of(&source), paint_cursors);
            }
            ext_image_copy_capture_manager_v1::Request::CreatePointerCursorSession { session, .. } => {
                init.init(session, CursorSessionData { session_created: Mutex::new(false) });
            }
            _ => {}
        }
    }
}

fn source_of(source: &ExtImageCaptureSourceV1) -> Option<CaptureSource> {
    source.data::<SourceData>().and_then(|data| data.0.clone())
}

fn start_session(state: &mut State, resource: ExtImageCopyCaptureSessionV1, source: Option<CaptureSource>, paint_cursors: bool) {
    let started = source.and_then(|source| {
        let resolved = resolve(state, &source)?;
        let constraints = constraints(state, &resolved)?;
        let lease = screencopy::acquire_lease(state)?;
        Some((source, constraints, lease))
    });
    let Some((source, constraints, lease)) = started else {
        resource.stopped();
        return;
    };
    send_constraints(&resource, &constraints);
    state.image_copy_capture.sessions.push(Session {
        resource,
        source,
        paint_cursors,
        constraints,
        seen: None,
        frame: None,
        waiting: None,
        _lease: lease,
    });
}

impl Dispatch<ExtImageCopyCaptureCursorSessionV1, CursorSessionData> for State {
    fn request(
        _: &mut Self,
        _: &Client,
        cursor_session: &ExtImageCopyCaptureCursorSessionV1,
        request: ext_image_copy_capture_cursor_session_v1::Request,
        data: &CursorSessionData,
        _: &DisplayHandle,
        init: &mut DataInit<'_, Self>,
    ) {
        if let ext_image_copy_capture_cursor_session_v1::Request::GetCaptureSession { session } = request {
            let Ok(mut created) = data.session_created.lock() else { return };
            if *created {
                cursor_session.post_error(
                    ext_image_copy_capture_cursor_session_v1::Error::DuplicateSession,
                    "get_capture_session sent twice",
                );
                return;
            }
            *created = true;
            // Cursor images are not offered separately; see the module docs.
            init.init(session, SessionData).stopped();
        }
    }
}

impl Dispatch<ExtImageCopyCaptureSessionV1, SessionData> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        session: &ExtImageCopyCaptureSessionV1,
        request: ext_image_copy_capture_session_v1::Request,
        _: &SessionData,
        _: &DisplayHandle,
        init: &mut DataInit<'_, Self>,
    ) {
        let ext_image_copy_capture_session_v1::Request::CreateFrame { frame } = request else { return };
        let position = session_position(state, &session.id());
        let busy = position
            .and_then(|position| state.image_copy_capture.sessions.get(position))
            .is_some_and(|live| live.frame.as_ref().is_some_and(|frame| frame.is_alive()));
        if busy {
            session.post_error(
                ext_image_copy_capture_session_v1::Error::DuplicateFrame,
                "create_frame sent before the previous frame was destroyed",
            );
            return;
        }
        let frame = init.init(frame, FrameData { session: session.id(), stage: Mutex::new(FrameStage::default()) });
        if let Some(live) = position.and_then(|position| state.image_copy_capture.sessions.get_mut(position)) {
            live.frame = Some(frame);
        }
    }

    fn destroyed(state: &mut Self, _: ClientId, session: &ExtImageCopyCaptureSessionV1, _: &SessionData) {
        let id = session.id();
        state.image_copy_capture.sessions.retain(|live| live.resource.id() != id);
    }
}

impl Dispatch<ExtImageCopyCaptureFrameV1, FrameData> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        frame: &ExtImageCopyCaptureFrameV1,
        request: ext_image_copy_capture_frame_v1::Request,
        data: &FrameData,
        _: &DisplayHandle,
        _: &mut DataInit<'_, Self>,
    ) {
        let Ok(mut stage) = data.stage.lock() else { return };
        let already_captured = |frame: &ExtImageCopyCaptureFrameV1| {
            frame.post_error(ext_image_copy_capture_frame_v1::Error::AlreadyCaptured, "frame was already captured");
        };
        match request {
            ext_image_copy_capture_frame_v1::Request::AttachBuffer { buffer } => {
                if stage.captured {
                    return already_captured(frame);
                }
                stage.buffer = Some(buffer);
            }
            ext_image_copy_capture_frame_v1::Request::DamageBuffer { x, y, width, height } => {
                if stage.captured {
                    return already_captured(frame);
                }
                if x < 0 || y < 0 || width <= 0 || height <= 0 {
                    frame.post_error(
                        ext_image_copy_capture_frame_v1::Error::InvalidBufferDamage,
                        "buffer damage must be inside the buffer",
                    );
                }
                // Every capture rewrites the whole buffer, which covers any
                // damage the client reports.
            }
            ext_image_copy_capture_frame_v1::Request::Capture => {
                if stage.captured {
                    return already_captured(frame);
                }
                let Some(buffer) = stage.buffer.clone() else {
                    frame.post_error(ext_image_copy_capture_frame_v1::Error::NoBuffer, "capture sent without a buffer");
                    return;
                };
                stage.captured = true;
                drop(stage);
                request_capture(state, frame, &data.session, buffer);
            }
            _ => {}
        }
    }

    fn destroyed(state: &mut Self, _: ClientId, frame: &ExtImageCopyCaptureFrameV1, data: &FrameData) {
        let id = frame.id();
        if let Some(position) = session_position(state, &data.session) {
            if let Some(session) = state.image_copy_capture.sessions.get_mut(position) {
                if session.frame.as_ref().is_some_and(|live| live.id() == id) {
                    session.frame = None;
                }
                if session.waiting.as_ref().is_some_and(|waiting| waiting.frame.id() == id) {
                    session.waiting = None;
                }
            }
        }
    }
}

fn request_capture(state: &mut State, frame: &ExtImageCopyCaptureFrameV1, session: &ObjectId, buffer: WlBuffer) {
    let Some(position) = session_position(state, session) else {
        // The session was stopped or never started.
        frame.failed(FailureReason::Stopped);
        return;
    };
    let dmabuf = get_dmabuf(&buffer).ok().cloned();
    let Some(live) = state.image_copy_capture.sessions.get_mut(position) else { return };
    if !buffer_fits(&buffer, dmabuf.as_ref(), &live.constraints) {
        frame.failed(FailureReason::BufferConstraints);
        return;
    }
    live.waiting = Some(Waiting { frame: frame.clone(), buffer, dmabuf });
    if state.lock.is_locked() {
        return;
    }
    let Some(resolved) = resolve(state, &state.image_copy_capture.sessions[position].source) else {
        stop_session(state, position);
        return;
    };
    attempt(state, resolved, &[position]);
}

#[cfg(test)]
mod tests {
    use super::*;

    fn constraints(dmabuf: bool) -> Constraints {
        Constraints {
            size: (64, 32),
            dmabuf: dmabuf.then(|| (7, vec![(Fourcc::Argb8888, vec![0, 5]), (Fourcc::Xrgb8888, vec![0])])),
        }
    }

    #[test]
    fn shm_buffers_need_the_size_a_supported_format_and_a_full_row() {
        let constraints = constraints(false);
        assert!(shm_fits((64, 32), 256, wl_shm::Format::Argb8888, &constraints));
        assert!(shm_fits((64, 32), 320, wl_shm::Format::Xrgb8888, &constraints), "padded rows are fine");
        assert!(!shm_fits((64, 32), 252, wl_shm::Format::Argb8888, &constraints), "short rows");
        assert!(!shm_fits((65, 32), 260, wl_shm::Format::Argb8888, &constraints), "wrong size");
        assert!(!shm_fits((64, 32), 256, wl_shm::Format::Rgb565, &constraints), "unoffered format");
    }

    #[test]
    fn dmabufs_need_an_offered_format_and_modifier() {
        assert!(dmabuf_fits((64, 32), Fourcc::Argb8888, 5, &constraints(true)));
        assert!(dmabuf_fits((64, 32), Fourcc::Xrgb8888, 0, &constraints(true)));
        assert!(!dmabuf_fits((64, 32), Fourcc::Xrgb8888, 5, &constraints(true)), "modifier of another format");
        assert!(!dmabuf_fits((64, 32), Fourcc::Abgr8888, 0, &constraints(true)), "unoffered format");
        assert!(!dmabuf_fits((32, 64), Fourcc::Argb8888, 0, &constraints(true)), "wrong size");
        assert!(!dmabuf_fits((64, 32), Fourcc::Argb8888, 0, &constraints(false)), "no dmabuf offered");
    }

    #[test]
    fn modifiers_are_native_endian_u64_arrays() {
        let bytes = modifier_bytes(&[1, u64::MAX]);
        assert_eq!(bytes.len(), 16);
        assert_eq!(bytes[..8], 1u64.to_ne_bytes());
        assert_eq!(bytes[8..], u64::MAX.to_ne_bytes());
    }
}

#[cfg(test)]
mod output_capture_tests {
    use crate::{
        backend::headless,
        test_support::{TestClient, TestServer},
    };
    use smithay::output::Mode;
    use wayland_client::{
        delegate_noop,
        protocol::{wl_buffer::WlBuffer, wl_registry::{self, WlRegistry}},
        Connection, Dispatch, EventQueue, QueueHandle, WEnum,
    };
    use wayland_protocols::ext::{
        image_capture_source::v1::client::{
            ext_image_capture_source_v1::ExtImageCaptureSourceV1,
            ext_output_image_capture_source_manager_v1::ExtOutputImageCaptureSourceManagerV1,
        },
        image_copy_capture::v1::client::{
            ext_image_copy_capture_frame_v1::{self as frame, ExtImageCopyCaptureFrameV1, FailureReason},
            ext_image_copy_capture_manager_v1::{ExtImageCopyCaptureManagerV1, Options},
            ext_image_copy_capture_session_v1::{self as session, ExtImageCopyCaptureSessionV1},
        },
    };
    use wayland_protocols_wlr::screencopy::v1::client::{
        zwlr_screencopy_frame_v1::{self as copy, ZwlrScreencopyFrameV1},
        zwlr_screencopy_manager_v1::ZwlrScreencopyManagerV1,
    };

    thread_local! {
        pub(super) static REFRESHES: std::cell::Cell<usize> = const { std::cell::Cell::new(0) };
    }

    #[derive(Debug, PartialEq)]
    enum Event {
        Size(u32, u32),
        Done,
        Stopped,
        Ready,
        Failed(FailureReason),
        CopyOffered,
        CopyReady,
        CopyFailed,
    }
    use Event::*;

    #[derive(Default)]
    struct Observer {
        sources: Option<ExtOutputImageCaptureSourceManagerV1>,
        images: Option<ExtImageCopyCaptureManagerV1>,
        copies: Option<ZwlrScreencopyManagerV1>,
        events: Vec<Event>,
    }

    impl Dispatch<WlRegistry, ()> for Observer {
        fn event(state: &mut Self, registry: &WlRegistry, event: wl_registry::Event, _: &(), _: &Connection, qh: &QueueHandle<Self>) {
            if let wl_registry::Event::Global { name, interface, .. } = event {
                match interface.as_str() {
                    "ext_output_image_capture_source_manager_v1" => state.sources = Some(registry.bind(name, 1, qh, ())),
                    "ext_image_copy_capture_manager_v1" => state.images = Some(registry.bind(name, 1, qh, ())),
                    "zwlr_screencopy_manager_v1" => state.copies = Some(registry.bind(name, 3, qh, ())),
                    _ => {}
                }
            }
        }
    }

    delegate_noop!(Observer: ignore ExtOutputImageCaptureSourceManagerV1);
    delegate_noop!(Observer: ignore ExtImageCaptureSourceV1);
    delegate_noop!(Observer: ignore ExtImageCopyCaptureManagerV1);
    delegate_noop!(Observer: ignore ZwlrScreencopyManagerV1);

    impl Dispatch<ExtImageCopyCaptureSessionV1, ()> for Observer {
        fn event(state: &mut Self, _: &ExtImageCopyCaptureSessionV1, event: session::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
            match event {
                session::Event::BufferSize { width, height } => state.events.push(Size(width, height)),
                session::Event::Done => state.events.push(Done),
                session::Event::Stopped => state.events.push(Stopped),
                _ => {}
            }
        }
    }

    impl Dispatch<ExtImageCopyCaptureFrameV1, ()> for Observer {
        fn event(state: &mut Self, _: &ExtImageCopyCaptureFrameV1, event: frame::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
            match event {
                frame::Event::Ready => state.events.push(Ready),
                frame::Event::Failed { reason: WEnum::Value(reason) } => state.events.push(Failed(reason)),
                _ => {}
            }
        }
    }

    impl Dispatch<ZwlrScreencopyFrameV1, ()> for Observer {
        fn event(state: &mut Self, _: &ZwlrScreencopyFrameV1, event: copy::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
            match event {
                copy::Event::BufferDone => state.events.push(CopyOffered),
                copy::Event::Ready { .. } => state.events.push(CopyReady),
                copy::Event::Failed => state.events.push(CopyFailed),
                _ => {}
            }
        }
    }

    struct Captures {
        server: TestServer,
        client: TestClient,
        queue: EventQueue<Observer>,
        observer: Observer,
    }

    impl Captures {
        fn new() -> Self {
            let mut server = TestServer::new();
            let extras = headless::virtual_outputs(&server.state.output, &[((320, 240), 60_000)]).unwrap();
            server.state.add_extra_outputs(extras);
            let client = server.connect();
            let queue = client.connection.new_event_queue();
            client.connection.display().get_registry(&queue.handle(), ());
            let mut captures = Self { server, client, queue, observer: Observer::default() };
            assert!(captures.events().is_empty());
            captures
        }

        fn events(&mut self) -> Vec<Event> {
            self.server.roundtrip(&mut self.client);
            self.queue.dispatch_pending(&mut self.observer).unwrap();
            std::mem::take(&mut self.observer.events)
        }

        fn session(&self) -> ExtImageCopyCaptureSessionV1 {
            self.session_with_options(Options::empty())
        }

        fn session_with_options(&self, options: Options) -> ExtImageCopyCaptureSessionV1 {
            let qh = self.queue.handle();
            let source = self.observer.sources.as_ref().unwrap().create_source(&self.client.data.outputs[1], &qh, ());
            let session = self.observer.images.as_ref().unwrap().create_session(&source, options, &qh, ());
            source.destroy();
            session
        }

        fn capture(&self, session: &ExtImageCopyCaptureSessionV1, buffer: &WlBuffer) -> ExtImageCopyCaptureFrameV1 {
            let frame = session.create_frame(&self.queue.handle(), ());
            frame.attach_buffer(buffer);
            frame.capture();
            frame
        }

        fn offer(&self) -> ZwlrScreencopyFrameV1 {
            self.observer.copies.as_ref().unwrap().capture_output(0, &self.client.data.outputs[1], &self.queue.handle(), ())
        }

        // Prime each protocol's damage history, then leave one real SHM request
        // waiting on each. No render loop runs in the socket-pair fixture.
        fn waiting(&mut self) -> (ExtImageCopyCaptureSessionV1, ExtImageCopyCaptureFrameV1) {
            let session = self.session();
            let copy = self.offer();
            assert_eq!(self.events(), [Size(320, 240), Done, CopyOffered]);
            let image_buffer = self.server.buffer(&self.client, 320, 240);
            let copy_buffer = self.server.buffer(&self.client, 320, 240);
            let first = self.capture(&session, &image_buffer);
            copy.copy_with_damage(&copy_buffer);
            assert_eq!(self.events(), [Ready, CopyReady]);
            first.destroy();
            copy.destroy();
            let next = self.offer();
            assert_eq!(self.events(), [CopyOffered]);
            let frame = self.capture(&session, &image_buffer);
            next.copy_with_damage(&copy_buffer);
            assert!(self.events().is_empty());
            (session, frame)
        }
    }

    #[test]
    fn waiting_sessions_refresh_once_per_cursor_mode_and_complete_independently() {
        let mut c = Captures::new();
        let sessions = [c.session(), c.session_with_options(Options::PaintCursors), c.session()];
        assert_eq!(c.events(), [Size(320, 240), Done, Size(320, 240), Done, Size(320, 240), Done]);
        let buffers = sessions.each_ref().map(|_| c.server.buffer(&c.client, 320, 240));
        for (session, buffer) in sessions.iter().zip(&buffers) {
            let first = c.capture(session, buffer);
            assert_eq!(c.events(), [Ready]);
            first.destroy();
        }
        let frames: Vec<_> = sessions.iter().zip(&buffers).map(|(s, b)| c.capture(s, b)).collect();
        assert!(c.events().is_empty());

        // No new pixels. Keep all requests pending without refreshing the same target twice.
        REFRESHES.set(0);
        super::service_waiting(&mut c.server.state, 1);
        assert!(c.events().is_empty());
        assert_eq!(REFRESHES.get(), 2);

        // A different scale invalidates both retained targets without changing the buffer size.
        c.server.state.extra_outputs[0].output.change_current_state(None, None, Some(smithay::output::Scale::Integer(2)), None);
        REFRESHES.set(0);
        super::service_waiting(&mut c.server.state, 1);
        assert_eq!(c.events(), [Ready, Ready, Ready]);
        assert_eq!(REFRESHES.get(), 2);
        for frame in frames {
            frame.destroy();
        }
        super::service_waiting(&mut c.server.state, 1);
        assert!(c.events().is_empty());
        assert_eq!(REFRESHES.get(), 2);
    }

    #[test]
    fn disabled_output_rejects_new_sessions_and_copies_even_with_a_live_wl_output() {
        let mut c = Captures::new();
        let output = c.server.state.extra_outputs[0].output.clone();
        c.server.state.take_output_out_of_layout(&output);
        let _session = c.session();
        let _copy = c.offer();
        assert_eq!(c.events(), [Stopped, CopyFailed]);
    }

    #[test]
    fn old_copy_offer_cannot_revive_after_a_disable_enable_cycle() {
        let mut c = Captures::new();
        let old = c.offer();
        let primary = c.observer.copies.as_ref().unwrap()
            .capture_output(0, &c.client.data.outputs[0], &c.queue.handle(), ());
        assert_eq!(c.events(), [CopyOffered, CopyOffered]);
        let output = c.server.state.extra_outputs[0].output.clone();
        c.server.state.take_output_out_of_layout(&output);
        c.server.state.return_output_to_layout(&output);
        c.server.state.output_layout_changed();
        old.copy(&c.server.buffer(&c.client, 320, 240));
        primary.copy(&c.server.buffer(&c.client, 800, 600));
        assert_eq!(c.events(), [CopyFailed, CopyReady]);
    }

    #[cfg(feature = "native-session")]
    #[test]
    fn disabled_output_ends_both_waits_once_and_relights_with_fresh_damage() {
        let mut c = Captures::new();
        let (_session, _frame) = c.waiting();
        let output = c.server.state.extra_outputs[0].output.clone();
        c.server.state.set_output_enabled(&output, false).unwrap();
        assert_eq!(c.events(), [Failed(FailureReason::Stopped), Stopped, CopyFailed]);
        c.server.state.set_output_enabled(&output, true).unwrap();
        let copy = c.offer();
        assert_eq!(c.events(), [CopyOffered]);
        copy.copy_with_damage(&c.server.buffer(&c.client, 320, 240));
        assert_eq!(c.events(), [CopyReady]);
    }

    #[test]
    fn removal_ends_both_waits_without_another_repaint() {
        let mut c = Captures::new();
        let (_session, _frame) = c.waiting();
        c.server.state.retire_extra_output(0);
        assert_eq!(c.events(), [Failed(FailureReason::Stopped), Stopped, CopyFailed]);
    }

    #[test]
    fn resize_renegotiates_and_rejects_stale_buffers_without_another_repaint() {
        let mut c = Captures::new();
        let (session, frame) = c.waiting();
        let mode = Mode { size: (400, 300).into(), refresh: 60_000 };
        c.server.state.extra_outputs[0].output.change_current_state(Some(mode), None, None, None);
        c.server.state.output_layout_changed();
        assert_eq!(c.events(), [Size(400, 300), Done, Failed(FailureReason::BufferConstraints), CopyFailed]);
        frame.destroy();
        c.server.state.output_layout_changed();
        let _fresh = c.capture(&session, &c.server.buffer(&c.client, 400, 300));
        assert_eq!(c.events(), [Ready]);
    }

    #[test]
    fn idle_session_receives_the_new_size_before_its_first_capture() {
        let mut c = Captures::new();
        let session = c.session();
        assert_eq!(c.events(), [Size(320, 240), Done]);
        let mode = Mode { size: (400, 300).into(), refresh: 60_000 };
        c.server.state.extra_outputs[0].output.change_current_state(Some(mode), None, None, None);
        c.server.state.output_layout_changed();
        assert_eq!(c.events(), [Size(400, 300), Done]);
        let _frame = c.capture(&session, &c.server.buffer(&c.client, 400, 300));
        assert_eq!(c.events(), [Ready]);
    }

    #[test]
    fn lock_retires_prelock_waits_but_a_new_image_frame_can_wait_for_unlock() {
        let mut c = Captures::new();
        let (session, frame) = c.waiting();
        let lock = c.client.data.lock_manager.as_ref().unwrap().lock(&c.client.queue.handle(), ());
        assert_eq!(c.events(), [Failed(FailureReason::Unknown), CopyFailed]);
        frame.destroy();
        c.server.state.render_frame();
        c.server.state.render_virtual(0);
        let _waiting = c.capture(&session, &c.server.buffer(&c.client, 320, 240));
        let _blocked = c.offer();
        assert_eq!(c.events(), [CopyFailed]);
        assert!(c.client.data.locked);
        lock.unlock_and_destroy();
        assert!(c.events().is_empty());
        c.server.state.render_virtual(0);
        assert_eq!(c.events(), [Ready]);
    }
}
