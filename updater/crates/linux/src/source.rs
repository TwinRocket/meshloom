//! The package source: is it signature-checked, and which channel does it follow?
//!
//! Two questions, two levels. An update only needs the Meshloom source to be checked, so a
//! signed mirror will do. A channel change rewrites the source, so it must be exactly the
//! one `install.sh` and `postinstall.sh` write: change the three together.

use std::path::{Path, PathBuf};

use meshloom_update_core::Channel;

use crate::host::{Host, files_in};

const HOST: &str = "twinrocket.github.io/meshloom";
const APT_LIST: &str = "/etc/apt/sources.list.d/meshloom.list";
const APT_PIN: &str = "/etc/apt/preferences.d/meshloom.pref";
const DNF_REPO: &str = "/etc/yum.repos.d/meshloom.repo";
/// Each turns signature checks off for one source.
const INSECURE: [&str; 4] = [
    "trusted",
    "allow-insecure",
    "allow-weak",
    "allow-downgrade-to-insecure",
];

const NO_APT_SOURCE: &str = "no Meshloom apt source found";
const NO_DNF_SOURCE: &str = "no [meshloom] dnf repository found";
const NO_MANAGER: &str = "no supported package manager";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Manager {
    Apt,
    Dnf,
}

impl Manager {
    pub fn of(host: &Host) -> Option<Self> {
        if host.has("apt-get") {
            Some(Self::Apt)
        } else if host.has("dnf") {
            Some(Self::Dnf)
        } else {
            None
        }
    }

    /// The file of the source, as the installer names it.
    pub fn source(self, host: &Host) -> PathBuf {
        host.path(match self {
            Self::Apt => APT_LIST,
            Self::Dnf => DNF_REPO,
        })
    }

    /// The one line that names the suite.
    fn suite_line(self, channel: Channel) -> String {
        match (self, channel) {
            (Self::Apt, Channel::Stable) => apt_line("stable"),
            (Self::Apt, Channel::Beta) => apt_line("testing"),
            (Self::Dnf, Channel::Stable) => format!("baseurl=https://{HOST}/rpm/$basearch"),
            (Self::Dnf, Channel::Beta) => format!("baseurl=https://{HOST}/rpm/testing/$basearch"),
        }
    }

    /// The official source, without its comments.
    fn expected(self, channel: Channel) -> String {
        let line = self.suite_line(channel);
        match self {
            Self::Apt => line,
            Self::Dnf => format!(
                "[meshloom]\nname=Meshloom\n{line}\nenabled=1\ngpgcheck=1\nrepo_gpgcheck=1\n\
                 gpgkey=file:///usr/share/keyrings/meshloom-archive-keyring.asc"
            ),
        }
    }

    /// The channel of `text`, when it is exactly the official source.
    fn channel_of(self, text: &str) -> Option<Channel> {
        let active: Vec<&str> = active_lines(text).collect();
        let active = active.join("\n");
        [Channel::Stable, Channel::Beta]
            .into_iter()
            .find(|channel| active == self.expected(*channel))
    }

    /// The channel this machine follows. `None` when its source is not the one the installer
    /// writes, or when another file offers Meshloom too: ours would not decide then.
    pub fn channel(self, host: &Host) -> std::io::Result<Option<Channel>> {
        let ours = self.source(host);
        if ours.is_symlink() || !ours.is_file() {
            return Ok(None);
        }
        for file in self.all_sources(host) {
            if file != ours && active_lines(&read(&file)?).any(|line| self.offers(line)) {
                host.log(&format!("another Meshloom source: {}", file.display()));
                return Ok(None);
            }
        }
        Ok(self.channel_of(&read(&ours)?))
    }

    fn offers(self, line: &str) -> bool {
        let section = self == Self::Dnf && line.trim_start_matches(space).starts_with("[meshloom]");
        section || line.contains(HOST)
    }

    fn all_sources(self, host: &Host) -> Vec<PathBuf> {
        let dir = |path, suffix| files_in(&host.path(path), suffix);
        match self {
            Self::Apt => [apt_lists(host), dir("/etc/apt/sources.list.d", ".sources")],
            Self::Dnf => [
                dir("/etc/yum.repos.d", ".repo"),
                dir("/etc/dnf/repos.override.d", ".repo"),
            ],
        }
        .concat()
    }

