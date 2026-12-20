//! Gives the programs their icon, and the installer its manifest: administrator rights,
//! current controls, sharp text.

use std::path::Path;

/// The icons of the web interface, beside `favicon.ico`. 0 stands for 256 pixels.
const ICONS: [(&str, u8); 2] = [("favicon-96x96.png", 96), ("favicon-256x256.png", 0)];
const PUBLIC: &str = "../../../frontend/public";

fn main() {
    println!("cargo::rerun-if-changed=build.rs");
    println!("cargo::rerun-if-changed=setup.manifest");
    println!("cargo::rerun-if-changed={PUBLIC}/favicon.ico");
    for (name, _) in ICONS {
        println!("cargo::rerun-if-changed={PUBLIC}/{name}");
    }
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
        let icon = format!("{dir}\\icon.res");
        std::fs::write(&icon, icon_resource()).expect("the icon can be written");
        println!("cargo::rustc-link-arg-bins={icon}");
    }
}

/// The compiled resource file the linker takes: what `rc.exe` would make of an icon. The
/// format (`RESOURCEHEADER`) is small enough to need no tool.
fn icon_resource() -> Vec<u8> {
    const RT_ICON: u16 = 3;
    const RT_GROUP_ICON: u16 = 14;
    let read = |name: &str| std::fs::read(Path::new(PUBLIC).join(name)).expect("the icon exists");

    let mut pictures = Vec::new();
    // An `.ico` is a count, then entries of 16 bytes that say where each picture is.
    let ico = read("favicon.ico");
    let number =
        |at: usize| u32::from_le_bytes(ico[at..at + 4].try_into().expect("four bytes")) as usize;
    for entry in (0..usize::from(ico[4])).map(|n| 6 + n * 16) {
        let (length, start) = (number(entry + 8), number(entry + 12));
        pictures.push((ico[entry], ico[start..start + length].to_vec()));
    }
    pictures.extend(ICONS.map(|(name, size)| (size, read(name))));

    // The file starts with an empty resource.
    let mut file = resource(0, 0, &[]);
    let mut group = [0, 1, pictures.len() as u16].map(u16::to_le_bytes).concat();
    for (id, (size, picture)) in (1_u16..).zip(&pictures) {
        file.extend(resource(RT_ICON, id, picture));
        // Width, height, no palette, then one plane of 32 bits.
        group.extend([*size, *size, 0, 0, 1, 0, 32, 0]);
        group.extend((picture.len() as u32).to_le_bytes());
        group.extend(id.to_le_bytes());
    }
    file.extend(resource(RT_GROUP_ICON, 1, &group));
    file
}

fn resource(kind: u16, id: u16, data: &[u8]) -> Vec<u8> {
    const HEADER: u32 = 32;
    let mut bytes = Vec::new();
    bytes.extend((data.len() as u32).to_le_bytes());
    bytes.extend(HEADER.to_le_bytes());
    // `0xffff` says that a number follows, not a name.
    for word in [0xffff, kind, 0xffff, id] {
        bytes.extend(word.to_le_bytes());
    }
    // Versions, flags, language: none.
    bytes.extend([0; 16]);
    bytes.extend(data);
    bytes.resize(bytes.len().next_multiple_of(4), 0);
    bytes
}
