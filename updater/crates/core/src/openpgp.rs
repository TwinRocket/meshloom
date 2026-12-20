//! Which OpenPGP signatures count, on top of the `pgp` crate's cryptography.
//!
//! The crate checks the mathematics and says nothing about expiry, revocation or the
//! purpose of a key. The policy is here, and every rule must hold:
//!
//! 1. Trust starts from one *pinned primary fingerprint*. A certificate with another
//!    primary key is ignored, wherever it comes from.
//! 2. The primary key has a valid self-signature, is not revoked and not expired now.
//! 3. Only a *subkey* signs. Its newest valid binding signature by the primary key says
//!    that it may sign data, and carries the back signature of the subkey.
//! 4. The subkey is neither revoked (at any date) nor expired, both when the signature was
//!    made and now.
//! 5. Signatures of data, bindings and self-signatures use SHA-256, SHA-384 or SHA-512.
//!    A revocation counts whatever its hash: that errs on the side of refusing.
//! 6. Exactly one signature, version 4: binary for a detached one, text for a cleartext one.
//!    It is not expired, not from the future (one day of clock error is allowed), and
//!    has no critical part this code does not know.
//!
//! **Renewing the subkey.** A keyring is a list of certificate copies. Copies of the pinned
//! primary key are merged and each signature in them is checked, so a newer copy can add
//! a subkey, extend one or revoke one, and an older or foreign copy can do no harm. Each
//! Meshloom version ships the keyring of its time, in its updater and beside it
//! (`trust.rs`): a renewed subkey must ship in one release before it signs another.
//!
//! `tests/gpgv.rs` compares these answers with those of `gpgv`.

use std::fmt;

use pgp::composed::{CleartextSignedMessage, Deserializable, DetachedSignature, SignedPublicKey};
use pgp::crypto::hash::HashAlgorithm;
use pgp::packet::{
    PublicKey, PublicSubkey, Signature, SignatureType, SignatureVersion, SubpacketData,
};
use pgp::types::{KeyDetails, Tag};

use crate::error::{Error, Result};

/// How far ahead of this computer's clock a signature may be.
const CLOCK_SKEW: u64 = 24 * 3600;
/// A keyring or a signed file is a few kilobytes.
const MAX_INPUT: usize = 1024 * 1024;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Refusal {
    /// Not an OpenPGP signature, or not in the form this project uses.
    Malformed,
    /// None, or more than one.
    NotOneSignature,
    /// No pinned certificate has the key that signed.
    UnknownKey,
    KeyExpired,
    KeyRevoked,
    /// The key may not sign data, or did not agree to be bound.
    NotASigningKey,
    /// SHA-1, MD5 or another hash below the policy.
    WeakHash,
    SignatureExpired,
    /// Made after "now": the clock of this computer is probably wrong.
    FromTheFuture,
    /// The signature does not match the data.
    Bad,
}

impl fmt::Display for Refusal {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            Self::Malformed => "not a valid signature file",
            Self::NotOneSignature => "expected exactly one signature",
            Self::UnknownKey => "signed by an unknown key",
            Self::KeyExpired => {
                "the release key known here has expired; run the latest installer again"
            }
            Self::KeyRevoked => "the release key was revoked; run the latest installer again",
            Self::NotASigningKey => "this key may not sign releases",
            Self::WeakHash => "the signature uses a hash that is too weak",
            Self::SignatureExpired => "the signature has expired",
            Self::FromTheFuture => {
                "the signature is dated in the future; check the date and time of this computer"
            }
            Self::Bad => "the signature does not match",
        })
    }
}

impl From<Refusal> for Error {
    fn from(refusal: Refusal) -> Self {
        Error::signature(refusal.to_string())
    }
}

type Verdict<T> = std::result::Result<T, Refusal>;

#[derive(Debug)]
struct Subkey {
    key: PublicSubkey,
    created: u64,
    /// When it expires (`None` for never), or why it may not sign.
    expires: Verdict<Option<u64>>,
}

/// The signing subkeys of the pinned certificate.
#[derive(Debug)]
pub struct Keyring {
    /// When the primary key expires, `None` for never.
    primary_expires: Option<u64>,
    subkeys: Vec<Subkey>,
}