    /// `source` with the suite of `to`, everything else as it was, comments included. `None`
    /// when the result is not the official source.
    pub fn moved(self, source: &[u8], from: Channel, to: Channel) -> Option<Vec<u8>> {
        let (from, line) = (self.suite_line(from), self.suite_line(to));
        let mut moved = Vec::with_capacity(source.len() + 8);
        for old in source
            .strip_suffix(b"\n")
            .unwrap_or(source)
            .split(|byte| *byte == b'\n')
        {
            let same = old != from.as_bytes();
            moved.extend_from_slice(if same { old } else { line.as_bytes() });
            moved.push(b'\n');
        }
        (self.channel_of(&String::from_utf8_lossy(&moved)) == Some(to)).then_some(moved)
    }
}

fn apt_line(suite: &str) -> String {
    let keyring = "/usr/share/keyrings/meshloom-archive-keyring.gpg";
    format!("deb [signed-by={keyring}] https://{HOST}/apt {suite} main")
}

/// What is wrong with the Meshloom source, for a person to read. Empty when the package
/// manager checks its signatures; a file that cannot be read is an error, never a pass.
pub fn problems(host: &Host, manager: Option<Manager>) -> std::io::Result<Vec<String>> {
    match manager {
        Some(Manager::Apt) => apt_problems(host),
        Some(Manager::Dnf) => dnf_problems(host),
        None => Ok(vec![NO_MANAGER.to_owned()]),
    }
}

/// Whether `problems` say that this machine has no Meshloom source at all.
pub fn is_missing(problems: &[String]) -> bool {
    let missing = [NO_APT_SOURCE, NO_DNF_SOURCE, NO_MANAGER];
    problems.iter().any(|p| missing.contains(&p.as_str()))
}

/// Only the Meshloom source matters: the origin pin, checked here too, keeps every other one
/// from providing the `meshloom` package.
fn apt_problems(host: &Host) -> std::io::Result<Vec<String>> {
    let mut found = false;
    let mut problems = Vec::new();
    for file in apt_lists(host) {
        for line in read(&file)?.lines().map(without_comment) {
            let ours = line.contains(HOST) || is_named_meshloom(&file);
            if words(line).next() != Some("deb") || !ours {
                continue;
            }
            found = true;
            let name = file.display();
            if INSECURE.iter().any(|o| line.contains(&format!("{o}=yes"))) {
                problems.push(format!("{name}: insecure option on the Meshloom source"));
            }
            if !line.contains("signed-by=") {
                problems.push(format!("{name}: no signed-by="));
            }
        }
    }
    for file in files_in(&host.path("/etc/apt/sources.list.d"), ".sources") {
        let text = read(&file)?;
        let lines: Vec<&str> = text.lines().map(without_comment).collect();
        for stanza in lines.split(|line| line.chars().all(space)) {
            let (mut ours, mut insecure, mut signed) = (false, false, false);
            for line in stanza {
                let mut words = words(line);
                let key = words.next().unwrap_or_default().to_ascii_lowercase();
                let value = words.next().unwrap_or_default();
                match key.strip_suffix(':').unwrap_or_default() {
                    "uris" => ours |= line.contains(HOST) || is_named_meshloom(&file),
                    "signed-by" => signed = true,
                    option if INSECURE.contains(&option) => {
                        insecure |= value.eq_ignore_ascii_case("yes");
                    }
                    _ => {}
                }
            }
            if !ours {
                continue;
            }
            found = true;
            let name = file.display();
            if insecure {
                problems.push(format!("{name}: insecure option on the Meshloom source"));
            }
            if !signed {
                problems.push(format!("{name}: no Signed-By"));
            }
        }
    }
    if !found {
        problems.push(NO_APT_SOURCE.to_owned());
    }
    let pin = host.path(APT_PIN);
    let pinned = |line: &str| line.starts_with("Pin: origin \"twinrocket.github.io\"");
    if !pin.is_file() || !read(&pin)?.lines().any(pinned) {
        problems.push(format!("missing apt pin {}", pin.display()));
    }
    Ok(problems)
}

