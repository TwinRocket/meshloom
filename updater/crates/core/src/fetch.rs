//! Downloads: HTTPS, a fixed list of hosts, every redirect checked, every size bounded.
//!
//! TLS protects the download, not the content: nothing fetched is used before its
//! signature, or a hash from a signed file, has been checked. That is why the system's own
//! certificate store decides (some antivirus programs and companies intercept TLS).

use std::io::{self, Read, Write};
use std::sync::Arc;
use std::time::{Duration, Instant};

use sha2::{Digest, Sha256};

use crate::error::{Context, Error, Kind, Result};
use crate::trust::Origins;

/// Hosts GitHub sends a release asset to.
const ASSET_HOSTS: [&str; 2] = [
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
];
const MAX_REDIRECTS: usize = 5;
const MAX_URL: usize = 8 * 1024;

/// One response, before any redirect is followed.
pub struct Reply {
    pub status: u16,
    pub location: Option<String>,
    pub length: Option<u64>,
    pub body: Box<dyn Read>,
}

/// One HTTP GET. `Fetcher` holds the rules, so tests replace only this.
pub trait Transport {
    fn get(&self, url: &str, limit: Duration) -> Result<Reply>;
}

pub struct Fetcher {
    transport: Box<dyn Transport>,
    origins: Origins,
}

impl Fetcher {
    pub fn new(origins: Origins) -> Self {
        Self::with_transport(origins, Box::new(Https::new()))
    }

    pub fn with_transport(origins: Origins, transport: Box<dyn Transport>) -> Self {
        Self { transport, origins }
    }

    pub fn origins(&self) -> &Origins {
        &self.origins
    }

    /// Where `url` redirects to, without going there.
    pub fn redirect_of(&self, url: &str) -> Result<String> {
        self.allow(url)?;
        let reply = self.transport.get(url, Duration::from_secs(30))?;
        match (reply.status, reply.location) {
            (301 | 302 | 303 | 307 | 308, Some(location)) => Ok(location),
            (status, _) => Err(Error::network(format!(
                "{url} answered {status} instead of a redirect"
            ))),
        }
    }

    /// A small file, whole.
    pub fn small(&self, url: &str, max: u64) -> Result<Vec<u8>> {
        let mut out = Vec::new();
        self.copy(url, max, Duration::from_secs(60), &mut out, &mut |_, _| {})?;
        Ok(out)
    }

    /// Copies `url` to `out`, at most `max` bytes in `limit`, and returns the SHA-256 of
    /// what was read. `on_progress` gets the bytes received and the announced total.
    pub fn copy(
        &self,
        url: &str,
        max: u64,
        limit: Duration,
        out: &mut dyn Write,
        on_progress: &mut dyn FnMut(u64, Option<u64>),
    ) -> Result<[u8; 32]> {
        let start = Instant::now();
        let mut reply = self.open(url, limit)?;
        let too_big = || Error::network(format!("{url} is larger than expected"));
        if reply.length.is_some_and(|n| n > max) {
            return Err(too_big());
        }
        let mut hasher = Sha256::new();
        let mut buffer = vec![0; 64 * 1024];
        let mut received = 0_u64;
        loop {
            let n = match reply.body.read(&mut buffer) {
                Ok(0) => break,
                Ok(n) => n,
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                Err(e) => return Err(Error::network(format!("download of {url} failed: {e}"))),
            };
            received += n as u64;
            if received > max {
                return Err(too_big());
            }
            if start.elapsed() > limit {
                return Err(Error::network(format!("download of {url} took too long")));
            }
            hasher.update(&buffer[..n]);
            out.write_all(&buffer[..n])
                .context("could not write the download")?;
            on_progress(received, reply.length);
        }
        if reply.length.is_some_and(|n| n != received) {
            return Err(Error::network(format!("download of {url} was cut short")));
        }
        Ok(hasher.finalize().into())
    }

