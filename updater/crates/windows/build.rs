//! Gives the installer its manifest: administrator rights, current controls, sharp text.

fn main() {
    println!("cargo::rerun-if-changed=setup.manifest");
    let msvc = std::env::var("CARGO_CFG_TARGET_ENV").is_ok_and(|env| env == "msvc");
    if msvc {
        // A copy: the manifest tool of Visual Studio cannot read a network path, which is
        // what this folder is when it lives in WSL.
        let dir = std::env::var("OUT_DIR").expect("set by cargo");
        std::fs::copy("setup.manifest", format!("{dir}\\setup.manifest"))
            .expect("the manifest can be copied");
        for argument in [
            "/MANIFEST:EMBED".to_owned(),
            // The manifest file has the only request for rights.
            "/MANIFESTUAC:NO".to_owned(),
            format!("/MANIFESTINPUT:{dir}\\setup.manifest"),
        ] {
            println!("cargo::rustc-link-arg-bin=Meshloom-Setup={argument}");
        }
    }
}
