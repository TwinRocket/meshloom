//! Ports: is one free, and which process listens on it. And the kind of network.

use std::ffi::c_void;
use std::net::{Ipv4Addr, UdpSocket};
use std::ptr::{null, null_mut};

use windows_sys::Win32::Foundation::{CloseHandle, INVALID_HANDLE_VALUE, NO_ERROR};
use windows_sys::Win32::NetworkManagement::IpHelper::{
    GetExtendedTcpTable, MIB_TCP6ROW_OWNER_PID, MIB_TCPROW_OWNER_PID, TCP_TABLE_OWNER_PID_LISTENER,
};
use windows_sys::Win32::Networking::WinSock::{
    ADDRESS_FAMILY, AF_INET, AF_INET6, INVALID_SOCKET, IPPROTO_TCP, SOCK_STREAM, SOCKADDR_IN,
    WSACleanup, WSADATA, WSAEACCES, WSAEADDRINUSE, WSAGetLastError, WSAStartup, bind, closesocket,
    socket,
};
use windows_sys::Win32::System::Com::{
    CLSCTX_INPROC_SERVER, COINIT_MULTITHREADED, CoCreateInstance, CoInitializeEx, CoUninitialize,
};
use windows_sys::Win32::System::Diagnostics::ToolHelp::{
    CreateToolhelp32Snapshot, PROCESSENTRY32W, Process32FirstW, Process32NextW, TH32CS_SNAPPROCESS,
};
use windows_sys::core::{GUID, HRESULT};

/// No program listens on `port`, on any address, and Windows does not reserve it.
pub fn is_free(port: u16) -> bool {
    table(AF_INET)
        .into_iter()
        .chain(table(AF_INET6))
        .all(|(taken, _)| taken != port)
        && can_bind(port)
}

/// Windows lets a program take `port`: it is not in a range kept for Hyper-V, for example.
///
/// Never listens, unlike `TcpListener::bind`: the Windows firewall would ask the user about
/// this program, and keep a rule for it.
fn can_bind(port: u16) -> bool {
    let address = SOCKADDR_IN {
        sin_family: AF_INET,
        sin_port: port.to_be(),
        ..Default::default() // every address
    };
    // SAFETY: the address has the length said; the socket and the library are released
    // before leaving.
    unsafe {
        let mut data = WSADATA::default();
        if WSAStartup(0x0202, &raw mut data) != 0 {
            return true;
        }
        let socket = socket(i32::from(AF_INET), SOCK_STREAM, IPPROTO_TCP);
        let mut free = true;
        if socket != INVALID_SOCKET {
            let length = size_of_val(&address) as i32;
            if bind(socket, (&raw const address).cast(), length) != 0 {
                free = !matches!(WSAGetLastError(), WSAEACCES | WSAEADDRINUSE);
            }
            closesocket(socket);
        }
        WSACleanup();
        free
    }
}

/// The next free port after `port`.
pub fn next_free(port: u16) -> Option<u16> {
    (port.checked_add(1)?..=port.saturating_add(200)).find(|p| is_free(*p))
}

/// The processes that listen on `port` (IPv4).
pub fn listeners(port: u16) -> Vec<u32> {
    table(AF_INET)
        .into_iter()
        .filter_map(|(taken, process)| (taken == port).then_some(process))
        .collect()
}

/// Every port something listens on, with the process.
fn table(family: ADDRESS_FAMILY) -> Vec<(u16, u32)> {
    let mut size = 0_u32;
    let mut buffer: Vec<u32> = Vec::new();
    // The table can grow between the question about its size and the copy.
    for _ in 0..5 {
        let place = if buffer.is_empty() {
            null_mut()
        } else {
            buffer.as_mut_ptr().cast()
        };
        // SAFETY: the buffer has the length said, in units the rows are aligned to.
        let status = unsafe {
            GetExtendedTcpTable(
                place,
                &raw mut size,
                0,
                u32::from(family),
                TCP_TABLE_OWNER_PID_LISTENER,
                0,
            )
        };
        if status == NO_ERROR && !buffer.is_empty() {
            break;
        }
        buffer = vec![0; size as usize / 4 + 64];
        size = (buffer.len() * 4) as u32;
    }
    // Length of a row, then where the local port and the process are in it.
    let (row, port, process) = if family == AF_INET6 {
        (size_of::<MIB_TCP6ROW_OWNER_PID>() / 4, 5, 13)
    } else {
        (size_of::<MIB_TCPROW_OWNER_PID>() / 4, 2, 5)
    };
    // A count, then the rows.
    let Some((count, rows)) = buffer.split_first() else {
        return Vec::new();
    };
    rows.chunks_exact(row)
        .take(*count as usize)
        .map(|row| (u16::from_be((row[port] & 0xffff) as u16), row[process]))
        .collect()
}

