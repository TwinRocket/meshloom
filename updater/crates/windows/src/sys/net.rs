//! Ports: is one free, and which process listens on it.

use std::io::ErrorKind;
use std::net::{IpAddr, Ipv4Addr, Ipv6Addr, TcpListener};

use windows_sys::Win32::Foundation::{CloseHandle, INVALID_HANDLE_VALUE, NO_ERROR};
use windows_sys::Win32::NetworkManagement::IpHelper::{
    GetExtendedTcpTable, MIB_TCPROW_OWNER_PID, TCP_TABLE_OWNER_PID_LISTENER,
};
use windows_sys::Win32::Networking::WinSock::AF_INET;
use windows_sys::Win32::System::Diagnostics::ToolHelp::{
    CreateToolhelp32Snapshot, PROCESSENTRY32W, Process32FirstW, Process32NextW, TH32CS_SNAPPROCESS,
};

/// No program listens on `port`, on any address, and Windows does not reserve it.
pub fn is_free(port: u16) -> bool {
    let places: [IpAddr; 3] = [
        Ipv4Addr::UNSPECIFIED.into(),
        Ipv4Addr::LOCALHOST.into(),
        Ipv6Addr::LOCALHOST.into(),
    ];
    !places.into_iter().any(|ip| {
        TcpListener::bind((ip, port))
            .is_err_and(|e| matches!(e.kind(), ErrorKind::AddrInUse | ErrorKind::PermissionDenied))
    })
}

/// The next free port after `port`.
pub fn next_free(port: u16) -> Option<u16> {
    (port.checked_add(1)?..=port.saturating_add(200)).find(|p| is_free(*p))
}

/// The processes that listen on `port` (IPv4).
pub fn listeners(port: u16) -> Vec<u32> {
    let mut size = 0_u32;
    let mut buffer: Vec<u32> = Vec::new();
    // The table can grow between the question about its size and the copy.
    for _ in 0..5 {
        // SAFETY: the buffer has the length said, in units the rows are aligned to.
        let status = unsafe {
            GetExtendedTcpTable(
                buffer.as_mut_ptr().cast(),
                &raw mut size,
                0,
                u32::from(AF_INET),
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
    // A count, then the rows.
    let Some((count, rows)) = buffer.split_first() else {
        return Vec::new();
    };
    const ROW: usize = size_of::<MIB_TCPROW_OWNER_PID>() / 4;
    rows.as_chunks::<ROW>()
        .0
        .iter()
        .take(*count as usize)
        .filter_map(|row| {
            // dwState, dwLocalAddr, dwLocalPort, dwRemoteAddr, dwRemotePort, dwOwningPid
            let local = u16::from_be((row[2] & 0xffff) as u16);
            (local == port).then_some(row[5])
        })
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn finds_this_program_behind_its_port() {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        assert!(!is_free(port));
        assert_eq!(listeners(port), [std::process::id()]);
        drop(listener);
        assert!(listeners(port).is_empty());
        assert!(next_free(port).unwrap() > port);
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
