//! Asks the local server whether it answers. The answer comes from the unprivileged app:
//! it is bounded, compared and forgotten, never stored or acted upon otherwise.

use std::io::{ErrorKind, Read, Write};
use std::net::{Ipv4Addr, SocketAddr, TcpStream};
use std::time::{Duration, Instant};

const MAX_ANSWER: usize = 64 * 1024;
/// For the whole exchange, however slowly the other side sends.
const TIMEOUT: Duration = Duration::from_secs(5);

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Health {
    /// Only told while no account exists (`app/routers/health.py`).
    pub version: Option<String>,
}

/// `GET /api/health` on this computer, `None` unless it answers 200 with JSON.
pub fn ask(port: u16) -> Option<Health> {
    ask_within(port, TIMEOUT)
}

fn ask_within(port: u16, limit: Duration) -> Option<Health> {
    let deadline = Instant::now() + limit;
    // `None` once the time is up.
    let left = || {
        deadline
            .checked_duration_since(Instant::now())
            .filter(|left| !left.is_zero())
    };
    let address = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
    let mut stream = TcpStream::connect_timeout(&address, left()?).ok()?;
    stream.set_write_timeout(Some(left()?)).ok()?;
    let request = format!(
        "GET /api/health HTTP/1.1\r\nHost: localhost:{port}\r\nAccept: application/json\r\n\
         Connection: close\r\n\r\n"
    );
    stream.write_all(request.as_bytes()).ok()?;
    let mut answer = Vec::new();
    let mut piece = [0; 4096];
    while answer.len() < MAX_ANSWER {
        stream.set_read_timeout(Some(left()?)).ok()?;
        match stream.read(&mut piece) {
            Ok(0) => break,
            Ok(n) => answer.extend_from_slice(&piece[..n]),
            Err(e) if e.kind() == ErrorKind::Interrupted => {}
            // What came before the error may be whole; a half answer is not JSON.
            Err(_) => break,
        }
    }
    parse(&answer)
}

fn parse(answer: &[u8]) -> Option<Health> {
    let text = std::str::from_utf8(answer).ok()?;
    let (head, body) = text.split_once("\r\n\r\n")?;
    let mut status = head.lines().next()?.split(' ');
    if !status.next()?.starts_with("HTTP/1.") || status.next()? != "200" {
        return None;
    }
    let body: serde_json::Value = serde_json::from_str(body).ok()?;
    body.as_object()?;
    Some(Health {
        version: body["app_info"]["version"].as_str().map(str::to_owned),
    })
}

#[cfg(test)]
mod tests {
    use std::net::TcpListener;

    use super::*;

    #[test]
    fn reads_the_two_anonymous_answers() {
        let answer = |body: &str| {
            parse(format!("HTTP/1.1 200 OK\r\ncontent-type: x\r\n\r\n{body}").as_bytes())
        };
        assert_eq!(answer("{\"ok\":true}"), Some(Health { version: None }));
        assert_eq!(
            answer("{\"ok\":true,\"app_info\":{\"version\":\"5.2.0\"}}"),
            Some(Health {
                version: Some("5.2.0".into())
            })
        );
        assert_eq!(answer("hello"), None);
        assert_eq!(answer("[]"), None);
        assert_eq!(parse(b"HTTP/1.1 503 Busy\r\n\r\n{\"ok\":true}"), None);
        assert_eq!(parse(b""), None);
    }

    #[test]
    fn asks_a_live_server() {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut request = [0; 1024];
            let n = stream.read(&mut request).unwrap();
            stream
                .write_all(b"HTTP/1.1 200 OK\r\ncontent-length: 11\r\n\r\n{\"ok\":true}")
                .unwrap();
            String::from_utf8_lossy(&request[..n]).into_owned()
        });
        assert_eq!(ask(port), Some(Health { version: None }));
        let request = server.join().unwrap();
        assert!(request.starts_with("GET /api/health HTTP/1.1\r\n"));
        assert!(request.contains(&format!("Host: localhost:{port}\r\n")));
        assert_eq!(ask(port), None);
    }

    #[test]
    fn a_server_that_drips_its_answer_is_left_in_time() {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            // Each byte comes well within the limit. Ends when the other side leaves.
            for _ in 0..200 {
                if stream.write_all(b"H").is_err() {
                    break;
                }
                std::thread::sleep(Duration::from_millis(50));
            }
        });
        let start = Instant::now();
        assert_eq!(ask_within(port, Duration::from_millis(500)), None);
        assert!(start.elapsed() < Duration::from_secs(4));
        server.join().unwrap();
    }
}