    fn open(&self, url: &str, limit: Duration) -> Result<Reply> {
        let mut url = url.to_owned();
        for _ in 0..=MAX_REDIRECTS {
            self.allow(&url)?;
            let reply = self.transport.get(&url, limit)?;
            match (reply.status, &reply.location) {
                (200, _) => return Ok(reply),
                (301 | 302 | 303 | 307 | 308, Some(next)) => url = next.clone(),
                (status, _) => {
                    let kind = if status == 404 {
                        Kind::Unavailable
                    } else {
                        Kind::Network
                    };
                    return Err(Error::new(kind, format!("{url} answered {status}")));
                }
            }
        }
        Err(Error::network("too many redirects"))
    }

    /// The whole egress rule: an address under one of the two origins, or HTTPS to a host
    /// of release assets. Nothing is resolved relative to anything.
    fn allow(&self, url: &str) -> Result<()> {
        let refuse = || {
            let shown: String = url.chars().take(120).collect();
            Error::network(format!("refused address {shown:?}"))
        };
        let plain = url.len() <= MAX_URL
            && url
                .bytes()
                .all(|b| b.is_ascii_graphic() && b != b'\\' && b != b'#');
        let path = url.split('?').next().unwrap_or(url);
        if !plain || path.split('/').any(|part| part == "." || part == "..") {
            return Err(refuse());
        }
        let under = |base: &str| {
            url.strip_prefix(base)
                .is_some_and(|rest| rest.starts_with('/'))
        };
        if under(&self.origins.repo) || under(&self.origins.packages) {
            return Ok(());
        }
        // An exact match: no port, no user, no subdomain.
        let host = url
            .strip_prefix("https://")
            .and_then(|rest| rest.split_once('/'))
            .map(|(host, _)| host);
        match host {
            Some(host) if ASSET_HOSTS.contains(&host) => Ok(()),
            _ => Err(refuse()),
        }
    }
}

struct Https(ureq::Agent);

impl Https {
    fn new() -> Self {
        // Deprecated for want of post-quantum key exchange. That protects secrets, and
        // there are none here: everything fetched is public. The alternative needs a C
        // toolchain with CMake and NASM to build.
        #[allow(deprecated)]
        let crypto = rustls::crypto::ring::default_provider();
        let tls = ureq::tls::TlsConfig::builder()
            .root_certs(ureq::tls::RootCerts::PlatformVerifier)
            .unversioned_rustls_crypto_provider(Arc::new(crypto))
            .build();
        let config = ureq::Agent::config_builder()
            .tls_config(tls)
            .https_only(!crate::trust::IS_TEST_BUILD)
            // `Fetcher` follows redirects itself, to check each one.
            .max_redirects(0)
            .max_redirects_will_error(false)
            .http_status_as_error(false)
            .timeout_connect(Some(Duration::from_secs(20)))
            .timeout_recv_response(Some(Duration::from_secs(60)))
            .user_agent("meshloom-updater")
            .build();
        Self(config.new_agent())
    }
}

impl Transport for Https {
    fn get(&self, url: &str, limit: Duration) -> Result<Reply> {
        let host = url.split('/').nth(2).unwrap_or(url);
        let reply = self
            .0
            .get(url)
            .config()
            .timeout_global(Some(limit))
            .build()
            .call()
            .map_err(|e| Error::network(format!("could not reach {host}: {e}")))?;
        Ok(Reply {
            status: reply.status().as_u16(),
            location: reply
                .headers()
                .get("location")
                .and_then(|v| v.to_str().ok())
                .map(str::to_owned),
            length: reply.body().content_length(),
            body: Box::new(reply.into_body().into_reader()),
        })
    }
}

#[cfg(test)]
pub(crate) mod tests {
    use std::cell::RefCell;
    use std::collections::HashMap;
    use std::rc::Rc;

    use super::*;

    #[derive(Clone)]
    pub enum Page {
        Body(Vec<u8>),
        Redirect(String),
        /// A body with another announced length.
        Lying(Vec<u8>, u64),
    }

    /// Serves fixed pages and remembers what was asked.
    #[derive(Clone, Default)]
    pub struct FakeWeb {
        pages: Rc<RefCell<HashMap<String, Page>>>,
        asked: Rc<RefCell<Vec<String>>>,
    }

    impl FakeWeb {
        pub fn put(&self, url: &str, page: Page) {
            self.pages.borrow_mut().insert(url.to_owned(), page);
        }