fn dnf_problems(host: &Host) -> std::io::Result<Vec<String>> {
    let mut found = false;
    let mut problems = Vec::new();
    for file in files_in(&host.path("/etc/yum.repos.d"), ".repo") {
        // For each [meshloom]: whether the packages, then the metadata, are checked.
        let mut sections: Vec<[bool; 2]> = Vec::new();
        let mut ours = false;
        for line in read(&file)?.lines() {
            let line: String = without_comment(line)
                .chars()
                .filter(|c| !space(*c))
                .collect();
            if line.len() > 1 && line.starts_with('[') && line.ends_with(']') {
                ours = line == "[meshloom]";
                if ours {
                    sections.push([false; 2]);
                }
            } else if let (true, Some(checks)) = (ours, sections.last_mut()) {
                for (check, key) in checks.iter_mut().zip(["gpgcheck=", "repo_gpgcheck="]) {
                    if let Some(value) = line.strip_prefix(key) {
                        *check = value == "1";
                    }
                }
            }
        }
        for [packages, metadata] in sections {
            found = true;
            let name = file.display();
            if !packages {
                problems.push(format!("{name}: gpgcheck is not 1"));
            }
            if !metadata {
                problems.push(format!("{name}: repo_gpgcheck is not 1"));
            }
        }
    }
    if !found {
        problems.push(NO_DNF_SOURCE.to_owned());
    }
    Ok(problems)
}

/// The one-line sources: `sources.list`, then `sources.list.d/*.list`.
fn apt_lists(host: &Host) -> Vec<PathBuf> {
    let main = Some(host.path("/etc/apt/sources.list")).filter(|path| path.is_file());
    main.into_iter()
        .chain(files_in(&host.path("/etc/apt/sources.list.d"), ".list"))
        .collect()
}

fn read(path: &Path) -> std::io::Result<String> {
    match std::fs::read(path) {
        Ok(bytes) => Ok(String::from_utf8_lossy(&bytes).into_owned()),
        Err(e) => Err(std::io::Error::new(
            e.kind(),
            format!("{}: {e}", path.display()),
        )),
    }
}

fn is_named_meshloom(file: &Path) -> bool {
    file.file_name()
        .is_some_and(|name| name.as_encoded_bytes().starts_with(b"meshloom"))
}

fn active_lines(text: &str) -> impl Iterator<Item = &str> {
    text.split('\n').filter(|line| {
        let start = line.trim_start_matches(space);
        !start.is_empty() && !start.starts_with('#')
    })
}

fn without_comment(line: &str) -> &str {
    line.split('#').next().unwrap_or_default()
}

fn words(line: &str) -> impl Iterator<Item = &str> {
    line.split([' ', '\t']).filter(|word| !word.is_empty())
}

fn space(c: char) -> bool {
    matches!(c, ' ' | '\t'..='\r')
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_exact_source_has_a_channel() {
        for manager in [Manager::Apt, Manager::Dnf] {
            for channel in [Channel::Stable, Channel::Beta] {
                let text = format!("# ours\n\n{}\n", manager.expected(channel));
                assert_eq!(manager.channel_of(&text), Some(channel));
                for other in [
                    text.replace("twinrocket", "mirror"),
                    text.replace("/meshloom-archive", "/other"),
                    text.replace('\n', "\r\n"),
                    format!("{text}{text}"),
                    format!("{text}x\n"),
                    String::new(),
                ] {
                    assert_eq!(manager.channel_of(&other), None, "{other:?}");
                }
            }
        }
    }

    #[test]
    fn a_move_changes_one_line_and_keeps_the_bytes_of_the_comments() {
        let (stable, beta) = (Channel::Stable, Channel::Beta);
        for manager in [Manager::Apt, Manager::Dnf] {
            let file = |channel| {
                let mut text = b"# caf\xe9\n\n".to_vec();
                text.extend_from_slice(manager.expected(channel).as_bytes());
                text.push(b'\n');
                text
            };
            let (on_stable, on_beta) = (file(stable), file(beta));
            assert_eq!(
                manager.moved(&on_stable, stable, beta).as_ref(),
                Some(&on_beta)
            );
            assert_eq!(
                manager.moved(&on_beta, beta, stable).as_ref(),
                Some(&on_stable)
            );
            // The last line may have no end; a file it does not know is never written.
            let cut = &on_stable[..on_stable.len() - 1];
            assert_eq!(manager.moved(cut, stable, beta).as_ref(), Some(&on_beta));
            assert_eq!(manager.moved(&on_stable, beta, beta), None);
            assert_eq!(manager.moved(b"deb x\n", stable, beta), None);
        }
    }
}
