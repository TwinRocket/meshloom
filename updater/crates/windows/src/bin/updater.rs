//! The updater of the installed Meshloom. See `sys::updater`.

#[cfg(windows)]
fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if let Err(error) = meshloom_windows::sys::updater::main(&args) {
        eprintln!("{error}");
        std::process::exit(1);
    }
}

#[cfg(not(windows))]
fn main() {
    eprintln!("This program runs on Windows only.");
    std::process::exit(1);
}
