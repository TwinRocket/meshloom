//! Asks the local server whether it answers. The answer comes from the unprivileged app:
//! it is bounded, compared and forgotten, never stored or acted upon otherwise.

use std::io::{Read, Write};
use std::net::{Ipv4Addr, SocketAddr, TcpStream};
use std::time::Duration;

const MAX_ANSWER: u64 = 64 * 1024;
const TIMEOUT: Duration = Duration::from_secs(5);

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Health {
    /// Only told while no account exists (`app/routers/health.py`).
    pub version: Option<String>,
}

/// `GET /api/health` on this computer, `None` unless it answers 200 with JSON.
pub fn ask(port: u16) -> Option<Health> {
    let address = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
    let mut stream = TcpStream::connect_timeout(&address, TIMEOUT).ok()?;
    stream.set_read_timeout(Some(TIMEOUT)).ok()?;
    stream.set_write_timeout(Some(TIMEOUT)).ok()?;
    let request = format!(
        "GET /api/health HTTP/1.1\r\nHost: localhost:{port}\r\nAccept: application/json\r\n\
         Connection: close\r\n\r\n"
    );
    stream.write_all(request.as_bytes()).ok()?;
    let mut answer = Vec::new();
    // `read_to_end` keeps what came before an error; a half answer is not JSON.
    let _ = stream.take(MAX_ANSWER).read_to_end(&mut answer);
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
}