/// The process that started `process`.
///
/// Read from the list of processes: opening one that belongs to a service needs more than
/// the rights of an administrator.
pub fn parent(process: u32) -> Option<u32> {
    let mut entry = PROCESSENTRY32W {
        dwSize: size_of::<PROCESSENTRY32W>() as u32,
        ..Default::default()
    };
    // SAFETY: the structure has its size; the handle is closed before leaving.
    unsafe {
        let list = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
        if list == INVALID_HANDLE_VALUE {
            return None;
        }
        let mut more = Process32FirstW(list, &raw mut entry);
        while more != 0 && entry.th32ProcessID != process {
            more = Process32NextW(list, &raw mut entry);
        }
        CloseHandle(list);
        (more != 0).then_some(entry.th32ParentProcessID)
    }
}

/// Windows takes every network this computer is on for a public one. The firewall rule of
/// Meshloom is for private ones, so no other device reaches it there.
///
/// False when nothing is known, and without any network: there is then nothing to say.
pub fn on_public_network() -> bool {
    // Finds the way out, and sends nothing: that is what `connect` does with UDP. The
    // address is one kept for documentation.
    let connected = UdpSocket::bind((Ipv4Addr::UNSPECIFIED, 0))
        .is_ok_and(|socket| socket.connect((Ipv4Addr::new(192, 0, 2, 1), 9)).is_ok());
    // A thread of its own: COM must be set up and released in the same one.
    connected
        && std::thread::spawn(active_profiles)
            .join()
            .ok()
            .flatten()
            .is_some_and(|profiles| profiles & (PRIVATE | PUBLIC) == PUBLIC)
}

/// `NET_FW_PROFILE2_PRIVATE` and `NET_FW_PROFILE2_PUBLIC`.
const PRIVATE: i32 = 2;
const PUBLIC: i32 = 4;

/// The firewall profiles in use, asked from the firewall itself.
fn active_profiles() -> Option<i32> {
    // `netfw.h`. This crate uses `windows-sys`, which has no COM interface, and needs one
    // method of one of them.
    const NET_FW_POLICY2: GUID = GUID::from_u128(0xe2b3c97f_6ae1_41ac_817a_f6f92166d7dd);
    const I_NET_FW_POLICY2: GUID = GUID::from_u128(0x98325047_c671_4174_8d81_defcd3f03186);
    type Unknown = *mut *const Methods;
    #[repr(C)]
    struct Methods {
        query_interface: *const c_void,
        add_ref: *const c_void,
        release: unsafe extern "system" fn(Unknown) -> u32,
        /// `IDispatch`.
        dispatch: [*const c_void; 4],
        current_profile_types: unsafe extern "system" fn(Unknown, *mut i32) -> HRESULT,
    }
    // SAFETY: the interface has the methods above, in this order, for ever: that is the rule
    // of COM. The object is released before COM is.
    unsafe {
        if CoInitializeEx(null(), COINIT_MULTITHREADED as u32) < 0 {
            return None;
        }
        let mut policy: Unknown = null_mut();
        let mut profiles = 0;
        let mut status = CoCreateInstance(
            &NET_FW_POLICY2,
            null_mut(),
            CLSCTX_INPROC_SERVER,
            &I_NET_FW_POLICY2,
            (&raw mut policy).cast(),
        );
        if status >= 0 && !policy.is_null() {
            status = ((**policy).current_profile_types)(policy, &raw mut profiles);
            ((**policy).release)(policy);
        }
        CoUninitialize();
        (status >= 0).then_some(profiles)
    }
}

#[cfg(test)]
mod tests {
    use std::net::{Ipv4Addr, Ipv6Addr, TcpListener};

    use super::*;

    #[test]
    fn finds_this_program_behind_its_port() {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        assert!(!is_free(port));
        assert_eq!(listeners(port), [std::process::id()]);
        drop(listener);
        assert!(listeners(port).is_empty());
        assert!(is_free(port));
        assert!(next_free(port).unwrap() > port);
    }

    #[test]
    fn a_port_taken_on_ipv6_only_is_not_free() {
        let listener = TcpListener::bind((Ipv6Addr::LOCALHOST, 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        assert!(can_bind(port));
        assert!(!is_free(port));
        assert!(table(AF_INET6).contains(&(port, std::process::id())));
    }

    #[test]
    fn knows_the_firewall_profiles_in_use() {
        // Domain, private or public, whatever the computer: at least one, and no other bit.
        let profiles = active_profiles().unwrap();
        assert!(profiles & 7 != 0 && profiles & !7 == 0, "{profiles:#x}");
        on_public_network();
    }

    #[test]
    fn finds_who_started_a_process() {
        let mut child =
            std::process::Command::new(super::super::system_dir().unwrap().join("cmd.exe"))
                .stdin(std::process::Stdio::piped())
                .stdout(std::process::Stdio::null())
                .spawn()
                .unwrap();
        assert_eq!(parent(child.id()), Some(std::process::id()));
        drop(child.stdin.take());
        child.wait().unwrap();
        assert_eq!(parent(u32::MAX), None);
    }
}
