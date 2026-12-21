//! Words of the installer, in French and English.

use std::path::{Path, PathBuf};

use meshloom_update_core::{Error, Kind};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Language {
    French,
    English,
}

/// What the program was asked to do.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Task {
    Install,
    Uninstall,
}

/// Steps the window names while it works.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Step {
    Searching,
    Downloading,
    Unpacking,
    Starting,
}

impl Language {
    fn pick(self, french: &'static str, english: &'static str) -> &'static str {
        match self {
            Self::French => french,
            Self::English => english,
        }
    }

    pub fn title(self) -> &'static str {
        self.pick("Installation de Meshloom", "Meshloom setup")
    }

    pub fn welcome(self) -> &'static str {
        self.pick(
            "Meshloom va être installé sur cet ordinateur. Il démarrera avec Windows et \
             s’ouvrira dans votre navigateur.",
            "Meshloom will be installed on this computer. It will start with Windows and open \
             in your browser.",
        )
    }

    pub fn keep_awake(self) -> &'static str {
        self.pick(
            "Garder ce PC allumé quand il est branché",
            "Keep this PC awake while plugged in",
        )
    }

    /// Under `keep_awake`, which it goes with.
    pub fn screen_off(self) -> &'static str {
        self.pick(
            "Éteindre quand même l’écran après 10 minutes",
            "Still turn the screen off after 10 minutes",
        )
    }

    pub fn install(self) -> &'static str {
        self.pick("Installer", "Install")
    }

    pub fn open(self) -> &'static str {
        self.pick("Ouvrir Meshloom", "Open Meshloom")
    }

    pub fn step(self, step: Step) -> &'static str {
        match step {
            Step::Searching => self.pick("Recherche de la version…", "Looking for the version…"),
            Step::Downloading => self.pick("Téléchargement…", "Downloading…"),
            Step::Unpacking => self.pick(
                "Installation. Cela peut prendre quelques minutes…",
                "Installing. This can take a few minutes…",
            ),
            Step::Starting => self.pick(
                "Démarrage de Meshloom. Cela peut prendre quelques minutes…",
                "Starting Meshloom. This can take a few minutes…",
            ),
        }
    }

    pub fn done(self) -> &'static str {
        self.pick("Meshloom est installé.", "Meshloom is installed.")
    }

    /// Shown when Windows takes the network for a public one. The choice stays with the user.
    pub fn public_network(self) -> &'static str {
        self.pick(
            "Ce réseau est « Public » pour Windows, donc vos téléphones ne pourront pas ouvrir \
             Meshloom : si vous êtes chez vous, choisissez « Réseau privé » dans \
             Paramètres > Réseau et Internet.",
            "Windows sees this network as public, so your phones cannot open Meshloom: if you \
             are at home, choose “Private network” in Settings > Network & internet.",
        )
    }

    pub fn port_in_use(self, port: u16, other: u16) -> String {
        match self {
            Self::French => format!(
                "Un autre programme utilise déjà le port {port}.\n\nInstaller Meshloom sur le \
                 port {other} ?"
            ),
            Self::English => format!(
                "Another program already uses port {port}.\n\nInstall Meshloom on port {other}?"
            ),
        }
    }

    pub fn uninstall_question(self) -> &'static str {
        self.pick("Désinstaller Meshloom ?", "Uninstall Meshloom?")
    }

    pub fn keep_data(self) -> &'static str {
        self.pick(
            "Garder mes messages, mes réglages et mes comptes, pour une prochaine installation",
            "Keep my messages, settings and accounts for a later installation",
        )
    }

    pub fn delete_data(self) -> &'static str {
        self.pick(
            "Tout supprimer définitivement",
            "Delete everything permanently",
        )
    }

    pub fn uninstall(self) -> &'static str {
        self.pick("Désinstaller", "Uninstall")
    }

    /// Asked before anything is deleted, whether the window or the command line chose it.
    pub fn confirm_delete(self) -> &'static str {
        self.pick(
            "Désinstaller Meshloom et supprimer définitivement vos messages, vos réglages et \
             vos comptes ?",
            "Uninstall Meshloom and permanently delete your messages, settings and accounts?",
        )
    }

    pub fn uninstalled(self) -> &'static str {
        self.pick(
            "Meshloom est désinstallé.",
            "Meshloom has been uninstalled.",
        )
    }

    pub fn data_kept(self) -> &'static str {
        self.pick(
            "Vos messages, réglages et comptes sont restés sur ce PC : une nouvelle \
             installation les retrouvera.",
            "Your messages, settings and accounts are still on this PC: a new installation \
             will find them.",
        )
    }

    /// Uninstalled, but another program holds files in these folders.
    pub fn left_behind(self, folders: &[PathBuf]) -> String {
        let advice = self.pick(
            "Il reste des fichiers qu’un autre programme utilise. Fermez-le ou redémarrez \
             l’ordinateur, puis supprimez :",
            "Some files are still used by another program. Close it or restart the computer, \
             then delete:",
        );
        let mut text = format!("{}\n\n{advice}", self.uninstalled());
        for folder in folders {
            text.push_str(&format!("\n{}", folder.display()));
        }
        text
    }

    pub fn busy_closing(self) -> &'static str {
        self.pick(
            "L’installation est en cours. Attendez la fin avant de fermer.",
            "The installation is running. Wait until it ends before closing.",
        )
    }

    /// What went wrong and what to do. The technical detail, in English, is only in the log.
    /// Its place is given when the words alone do not say enough.
    pub fn failure(self, task: Task, error: &Error, log: Option<&Path>) -> String {
        let words = match error.kind {
            Kind::Busy => self.pick(
                "Meshloom est déjà en cours d’installation ou de mise à jour. Réessayez dans \
                 quelques minutes.",
                "Meshloom is already being installed or updated. Try again in a few minutes.",
            ),
            _ if task == Task::Uninstall => self.pick(
                "La désinstallation n’a pas pu se terminer. Redémarrez l’ordinateur, puis \
                 réessayez.",
                "Meshloom could not be fully uninstalled. Restart the computer, then try again.",
            ),
            Kind::Network => self.pick(
                "Le téléchargement a échoué. Vérifiez la connexion à Internet et réessayez.",
                "The download failed. Check the Internet connection and try again.",
            ),
            Kind::Unavailable => self.pick(
                "Cette version n’est pas encore disponible pour Windows. Réessayez plus tard.",
                "This version is not available for Windows yet. Try again later.",
            ),
            Kind::Signature => self.pick(
                "Le fichier n’est pas reconnu comme venant de Meshloom. Vérifiez la date de \
                 l’ordinateur, puis téléchargez de nouveau l’installeur.",
                "The file is not recognised as coming from Meshloom. Check the date of this \
                 computer, then download the installer again.",
            ),
            Kind::Space => self.pick(
                "Il n’y a pas assez de place sur le disque. Libérez de la place, puis réessayez.",
                "There is not enough free disk space. Free some space, then try again.",
            ),
            Kind::NotNewer => self.pick(
                "Une version plus récente est déjà installée.",
                "A newer version is already installed.",
            ),
            Kind::Blocked => self.pick(
                "Windows a bloqué Meshloom sur cet ordinateur. Rien n’a été modifié.\n\n\
                 Windows se protège ainsi des programmes qu’il ne connaît pas encore, avec \
                 « Contrôle intelligent des applications » par exemple. Vous pouvez installer \
                 Meshloom sur un autre appareil.",
                "Windows blocked Meshloom on this computer. Nothing was changed.\n\n\
                 This is how Windows protects itself from programs it does not know yet, with \
                 Smart App Control for example. You can install Meshloom on another device.",
            ),
            Kind::InUse => self.pick(
                "Un autre programme utilise les fichiers de Meshloom. Redémarrez l’ordinateur, \
                 puis réessayez.",
                "Another program uses the files of Meshloom. Restart the computer, then try \
                 again.",
            ),
            Kind::Unsupported => self.pick(
                "Meshloom a besoin de Windows 11 ou de Windows 10 (22H2), en 64 bits.",
                "Meshloom needs 64-bit Windows 11 or Windows 10 (22H2).",
            ),
            Kind::FailedTrial => self.pick(
                "Cette version de Meshloom ne démarre pas sur cet ordinateur. Rien n’a été \
                 modifié.",
                "This version of Meshloom does not start on this computer. Nothing was changed.",
            ),
            Kind::DoesNotStart => self.pick(
                "Meshloom ne démarre pas sur cet ordinateur. Redémarrez l’ordinateur, puis \
                 réessayez.",
                "Meshloom does not start on this computer. Restart the computer, then try again.",
            ),
            Kind::Other => self.pick(
                "L’installation n’a pas pu se terminer. Redémarrez l’ordinateur, puis réessayez.",
                "The installation could not finish. Restart the computer, then try again.",
            ),
        };
        let vague = task == Task::Install
            && matches!(
                error.kind,
                Kind::FailedTrial | Kind::DoesNotStart | Kind::Other
            );
        match log.filter(|_| vague) {
            Some(log) => {
                let details = self.pick("Détails :", "Details:");
                format!("{words}\n\n{details} {}", log.display())
            }
            None => words.to_owned(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const KINDS: [Kind; 12] = [
        Kind::Network,
        Kind::Unavailable,
        Kind::Signature,
        Kind::Space,
        Kind::NotNewer,
        Kind::Busy,
        Kind::Blocked,
        Kind::FailedTrial,
        Kind::DoesNotStart,
        Kind::InUse,
        Kind::Unsupported,
        Kind::Other,
    ];

    #[test]
    fn a_failure_is_told_without_the_english_detail() {
        let log = Path::new("install.log");
        for kind in KINDS {
            let error = Error::new(kind, "os error 5");
            for task in [Task::Install, Task::Uninstall] {
                let french = Language::French.failure(task, &error, Some(log));
                let english = Language::English.failure(task, &error, Some(log));
                assert_ne!(french, english);
                assert!(!french.contains("os error") && !english.contains("os error"));
            }
        }
    }

    #[test]
    fn the_log_is_named_only_when_the_words_do_not_say_enough() {
        let text =
            |kind, log| Language::English.failure(Task::Install, &Error::new(kind, "x"), log);
        let log = Some(Path::new("install.log"));
        assert!(text(Kind::Other, log).ends_with("Details: install.log"));
        assert!(!text(Kind::Other, None).contains("Details"));
        assert!(!text(Kind::Network, log).contains("Details"));
    }

    #[test]
    fn a_failed_trial_is_not_told_as_a_meshloom_that_is_down() {
        let error = Error::new(Kind::FailedTrial, "x");
        let text = Language::English.failure(Task::Install, &error, None);
        assert!(text.contains("Nothing was changed") && !text.contains("Restart"));
        let text = Language::French.failure(Task::Install, &error, None);
        assert!(text.contains("Rien n’a été modifié") && !text.contains("Redémarrez"));
    }

    /// A button takes `&` for the mark of its keyboard shortcut and does not show it.
    #[test]
    fn no_button_has_an_ampersand() {
        for language in [Language::French, Language::English] {
            let texts = [
                language.keep_awake(),
                language.screen_off(),
                language.install(),
                language.open(),
            ];
            for text in texts {
                assert!(!text.contains('&'), "{text}");
            }
        }
    }

    #[test]
    fn a_failed_uninstallation_does_not_speak_of_an_installation() {
        for kind in KINDS {
            let error = Error::new(kind, "x");
            let french = Language::French.failure(Task::Uninstall, &error, None);
            assert!(!french.contains("L’installation"), "{french}");
            let english = Language::English.failure(Task::Uninstall, &error, None);
            assert!(!english.contains("The installation"), "{english}");
        }
    }
}
