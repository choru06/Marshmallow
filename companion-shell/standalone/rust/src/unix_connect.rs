//! Fail fast when a compositor is not accepting new Unix-domain connections.
//! Read/write timeouts cannot protect a blocking connect before a stream exists.
use socket2::{Domain, SockAddr, Socket, Type};
use std::{io, os::unix::net::UnixStream, path::Path};

pub(crate) fn connect(path: impl AsRef<Path>) -> io::Result<UnixStream> {
    let addr = SockAddr::unix(path.as_ref())?;
    let socket = Socket::new(Domain::UNIX, Type::STREAM, None)?;
    socket.set_nonblocking(true)?;
    // On Linux a full AF_UNIX listen queue returns EAGAIN, not an
    // asynchronous connection in progress. Do not poll or replay requests.
    socket.connect(&addr)?;
    // Established request and event streams retain their blocking semantics.
    socket.set_nonblocking(false)?;
    Ok(socket.into())
}

#[cfg(all(test, target_os = "linux"))]
mod tests {
    use super::*;
    use std::{fs, io::{Read, Write}, path::PathBuf, sync::{atomic::{AtomicU64, Ordering}, mpsc}, thread, time::{Duration, Instant}};

    static NEXT: AtomicU64 = AtomicU64::new(0);
    struct TestDir(PathBuf);
    impl TestDir {
        fn new() -> Self {
            let dir = std::env::temp_dir().join(format!("mallow-connect-{}-{}", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed)));
            fs::create_dir(&dir).unwrap();
            Self(dir)
        }
        fn socket(&self) -> PathBuf { self.0.join("s") }
    }
    impl Drop for TestDir {
        fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
    }

    #[test]
    fn saturated_listener_returns_without_waiting_and_recovers() {
        let dir = TestDir::new();
        let path = dir.socket();
        let listener = Socket::new(Domain::UNIX, Type::STREAM, None).unwrap();
        listener.bind(&SockAddr::unix(&path).unwrap()).unwrap();
        listener.listen(0).unwrap();
        let first = connect(&path).unwrap();
        let (tx, rx) = mpsc::channel();
        let worker_path = path.clone();
        let worker = thread::spawn(move || {
            let _ = tx.send(connect(worker_path).map(|_| ()));
        });
        let result = rx.recv_timeout(Duration::from_secs(1));
        // Drain even if a regression caused connect to block, so the test
        // can join its worker and fail rather than hanging the entire suite.
        let (accepted, _) = listener.accept().unwrap();
        worker.join().unwrap();
        assert_eq!(result.expect("connect blocked on a full listen queue").unwrap_err().kind(), io::ErrorKind::WouldBlock);
        drop(accepted);
        drop(first);
        let _next = connect(&path).unwrap();
    }

    #[test]
    fn connected_stream_preserves_blocking_io_and_missing_socket_errors() {
        let dir = TestDir::new();
        let path = dir.socket();
        assert_eq!(connect(&path).unwrap_err().kind(), io::ErrorKind::NotFound);
        let listener = std::os::unix::net::UnixListener::bind(&path).unwrap();
        let mut client = connect(&path).unwrap();
        let (mut server, _) = listener.accept().unwrap();
        client.set_read_timeout(Some(Duration::from_millis(100))).unwrap();
        let mut bytes = [0u8; 2];
        let start = Instant::now();
        assert!(matches!(client.read(&mut bytes).unwrap_err().kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut));
        assert!(start.elapsed() >= Duration::from_millis(50), "stream unexpectedly remained nonblocking");
        server.write_all(b"ok").unwrap();
        client.read_exact(&mut bytes).unwrap();
        assert_eq!(&bytes, b"ok");
    }
}