impl Keyring {
    /// Merges every copy of the certificate `pinned` (40 hexadecimal digits) found in
    /// `files`, each a binary or armored keyring.
    pub fn load(pinned: &str, files: &[&[u8]], now: u64) -> Result<Self> {
        let mut primary: Option<PublicKey> = None;
        // The newest self-signature decides when the primary key expires.
        let mut newest: Option<(u64, Option<u64>)> = None;
        let mut subkeys: Vec<(PublicSubkey, Vec<Signature>)> = Vec::new();
        for file in files {
            for cert in certificates(file)? {
                let fingerprint = cert.primary_key.fingerprint();
                if !crate::sources::hex(fingerprint.as_bytes()).eq_ignore_ascii_case(pinned) {
                    continue;
                }
                if cert
                    .details
                    .revocation_signatures
                    .iter()
                    .any(|s| s.verify_key(&cert.primary_key).is_ok())
                {
                    return Err(Error::signature("the release key was revoked"));
                }
                for signature in self_signatures(&cert) {
                    if let Some(made) = created(signature)
                        && made <= now + CLOCK_SKEW
                        && newest.is_none_or(|(t, _)| made >= t)
                    {
                        // Past the life of the signature, nothing vouches for the key.
                        let ends = [key_expiry(signature, &cert.primary_key), end_of(signature)];
                        newest = Some((made, ends.into_iter().flatten().min()));
                    }
                }
                for subkey in cert.public_subkeys {
                    match subkeys
                        .iter_mut()
                        .find(|(key, _)| key.fingerprint() == subkey.key.fingerprint())
                    {
                        Some((_, signatures)) => signatures.extend(subkey.signatures),
                        None => subkeys.push((subkey.key, subkey.signatures)),
                    }
                }
                primary.get_or_insert(cert.primary_key);
            }
        }
        let primary = primary.ok_or_else(|| Error::signature("the release key is missing"))?;
        let (_, primary_expires) = newest
            .ok_or_else(|| Error::signature("the release key has no valid self-signature"))?;
        let subkeys = subkeys
            .into_iter()
            .map(|(key, signatures)| Subkey {
                created: u64::from(key.created_at().as_secs()),
                expires: binding(&primary, &key, &signatures, now),
                key,
            })
            .collect();
        Ok(Self {
            primary_expires,
            subkeys,
        })
    }

    /// Checks a detached signature (armored or binary) of `data`.
    pub fn verify_detached(&self, data: &[u8], signature: &[u8], now: u64) -> Verdict<()> {
        if signature.len() > MAX_INPUT {
            return Err(Refusal::Malformed);
        }
        let (found, _) =
            DetachedSignature::from_reader_many(signature).map_err(|_| Refusal::Malformed)?;
        let found = found
            .collect::<std::result::Result<Vec<_>, _>>()
            .map_err(|_| Refusal::Malformed)?;
        let [one] = found.as_slice() else {
            return Err(Refusal::NotOneSignature);
        };
        self.check(&one.signature, SignatureType::Binary, data, now)
    }

    /// Checks a cleartext signed message (`InRelease`) and returns the signed text, with
    /// `\n` line ends. Anything outside the signed part is refused.
    pub fn verify_cleartext(&self, message: &[u8], now: u64) -> Verdict<String> {
        if message.len() > MAX_INPUT {
            return Err(Refusal::Malformed);
        }
        let text = std::str::from_utf8(message).map_err(|_| Refusal::Malformed)?;
        let (message, _) =
            CleartextSignedMessage::from_string(text).map_err(|_| Refusal::Malformed)?;
        let [signature] = message.signatures() else {
            return Err(Refusal::NotOneSignature);
        };
        let signed = message.signed_text();
        self.check(signature, SignatureType::Text, signed.as_bytes(), now)?;
        Ok(signed.replace("\r\n", "\n"))
    }

    fn check(
        &self,
        signature: &Signature,
        expected: SignatureType,
        data: &[u8],
        now: u64,
    ) -> Verdict<()> {
        if signature.version() != SignatureVersion::V4 || signature.typ() != Some(expected) {
            return Err(Refusal::Malformed);
        }
        if !is_strong(signature) {
            return Err(Refusal::WeakHash);
        }
        if has_unknown_critical_part(signature) {
            return Err(Refusal::Malformed);
        }
        let made = created(signature).ok_or(Refusal::Malformed)?;
        let subkey = self
            .subkeys
            .iter()
            .find(|s| issued_by(signature, &s.key))
            .ok_or(Refusal::UnknownKey)?;
        // The mathematics first: what follows then speaks about a genuine signature.
        signature
            .verify(&subkey.key, data)
            .map_err(|_| Refusal::Bad)?;
        let subkey_expires = subkey.expires?;
        if made > now + CLOCK_SKEW {
            return Err(Refusal::FromTheFuture);
        }
        if made < subkey.created {
            return Err(Refusal::Bad);
        }
        if is_past(signature, now) {
            return Err(Refusal::SignatureExpired);
        }
        for expires in [subkey_expires, self.primary_expires].into_iter().flatten() {
            if made >= expires || now >= expires {
                return Err(Refusal::KeyExpired);
            }
        }
        Ok(())
    }
}

