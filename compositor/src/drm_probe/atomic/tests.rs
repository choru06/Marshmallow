// SPDX-License-Identifier: GPL-3.0-or-later
use super::*;
use smithay::reexports::drm::control::from_u32;
use std::cell::RefCell;

fn raw(id: u32) -> RawResourceHandle {
    RawResourceHandle::new(id).unwrap()
}

fn target() -> Target {
    Target {
        connector: raw(11),
        crtc: raw(22),
        plane: raw(33),
    }
}

#[test]
fn occupied_objects_refuse_the_card_even_when_other_routes_are_idle() {
    assert!(require_idle([0, 0]).is_ok());
    let error = require_idle([0, 29, 0]).unwrap_err();
    assert_eq!(error.kind(), io::ErrorKind::WouldBlock);
}

#[test]
fn route_skips_a_crtc_without_an_eligible_primary_plane() {
    let first = from_u32(10).unwrap();
    let next = from_u32(20).unwrap();
    let plane = from_u32(30).unwrap();
    let planes = [PlaneCandidate {
        handle: plane,
        possible_crtcs: vec![next],
        properties: Properties(Vec::new()),
    }];
    let (chosen, primary) = choose_route(&[first, next], &planes).unwrap();
    assert_eq!((chosen, primary.handle), (next, plane));
    assert!(choose_route(&[first], &planes).is_none());
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Step {
    Buffer,
    Framebuffer,
    Blob,
    Submit,
    DestroyBlob,
    DestroyFramebuffer,
    DestroyBuffer,
}

#[derive(Default)]
struct Fixture {
    steps: RefCell<Vec<Step>>,
    failures: Vec<Step>,
    request: RefCell<Option<(AtomicCommitFlags, Vec<PropertyWrite>)>>,
}

impl Fixture {
    fn step(&self, step: Step) -> io::Result<()> {
        self.steps.borrow_mut().push(step);
        if self.failures.contains(&step) {
            Err(io::Error::other(format!("{step:?}")))
        } else {
            Ok(())
        }
    }
}

impl TestIo for Fixture {
    type Buffer = ();

    fn create_buffer(&self, _: (u32, u32)) -> io::Result<()> {
        self.step(Step::Buffer)
    }

    fn add_framebuffer(&self, _: &()) -> io::Result<framebuffer::Handle> {
        self.step(Step::Framebuffer)?;
        Ok(from_u32(44).unwrap())
    }

    fn create_blob(&self) -> io::Result<u64> {
        self.step(Step::Blob)?;
        Ok(55)
    }

    fn submit(&self, flags: AtomicCommitFlags, writes: &[PropertyWrite]) -> io::Result<()> {
        self.request.replace(Some((flags, writes.to_vec())));
        self.step(Step::Submit)
    }

    fn destroy_blob(&self, _: u64) -> io::Result<()> {
        self.step(Step::DestroyBlob)
    }

    fn destroy_framebuffer(&self, _: framebuffer::Handle) -> io::Result<()> {
        self.step(Step::DestroyFramebuffer)
    }

    fn destroy_buffer(&self, _: ()) -> io::Result<()> {
        self.step(Step::DestroyBuffer)
    }
}

#[test]
fn sends_one_test_only_request_for_one_connector_crtc_and_plane() {
    let fixture = Fixture::default();
    run_test(&fixture, target(), (1920, 1080)).unwrap();
    let (flags, writes) = fixture.request.into_inner().unwrap();
    assert_eq!(
        flags,
        AtomicCommitFlags::TEST_ONLY | AtomicCommitFlags::ALLOW_MODESET
    );
    assert_eq!(
        writes,
        [
            (raw(11), "CRTC_ID", 22),
            (raw(22), "MODE_ID", 55),
            (raw(22), "ACTIVE", 1),
            (raw(33), "FB_ID", 44),
            (raw(33), "CRTC_ID", 22),
            (raw(33), "SRC_X", 0),
            (raw(33), "SRC_Y", 0),
            (raw(33), "SRC_W", 125_829_120),
            (raw(33), "SRC_H", 70_778_880),
            (raw(33), "CRTC_X", 0),
            (raw(33), "CRTC_Y", 0),
            (raw(33), "CRTC_W", 1920),
            (raw(33), "CRTC_H", 1080),
        ]
    );
    assert_eq!(
        fixture.steps.into_inner(),
        [
            Step::Buffer,
            Step::Framebuffer,
            Step::Blob,
            Step::Submit,
            Step::DestroyBlob,
            Step::DestroyFramebuffer,
            Step::DestroyBuffer
        ]
    );
}

#[test]
fn invalid_dimensions_allocate_nothing() {
    for size in [(0, 1080), (8193, 8192)] {
        let fixture = Fixture::default();
        assert_eq!(
            run_test(&fixture, target(), size).unwrap_err().kind(),
            io::ErrorKind::InvalidInput
        );
        assert!(fixture.steps.into_inner().is_empty());
    }
}

#[test]
fn failure_cleans_up_every_acquired_object_in_reverse_order() {
    use Step::*;
    for (failure, expected) in [
        (Buffer, &[Buffer][..]),
        (Framebuffer, &[Buffer, Framebuffer, DestroyBuffer]),
        (
            Blob,
            &[Buffer, Framebuffer, Blob, DestroyFramebuffer, DestroyBuffer],
        ),
        (
            Submit,
            &[
                Buffer,
                Framebuffer,
                Blob,
                Submit,
                DestroyBlob,
                DestroyFramebuffer,
                DestroyBuffer,
            ],
        ),
        (
            DestroyBlob,
            &[
                Buffer,
                Framebuffer,
                Blob,
                Submit,
                DestroyBlob,
                DestroyFramebuffer,
                DestroyBuffer,
            ],
        ),
    ] {
        let fixture = Fixture {
            failures: vec![failure],
            ..Fixture::default()
        };
        let err = run_test(&fixture, target(), (64, 64)).unwrap_err();
        assert_eq!(err.to_string(), format!("{failure:?}"));
        assert_eq!(fixture.steps.into_inner(), expected);
    }
}

#[test]
fn failed_cleanup_does_not_hide_the_kernel_rejection() {
    let fixture = Fixture {
        failures: vec![Step::Submit, Step::DestroyBlob, Step::DestroyFramebuffer],
        ..Fixture::default()
    };
    assert_eq!(
        run_test(&fixture, target(), (64, 64))
            .unwrap_err()
            .to_string(),
        "Submit"
    );
    assert_eq!(
        fixture.steps.into_inner().last(),
        Some(&Step::DestroyBuffer)
    );
}
