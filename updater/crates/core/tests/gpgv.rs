//! Compares the signature policy with `gpgv`, on throwaway keys made by `gpg`.
//!
//! Where `gpgv` refuses, the policy must refuse. Where the policy is stricter on purpose,
//! the test says so (`Stricter`). Needs `gpg` and `gpgv` in the path, as on any Linux
//! machine that builds Meshloom.
#![cfg(unix)]

use std::fs;
use std::path::PathBuf;
use std::process::{Command, Stdio};

use meshloom_update_core::openpgp::{Keyring, Refusal};
use meshloom_update_core::run::unix_now;
use meshloom_update_core::testing::TempDir;

const DATA: &[u8] = b"0000  install.sh\n";

/// A GnuPG home with one release key: a primary key that certifies, a subkey that signs.
struct Gpg {
    dir: TempDir,
    fingerprint: String,
}

impl Gpg {
    /// `at` is a `gpg --faked-system-time` value, `expire` the life of the subkey.
    fn new(at: &str, expire: &str) -> Self {
        Self::with("cert", "never", at, &[("sign", expire)])
    }

    fn with(primary: &str, primary_expire: &str, at: &str, subkeys: &[(&str, &str)]) -> Self {
        let mut gpg = Self {
            dir: TempDir::new(),
            fingerprint: String::new(),
        };
        Command::new("chmod")
            .arg("700")
            .arg(gpg.dir.path())
            .status()
            .unwrap();
        let uid = "Throwaway <throwaway@example.invalid>";
        gpg.at(
            at,
            &[
                "--quick-generate-key",
                uid,
                "rsa2048",
                primary,
                primary_expire,
            ],
        );
        let list = gpg.run(&["--list-keys", "--with-colons"], "");
        gpg.fingerprint = list
            .lines()
            .find_map(|l| l.strip_prefix("fpr:::::::::"))
            .unwrap()
            .trim_end_matches(':')
            .to_owned();
        for (usage, expire) in subkeys {
            gpg.add_subkey(at, usage, expire);
        }
        gpg
    }

    fn add_subkey(&self, at: &str, usage: &str, expire: &str) {
        self.at(
            at,
            &[
                "--quick-add-key",
                &self.fingerprint,
                "rsa2048",
                usage,
                expire,
            ],
        );
    }

    fn run(&self, args: &[&str], input: &str) -> String {
        let script = self.dir.path().join("input");
        fs::write(&script, input).unwrap();
        let out = Command::new("gpg")
            .arg("--homedir")
            .arg(self.dir.path())
            .args(["--batch", "--yes", "--quiet", "--no-tty"])
            .args(["--pinentry-mode", "loopback", "--passphrase", ""])
            .args(args)
            .stdin(Stdio::from(fs::File::open(&script).unwrap()))
            .output()
            .expect("gpg is needed for this test");
        let errors = String::from_utf8_lossy(&out.stderr);
        assert!(out.status.success(), "gpg {args:?}: {errors}");
        String::from_utf8_lossy(&out.stdout).into_owned()
    }

    fn at(&self, at: &str, args: &[&str]) -> String {
        let mut all = Vec::new();
        if !at.is_empty() {
            all.extend(["--faked-system-time", at]);
        }
        all.extend(args);
        self.run(&all, "")
    }

    /// Answers the questions of an interactive command.
    fn edit(&self, answers: &str) {
        let args = [
            "--no-batch",
            "--command-fd",
            "0",
            "--status-fd",
            "2",
            "--edit-key",
            &self.fingerprint,
        ];
        self.run(&args, answers);
    }

    fn keyring(&self) -> Vec<u8> {
        let path = self.dir.path().join("keyring.gpg");
        let file = path.to_str().unwrap();
        self.run(&["--output", file, "--export", &self.fingerprint], "");
        fs::read(path).unwrap()
    }

    /// Signs `data` with `options`, at the time `at`.
    fn sign(&self, at: &str, options: &[&str], data: &[u8]) -> Vec<u8> {
        let (from, to) = (self.dir.path().join("data"), self.dir.path().join("out"));
        fs::write(&from, data).unwrap();
        let mut args = vec!["--output", to.to_str().unwrap()];
        args.extend(options);
        args.push(from.to_str().unwrap());
        self.at(at, &args);
        fs::read(to).unwrap()
    }

