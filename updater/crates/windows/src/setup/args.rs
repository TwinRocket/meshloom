//! Command line of `Meshloom-Setup.exe`.

use std::path::PathBuf;

pub const USAGE: &str = "\
Meshloom-Setup                     install or update Meshloom (window)
  --silent                         no window; the exit code tells the result
  --zip FILE                       install this meshloom-X.Y.Z-windows-x64.zip; SHA256SUMS
                                   and SHA256SUMS.asc of the release must be beside it
  --port N                         port of the web interface (default 8000)
  --keep-awake, --no-keep-awake    keep this computer awake while it is plugged in, or not
                                   (default: on at a first installation, then as chosen)
  --screen-off, --no-screen-off    with --keep-awake, still turn the screen off after 10
                                   minutes on mains power, or not (same default)
  --uninstall [--delete-data]      remove Meshloom; the data stays unless asked
Exit codes: 0 done, 1 failed, 2 wrong command line, 3 the port is in use";

#[derive(Debug, Default, PartialEq, Eq)]
pub struct Options {
    pub silent: bool,
    pub zip: Option<PathBuf>,
    pub port: Option<u16>,
    /// `None`: as chosen before, or the default of a first installation.
    pub keep_awake: Option<bool>,
    pub screen_off: Option<bool>,
    pub uninstall: bool,
    pub delete_data: bool,
}

impl Options {
    /// Reads the arguments after the program name. An error is a sentence for the user.
    pub fn parse(args: impl IntoIterator<Item = String>) -> Result<Self, String> {
        let mut options = Self::default();
        let mut args = args.into_iter();
        while let Some(arg) = args.next() {
            let mut value = || args.next().ok_or(format!("{arg} needs a value"));
            match arg.as_str() {
                "--silent" => options.silent = true,
                "--zip" => options.zip = Some(value()?.into()),
                "--port" => {
                    let port = value()?.parse().ok().filter(|port| *port != 0);
                    options.port = Some(port.ok_or("--port needs a number from 1 to 65535")?);
                }
                "--keep-awake" => options.keep_awake = Some(true),
                "--no-keep-awake" => options.keep_awake = Some(false),
                "--screen-off" => options.screen_off = Some(true),
                "--no-screen-off" => options.screen_off = Some(false),
                "--uninstall" => options.uninstall = true,
                "--delete-data" => options.delete_data = true,
                _ => return Err(format!("unknown option {arg}")),
            }
        }
        if options.delete_data && !options.uninstall {
            return Err("--delete-data goes with --uninstall".into());
        }
        if options.uninstall
            && (options.zip.is_some()
                || options.port.is_some()
                || options.keep_awake.is_some()
                || options.screen_off.is_some())
        {
            return Err("--uninstall takes only --silent and --delete-data".into());
        }
        Ok(options)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn parse(line: &str) -> Result<Options, String> {
        Options::parse(line.split_whitespace().map(str::to_owned))
    }

    #[test]
    fn reads_the_options() {
        assert_eq!(parse("").unwrap(), Options::default());
        let options = parse("--silent --zip C:\\a.zip --port 8080 --keep-awake").unwrap();
        assert!(options.silent && !options.uninstall);
        assert_eq!((options.keep_awake, options.screen_off), (Some(true), None));
        assert_eq!(options.zip, Some("C:\\a.zip".into()));
        assert_eq!(options.port, Some(8080));
        let options = parse("--no-keep-awake --no-screen-off").unwrap();
        assert_eq!(
            (options.keep_awake, options.screen_off),
            (Some(false), Some(false))
        );
        assert_eq!(parse("--screen-off").unwrap().screen_off, Some(true));
        assert!(parse("--uninstall --delete-data").unwrap().delete_data);
    }

    #[test]
    fn refuses_what_it_does_not_know() {
        for line in [
            "--help-me",
            "/S",
            "--zip",
            "--port",
            "--port 0",
            "--port 70000",
            "--port x",
            "--delete-data",
            "--uninstall --port 80",
            "--uninstall --zip a",
            "--uninstall --no-keep-awake",
            "--uninstall --screen-off",
        ] {
            assert!(parse(line).is_err(), "{line}");
        }
    }
}
