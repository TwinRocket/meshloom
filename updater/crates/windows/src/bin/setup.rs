//! The installer. See `setup::window`.
#![windows_subsystem = "windows"]
// The file name is what people see in their downloads.
#![allow(non_snake_case)]

#[cfg(windows)]
fn main() {
    let args = std::env::args().skip(1).collect();
    std::process::exit(meshloom_windows::setup::window::main(args));
}

#[cfg(not(windows))]
fn main() {
    eprintln!("This program runs on Windows only.");
    std::process::exit(1);
}
