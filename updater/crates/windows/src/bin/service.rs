//! The Meshloom service. See `sys::host`.

#[cfg(windows)]
fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if let Err(error) = meshloom_windows::sys::host::main(&args) {
        eprintln!("{error}");
        std::process::exit(1);
    }
}

#[cfg(not(windows))]
fn main() {
    eprintln!("This program runs on Windows only.");
    std::process::exit(1);
}
