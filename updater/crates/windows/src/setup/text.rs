//! Words of the installer, in French and English.

use std::path::PathBuf;

use meshloom_update_core::{Error, Kind};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Language {
    French,
    English,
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
            Step::Unpacking => self.pick("Installation…", "Installing…"),
            Step::Starting => self.pick(
                "Démarrage de Meshloom. Cela peut prendre quelques minutes…",
                "Starting Meshloom. This can take a few minutes…",
            ),
        }
    }

    pub fn done(self) -> &'static str {
        self.pick("Meshloom est installé.", "Meshloom is installed.")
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

    pub fn confirm_uninstall(self) -> &'static str {
        self.pick(
            "Désinstaller Meshloom ?\n\nVos messages et réglages seront conservés.",
            "Uninstall Meshloom?\n\nYour messages and settings will be kept.",
        )
    }

    /// Asked again when the command line says `--delete-data`.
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

    /// Uninstalled, but another program holds files in these folders.
    pub fn left_behind(self, folders: &[PathBuf]) -> String {
        let advice = self.pick(
            "Un autre programme utilise encore des fichiers. Fermez-le, puis supprimez :",
            "Another program still uses some files. Close it, then delete:",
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

    /// What went wrong in words, then the detail as the log has it.
    pub fn failure(self, error: &Error) -> String {
        let words = match error.kind {
            Kind::Network => self.pick(
                "Le téléchargement a échoué. Vérifiez la connexion à Internet et réessayez.",
                "The download failed. Check the Internet connection and try again.",
            ),
            Kind::Signature => self.pick(
                "Le fichier n’est pas reconnu comme venant de Meshloom. Vérifiez la date de \
                 l’ordinateur, puis téléchargez de nouveau l’installeur.",
                "The file is not recognised as coming from Meshloom. Check the date of this \
                 computer, then download the installer again.",
            ),
            Kind::Space => self.pick(
                "Il n’y a pas assez de place sur le disque.",
                "There is not enough free disk space.",
            ),
            Kind::NotNewer => self.pick(
                "Une version plus récente est déjà installée.",
                "A newer version is already installed.",
            ),
            Kind::Busy => self.pick(
                "Une mise à jour est déjà en cours. Réessayez dans quelques minutes.",
                "An update is already running. Try again in a few minutes.",
            ),
            Kind::Other => self.pick("L’installation a échoué.", "The installation failed."),
        };
        format!("{words}\n\n({error})")
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_failure_says_what_to_do_and_keeps_the_detail() {
        let error = Error::network("could not reach github.com");
        for (language, word) in [
            (Language::French, "Internet et réessayez"),
            (Language::English, "try again"),
        ] {
            let text = language.failure(&error);
            assert!(text.contains(word));
            assert!(text.ends_with("(could not reach github.com)"));
        }
    }
}