        pub fn fetcher(&self) -> Fetcher {
            let origins = Origins {
                repo: "https://github.com/TwinRocket/meshloom".into(),
                packages: "https://twinrocket.github.io/meshloom".into(),
            };
            Fetcher::with_transport(origins, Box::new(self.clone()))
        }
    }

    impl Transport for FakeWeb {
        fn get(&self, url: &str, _limit: Duration) -> Result<Reply> {
            self.asked.borrow_mut().push(url.to_owned());
            let reply = |status, location, length, body: Vec<u8>| Reply {
                status,
                location,
                length,
                body: Box::new(io::Cursor::new(body)),
            };
            Ok(match self.pages.borrow().get(url).cloned() {
                Some(Page::Body(body)) => reply(200, None, Some(body.len() as u64), body),
                Some(Page::Lying(body, length)) => reply(200, None, Some(length), body),
                Some(Page::Redirect(to)) => reply(302, Some(to), None, Vec::new()),
                None => reply(404, None, None, Vec::new()),
            })
        }
    }

    const FILE: &str = "https://github.com/TwinRocket/meshloom/releases/download/5.1.0/f";
    const ASSET: &str = "https://release-assets.githubusercontent.com/x?sig=1";

    #[test]
    fn follows_an_asset_redirect_and_hashes_the_body() {
        let web = FakeWeb::default();
        web.put(FILE, Page::Redirect(ASSET.into()));
        web.put(ASSET, Page::Body(b"abc".to_vec()));
        let mut out = Vec::new();
        let mut seen = Vec::new();
        let hash = web
            .fetcher()
            .copy(FILE, 3, Duration::from_secs(9), &mut out, &mut |n, t| {
                seen.push((n, t));
            })
            .unwrap();
        assert_eq!(out, b"abc");
        assert_eq!(hash, <[u8; 32]>::from(Sha256::digest(b"abc")));
        assert_eq!(seen, [(3, Some(3))]);
    }

    #[test]
    fn refuses_any_other_place_before_asking_it() {
        for bad in [
            "http://github.com/TwinRocket/meshloom/x",
            "https://github.com/TwinRocket/other/x",
            "https://github.com/TwinRocket/meshloom-evil/x",
            "https://github.com/TwinRocket/meshloom/../evil/x",
            "https://github.com.evil.example/TwinRocket/meshloom/x",
            "https://github.com@evil.example/x",
            "https://objects.githubusercontent.com.evil.example/x",
            "https://objects.githubusercontent.com:8443/x",
            "https://user@objects.githubusercontent.com/x",
            "https://raw.githubusercontent.com/x",
            "https://objects.githubusercontent.com\\@evil.example/x",
            "https://objects.githubusercontent.com",
            "//objects.githubusercontent.com/x",
            "/TwinRocket/meshloom/x",
            "https://127.0.0.1/x",
            "file:///etc/passwd",
            "",
        ] {
            let web = FakeWeb::default();
            web.put(FILE, Page::Redirect(bad.into()));
            assert!(web.fetcher().small(FILE, 10).is_err(), "{bad}");
            assert_eq!(web.asked.borrow().as_slice(), [FILE], "{bad}");
            assert!(web.fetcher().redirect_of(bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn a_file_that_is_not_there_is_no_network_failure() {
        let missing = FakeWeb::default().fetcher().small(FILE, 10).unwrap_err();
        assert_eq!(missing.kind, Kind::Unavailable);
    }

    #[test]
    fn refuses_a_redirect_loop() {
        let web = FakeWeb::default();
        web.put(FILE, Page::Redirect(FILE.into()));
        assert!(web.fetcher().small(FILE, 10).is_err());
        assert_eq!(web.asked.borrow().len(), MAX_REDIRECTS + 1);
    }

    #[test]
    fn bounds_the_size_announced_or_not() {
        let web = FakeWeb::default();
        for (page, good) in [
            (Page::Body(vec![0; 11]), false),
            (Page::Lying(vec![0; 11], 5), false),
            (Page::Lying(vec![0; 5], 10), false),
            (Page::Body(vec![0; 10]), true),
        ] {
            web.put(FILE, page);
            assert_eq!(web.fetcher().small(FILE, 10).is_ok(), good);
        }
    }
}