fn certificates(file: &[u8]) -> Result<Vec<SignedPublicKey>> {
    let unreadable = |_| Error::signature("the release keyring is unreadable");
    if file.len() > MAX_INPUT {
        return Err(Error::signature("the release keyring is too large"));
    }
    let (found, _) = SignedPublicKey::from_reader_many(file).map_err(unreadable)?;
    found
        .collect::<std::result::Result<Vec<_>, _>>()
        .map_err(unreadable)
}

/// Valid self-signatures of the primary key: on its user ids, or directly on it.
fn self_signatures(cert: &SignedPublicKey) -> impl Iterator<Item = &Signature> {
    let primary = &cert.primary_key;
    let usable = |s: &&Signature| is_strong(s) && !has_unknown_critical_part(s);
    let on_ids = cert.details.users.iter().flat_map(move |user| {
        user.signatures
            .iter()
            .filter(usable)
            .filter(move |s| s.is_certification() && issued_by(s, primary))
            .filter(move |s| {
                s.verify_certification(primary, Tag::UserId, &user.id)
                    .is_ok()
            })
    });
    let direct = cert
        .details
        .direct_signatures
        .iter()
        .filter(usable)
        .filter(move |s| s.typ() == Some(SignatureType::Key) && s.verify_key(primary).is_ok());
    on_ids.chain(direct)
}

/// What the primary key says about `subkey`: when it expires, or why it may not sign.
fn binding(
    primary: &PublicKey,
    subkey: &PublicSubkey,
    signatures: &[Signature],
    now: u64,
) -> Verdict<Option<u64>> {
    let genuine = |s: &&Signature| s.verify_subkey_binding(primary, subkey).is_ok();
    let of_type = |typ| signatures.iter().filter(move |s| s.typ() == Some(typ));
    if of_type(SignatureType::SubkeyRevocation).any(|s| genuine(&s)) {
        return Err(Refusal::KeyRevoked);
    }
    let (_, newest) = of_type(SignatureType::SubkeyBinding)
        .filter(|s| is_strong(s) && !has_unknown_critical_part(s))
        .filter(genuine)
        .filter_map(|s| created(s).map(|made| (made, s)))
        .filter(|(made, _)| *made <= now + CLOCK_SKEW)
        .max_by_key(|(made, _)| *made)
        .ok_or(Refusal::NotASigningKey)?;
    if is_past(newest, now) {
        return Err(Refusal::KeyExpired);
    }
    let agreed = newest.embedded_signature().is_some_and(|back| {
        is_strong(back) && back.verify_primary_key_binding(subkey, primary).is_ok()
    });
    if !newest.key_flags().sign() || !agreed {
        return Err(Refusal::NotASigningKey);
    }
    Ok(key_expiry(newest, subkey))
}

fn is_strong(signature: &Signature) -> bool {
    matches!(
        signature.hash_alg(),
        Some(HashAlgorithm::Sha256 | HashAlgorithm::Sha384 | HashAlgorithm::Sha512)
    )
}

/// RFC 9580, 5.2.3.7: a critical part the reader does not know voids the signature.
fn has_unknown_critical_part(signature: &Signature) -> bool {
    signature.config().is_none_or(|config| {
        config.hashed_subpackets().any(|part| {
            part.is_critical
                && matches!(
                    part.data,
                    SubpacketData::Notation(_)
                        | SubpacketData::Other(..)
                        | SubpacketData::Experimental(..)
                )
        })
    })
}

fn issued_by(signature: &Signature, key: &impl KeyDetails) -> bool {
    let fingerprints = signature.issuer_fingerprint();
    if fingerprints.is_empty() {
        let id = key.legacy_key_id();
        return signature.issuer_key_id().contains(&&id);
    }
    fingerprints.contains(&&key.fingerprint())
}

fn created(signature: &Signature) -> Option<u64> {
    signature.created().map(|t| u64::from(t.as_secs()))
}

/// Whether the signature itself had a lifetime and it is over.
fn is_past(signature: &Signature, now: u64) -> bool {
    end_of(signature).is_some_and(|end| now >= end)
}

/// When the signature itself ends, `None` for never.
fn end_of(signature: &Signature) -> Option<u64> {
    let seconds = signature.signature_expiration_time()?.as_secs()?;
    Some(created(signature)? + u64::from(seconds))
}

fn key_expiry(signature: &Signature, key: &impl KeyDetails) -> Option<u64> {
    let seconds = signature.key_expiration_time()?.as_secs()?;
    Some(u64::from(key.created_at().as_secs()) + u64::from(seconds))
}