    fn detach(&self, at: &str) -> Vec<u8> {
        self.sign(at, &["--armor", "--detach-sign"], DATA)
    }
}

impl Drop for Gpg {
    fn drop(&mut self) {
        let _ = Command::new("gpgconf")
            .arg("--homedir")
            .arg(self.dir.path())
            .args(["--kill", "all"])
            .status();
    }
}

/// What `gpgv` makes of a signature: accepted only with exactly one good signature by the
/// pinned key and no word about expiry or revocation, as the shell helpers require.
fn gpgv(keyring: &[u8], pinned: &str, signed: &[u8], data: Option<&[u8]>) -> Option<Vec<u8>> {
    let dir = TempDir::new();
    let put = |name: &str, content: &[u8]| -> PathBuf {
        let path = dir.path().join(name);
        fs::write(&path, content).unwrap();
        path
    };
    let text = dir.path().join("text");
    let mut command = Command::new("gpgv");
    command
        .args(["--status-fd", "1", "--keyring"])
        .arg(put("keyring.gpg", keyring));
    if data.is_none() {
        command.arg("--output").arg(&text);
    }
    command.arg(put("signed", signed));
    if let Some(data) = data {
        command.arg(put("data", data));
    }
    let out = command.output().expect("gpgv is needed for this test");
    let status = String::from_utf8_lossy(&out.stdout);
    let count = |word: &str| {
        status
            .lines()
            .filter(|l| l.split(' ').nth(1) == Some(word))
            .count()
    };
    let by_pinned = status
        .lines()
        .any(|l| l.contains(" VALIDSIG ") && l.ends_with(pinned));
    let accepted = out.status.success()
        && count("GOODSIG") == 1
        && count("VALIDSIG") == 1
        && count("EXPKEYSIG") + count("REVKEYSIG") + count("EXPSIG") == 0
        && by_pinned;
    accepted.then(|| fs::read(&text).unwrap_or_default())
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Expect {
    Accept,
    Refuse(Refusal),
    /// Refused here although `gpgv` accepts.
    Stricter(Refusal),
}
use Expect::{Accept, Refuse, Stricter};

fn detached(gpg: &Gpg, keyring: &[u8], signature: &[u8], data: &[u8], expect: Expect) {
    let now = unix_now();
    let ours = Keyring::load(&gpg.fingerprint, &[keyring], now)
        .unwrap()
        .verify_detached(data, signature, now);
    let theirs = gpgv(keyring, &gpg.fingerprint, signature, Some(data)).is_some();
    compare(ours, theirs, expect);
}

fn compare(ours: Result<(), Refusal>, theirs: bool, expect: Expect) {
    match expect {
        Accept => assert_eq!((ours, theirs), (Ok(()), true)),
        Refuse(why) => assert_eq!((ours, theirs), (Err(why), false)),
        Stricter(why) => assert_eq!((ours, theirs), (Err(why), true)),
    }
}

const PAST: &str = "20200101T000000!";

#[test]
fn good_signatures_in_every_form() {
    let gpg = Gpg::new("", "2y");
    let keyring = gpg.keyring();
    for options in [
        &["--armor", "--detach-sign"][..],
        &["--detach-sign"],
        &["--digest-algo", "SHA256", "--detach-sign"],
        &["--digest-algo", "SHA384", "--detach-sign"],
    ] {
        detached(&gpg, &keyring, &gpg.sign("", options, DATA), DATA, Accept);
    }
    let armored = gpg.run(&["--armor", "--export"], "");
    let now = unix_now();
    Keyring::load(&gpg.fingerprint, &[armored.as_bytes()], now)
        .unwrap()
        .verify_detached(DATA, &gpg.detach(""), now)
        .unwrap();
}

#[test]
fn tampered_data_or_signature() {
    let gpg = Gpg::new("", "2y");
    let keyring = gpg.keyring();
    let signature = gpg.sign("", &["--detach-sign"], DATA);
    detached(&gpg, &keyring, &signature, b"other", Refuse(Refusal::Bad));
    let mut broken = signature.clone();
    *broken.last_mut().unwrap() ^= 1;
    detached(&gpg, &keyring, &broken, DATA, Refuse(Refusal::Bad));
    detached(&gpg, &keyring, b"junk", DATA, Refuse(Refusal::Malformed));
    detached(&gpg, &keyring, b"", DATA, Refuse(Refusal::Malformed));
}

#[test]
fn expired_subkey_even_for_a_signature_made_in_time() {
    let gpg = Gpg::new(PAST, "1y");
    let signature = gpg.detach("20200601T000000!");
    let old = gpg.keyring();
    detached(&gpg, &old, &signature, DATA, Refuse(Refusal::KeyExpired));

    // Extended by the primary key: a newer copy of the certificate is enough.
    gpg.edit("key 1\nexpire\n0\ny\nsave\n");
    let new = gpg.keyring();
    detached(&gpg, &new, &signature, DATA, Accept);
    let now = unix_now();
    for order in [[&old[..], &new[..]], [&new, &old]] {
        Keyring::load(&gpg.fingerprint, &order, now)
            .unwrap()
            .verify_detached(DATA, &signature, now)
            .unwrap();
    }
}

#[test]
fn expired_primary_key() {
    let gpg = Gpg::with("cert", "1y", PAST, &[("sign", "never")]);
    let signature = gpg.detach("20200601T000000!");
    detached(
        &gpg,
        &gpg.keyring(),
        &signature,
        DATA,
        Refuse(Refusal::KeyExpired),
    );
}

#[test]
fn expired_signature() {
    let gpg = Gpg::new(PAST, "never");
    let options = ["--default-sig-expire", "1d", "--detach-sign"];
    let signature = gpg.sign("20200601T000000!", &options, DATA);
    let expect = Refuse(Refusal::SignatureExpired);
    detached(&gpg, &gpg.keyring(), &signature, DATA, expect);
}

#[test]
fn revoked_subkey() {
    let gpg = Gpg::new("", "2y");
    let signature = gpg.detach("");
    let old = gpg.keyring();
    gpg.edit("key 1\nrevkey\ny\n1\n\ny\nsave\n");
    let new = gpg.keyring();
    detached(&gpg, &old, &signature, DATA, Accept);
    detached(&gpg, &new, &signature, DATA, Refuse(Refusal::KeyRevoked));
    // A revocation wins whichever copy carries it.
    let now = unix_now();
    let merged = Keyring::load(&gpg.fingerprint, &[&new, &old], now).unwrap();
    let verdict = merged.verify_detached(DATA, &signature, now);
    assert_eq!(verdict, Err(Refusal::KeyRevoked));
}

#[test]
fn revoked_primary_key() {
    let gpg = Gpg::new("", "2y");
    let signature = gpg.detach("");
    let name = format!("openpgp-revocs.d/{}.rev", gpg.fingerprint);
    // gpg puts a colon before the armor so that nobody imports it by accident.
    let certificate = fs::read_to_string(gpg.dir.path().join(name))
        .unwrap()
        .replace(":-----BEGIN", "-----BEGIN");
    gpg.run(&["--import"], &certificate);
    let keyring = gpg.keyring();
    let now = unix_now();
    assert!(Keyring::load(&gpg.fingerprint, &[&keyring], now).is_err());
    assert!(gpgv(&keyring, &gpg.fingerprint, &signature, Some(DATA)).is_none());
}

#[test]
fn renewed_subkey_is_accepted_once_its_certificate_is_known() {
    let gpg = Gpg::new(PAST, "1y");
    let old = gpg.keyring();
    gpg.add_subkey("", "sign", "2y");
    let signature = gpg.detach("");
    let new = gpg.keyring();
    detached(&gpg, &old, &signature, DATA, Refuse(Refusal::UnknownKey));
    detached(&gpg, &new, &signature, DATA, Accept);
    let now = unix_now();
    Keyring::load(&gpg.fingerprint, &[&old, &new], now)
        .unwrap()
        .verify_detached(DATA, &signature, now)
        .unwrap();
}

#[test]
fn subkey_that_may_not_sign() {
    let gpg = Gpg::new("", "2y");
    let signature = gpg.detach("");
    // The same key, rebound for authentication only.
    std::thread::sleep(std::time::Duration::from_millis(1100));
    gpg.edit("key 1\nchange-usage\nS\nA\nQ\nsave\n");
    let keyring = gpg.keyring();
    let now = unix_now();
    let ours = Keyring::load(&gpg.fingerprint, &[&keyring], now)
        .unwrap()
        .verify_detached(DATA, &signature, now);
    assert_eq!(ours, Err(Refusal::NotASigningKey));
}

#[test]
fn foreign_key() {
    let (ours, foreign) = (Gpg::new("", "2y"), Gpg::new("", "2y"));
    let signature = foreign.detach("");
    let unknown = Refuse(Refusal::UnknownKey);
    detached(&ours, &ours.keyring(), &signature, DATA, unknown);
    // A keyring that also holds a foreign certificate does not make it trusted.
    let mut both = ours.keyring();
    both.extend(foreign.keyring());
    detached(&ours, &both, &signature, DATA, unknown);
    detached(&ours, &both, &ours.detach(""), DATA, Accept);
    let now = unix_now();
    assert!(Keyring::load(&ours.fingerprint, &[&foreign.keyring()], now).is_err());
}

#[test]
fn stricter_than_gpgv_on_purpose() {
    let gpg = Gpg::new("", "2y");
    let keyring = gpg.keyring();
    let sha1 = gpg.sign(
        "",
        &[
            "--digest-algo",
            "SHA1",
            "--allow-weak-digest-algos",
            "--detach-sign",
        ],
        DATA,
    );
    detached(&gpg, &keyring, &sha1, DATA, Stricter(Refusal::WeakHash));

    let text = gpg.sign("", &["--textmode", "--detach-sign"], DATA);
    detached(&gpg, &keyring, &text, DATA, Stricter(Refusal::Malformed));

    let one = gpg.sign("", &["--detach-sign"], DATA);
    let twice = [one.clone(), one].concat();
    // The shell helpers count the valid signatures, so this is their answer too.
    detached(
        &gpg,
        &keyring,
        &twice,
        DATA,
        Refuse(Refusal::NotOneSignature),
    );

    let primary = Gpg::with("cert,sign", "never", "", &[]);
    let signature = primary.detach("");
    detached(
        &primary,
        &primary.keyring(),
        &signature,
        DATA,
        Stricter(Refusal::UnknownKey),
    );
}

#[test]
fn cleartext_messages() {
    let gpg = Gpg::new("", "2y");
    let keyring = gpg.keyring();
    let now = unix_now();
    let ours = Keyring::load(&gpg.fingerprint, &[&keyring], now).unwrap();
    let read = |message: &[u8]| ours.verify_cleartext(message, now);
    let theirs = |message: &[u8]| gpgv(&keyring, &gpg.fingerprint, message, None);
    for text in [
        "Suite: testing\nSHA256:\n aa 1 x\n",
        "- dashes\n-----BEGIN PGP SIGNATURE-----\nFrom here\n",
        "\n\nblank lines around\n\n",
        "accents \u{e9}\n",
    ] {
        let message = gpg.sign("", &["--clear-sign"], text.as_bytes());
        let (a, b) = (read(&message).unwrap(), theirs(&message).unwrap());
        let b = String::from_utf8(b).unwrap().replace("\r\n", "\n");
        // Whether the last line end counts is not signed (RFC 9580, 7.1).
        assert_eq!(a.trim_end_matches('\n'), b.trim_end_matches('\n'));
        assert_eq!(a.trim_end_matches('\n'), text.trim_end_matches('\n'));
    }

    let message = gpg.sign("", &["--clear-sign"], b"Suite: testing\n");
    let message = String::from_utf8(message).unwrap();
    let changed = message.replace("testing", "stable!");
    assert_eq!(read(changed.as_bytes()), Err(Refusal::Bad));
    assert!(theirs(changed.as_bytes()).is_none());

    // gpgv ignores what surrounds the signed part; here the whole file must be the message.
    for wrapped in [format!("Evil: 1\n{message}"), format!("{message}Evil: 1\n")] {
        assert_eq!(read(wrapped.as_bytes()), Err(Refusal::Malformed));
    }
}
