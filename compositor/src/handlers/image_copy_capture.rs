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
    utils::{Buffer, Rectangle, Transform},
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
            let output = state.space.outputs_for_element(&window).into_iter().next()
                .unwrap_or_else(|| state.output.clone());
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

enum Attempt {
    /// Sent `ready`; the session has now seen this generation.
    Done(Option<u64>),
    Wait,
    /// The buffer constraints changed; they are advertised again and the
    /// frame fails, so the client reallocates.
    Constraints(Constraints),
    Failed(FailureReason),
    /// The output went away; the session stops.
    Stop,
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
    let session = state.image_copy_capture.sessions.swap_remove(position);
    if let Some(waiting) = session.waiting {
        if waiting.frame.is_alive() {
            waiting.frame.failed(FailureReason::Stopped);
        }
    }
    if session.resource.is_alive() {
        session.resource.stopped();
    }
}

/// Try to complete the waiting frame of the session at `position`.
fn attempt(state: &mut State, position: usize) {
    let Some(session) = state.image_copy_capture.sessions.get_mut(position) else { return };
    let Some(waiting) = session.waiting.take() else { return };
    let (source, paint_cursors, seen, advertised) =
        (session.source.clone(), session.paint_cursors, session.seen, session.constraints.clone());
    let result = try_capture(state, &source, paint_cursors, seen, &advertised, &waiting);
    let Some(session) = state.image_copy_capture.sessions.get_mut(position) else { return };
    match result {
        Attempt::Done(generation) => {
            if generation.is_some() {
                session.seen = generation;
            }
        }
        Attempt::Wait => session.waiting = Some(waiting),
        Attempt::Constraints(current) => {
            send_constraints(&session.resource, &current);
            session.constraints = current;
            waiting.frame.failed(FailureReason::BufferConstraints);
        }
        Attempt::Failed(reason) => waiting.frame.failed(reason),
        Attempt::Stop => {
            session.waiting = Some(waiting);
            stop_session(state, position);
        }
    }
}

fn try_capture(
    state: &mut State,
    source: &CaptureSource,
    paint_cursors: bool,
    seen: Option<u64>,
    advertised: &Constraints,
    waiting: &Waiting,
) -> Attempt {
    if !waiting.frame.is_alive() {
        return Attempt::Done(None);
    }
    if state.lock.is_locked() {
        // Pre-lock targets are gone; the frame completes after unlock.
        return Attempt::Wait;
    }
    let Some(resolved) = resolve(state, source) else {
        return Attempt::Stop;
    };
    let Some(current) = constraints(state, &resolved) else {
        return Attempt::Stop;
    };
    if &current != advertised {
        return Attempt::Constraints(current);
    }
    let Some(region) = validate_region(current.size, (0, 0, current.size.0, current.size.1)) else {
        return Attempt::Stop;
    };
    let deliver = |state: &mut State, index: usize, capture: &mut ScreencopyCapture| {
        let Some(pixels) = capture.pixels() else {
            return Err("no screencopy target".to_string());
        };
        let size = pixels.size();
        if (size.w, size.h) != current.size {
            return Err("target size differs from the constraints".to_string());
        }
        let generation = pixels.generation();
        let damage = pixels.damage_since(seen);
        if seen.is_some() && damage.as_ref().is_some_and(|rects| rects.is_empty()) {
            return Ok(None);
        }
        screencopy::deliver_buffer(state, index, capture, &waiting.buffer, waiting.dmabuf.as_ref(), region, ShmStride::AtLeastRow)?;
        Ok::<_, String>(Some((generation, damage)))
    };
    let (delivered, transform) = match &resolved {
        Resolved::Output { output, .. } => (
            screencopy::with_refreshed_capture(state, output, paint_cursors, deliver),
            output.current_transform(),
        ),
        Resolved::Toplevel { id, window, index, scale } => (
            with_toplevel_capture(state, id, *index, window, *scale, deliver),
            Transform::Normal,
        ),
    };
    let (generation, damage) = match delivered {
        Ok(Ok(Some(result))) => result,
        Ok(Ok(None)) => return Attempt::Wait,
        Ok(Err(error)) | Err(error) => {
            tracing::debug!(%error, "image copy capture failed");
            return Attempt::Failed(FailureReason::Unknown);
        }
    };
    let frame = &waiting.frame;
    frame.transform(transform.into());
    match damage {
        Some(rects) => {
            for rect in rects {
                frame.damage(rect.loc.x, rect.loc.y, rect.size.w, rect.size.h);
            }
        }
        None => frame.damage(0, 0, current.size.0, current.size.1),
    }
    let (hi, lo, nsec) = split_timestamp(state.clock.now().into());
    frame.presentation_time(hi, lo, nsec);
    frame.ready();
    Attempt::Done(Some(generation))
}

type Delivered = Option<(u64, Option<Vec<Rectangle<i32, Buffer>>>)>;

/// Like [`screencopy::with_refreshed_capture`], for a window's own target.
/// A target drawn by another output's renderer is dropped, not reused.
fn with_toplevel_capture(
    state: &mut State,
    id: &str,
    index: usize,
    window: &Window,
    scale: f64,
    use_target: impl FnOnce(&mut State, usize, &mut ScreencopyCapture) -> Result<Delivered, String>,
) -> Result<Result<Delivered, String>, String> {
    let captures = &mut state.image_copy_capture.toplevel_captures;
    let mut capture = captures
        .iter()
        .position(|(entry, _, _)| entry == id)
        .map(|position| captures.swap_remove(position))
        .filter(|(_, drawn_by, _)| *drawn_by == index)
        .map(|(_, _, capture)| capture)
        .unwrap_or_default();
    state.refresh_toplevel_capture(index, window, scale, &mut capture)?;
    let result = use_target(state, index, &mut capture);
    state.image_copy_capture.toplevel_captures.push((id.to_owned(), index, capture));
    Ok(result)
}

/// Retry frames of sessions on the output at `index`, just before it is
/// repainted. Called from wlr-screencopy's hook of the same name.
pub fn service_waiting(state: &mut State, index: usize) {
    let mut position = state.image_copy_capture.sessions.len();
    while position > 0 {
        position -= 1;
        let Some(session) = state.image_copy_capture.sessions.get(position) else { continue };
        if session.waiting.is_none() {
            continue;
        }
        match resolve(state, &session.source).map(|resolved| resolved.index()) {
            Some(target) if target != index => {}
            Some(_) => attempt(state, position),
            None => stop_session(state, position),
        }
    }
}

/// Drop every retained window target, when the session starts locking.
pub fn invalidate(state: &mut State) {
    state.image_copy_capture.toplevel_captures.clear();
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

/// Stop sessions whose output was removed or whose window closed, and drop
/// window targets nobody captures any more.
pub fn prune_outputs(state: &mut State) {
    let mut position = state.image_copy_capture.sessions.len();
    while position > 0 {
        position -= 1;
        let gone = state.image_copy_capture.sessions.get(position)
            .is_some_and(|session| resolve(state, &session.source).is_none());
        if gone {
            stop_session(state, position);
        }
    }
    let ImageCopyCaptureState { sessions, toplevel_captures } = &mut state.image_copy_capture;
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
    attempt(state, position);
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
