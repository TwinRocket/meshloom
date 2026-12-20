//! The other side of the service manager: being a service.

use std::ffi::c_void;
use std::ptr::null_mut;
use std::sync::atomic::{AtomicPtr, AtomicU32, Ordering};
use std::sync::{Condvar, Mutex, OnceLock, PoisonError};
use std::time::Duration;

use meshloom_update_core::Result;
use windows_sys::Win32::Foundation::{
    ERROR_CALL_NOT_IMPLEMENTED, ERROR_SERVICE_SPECIFIC_ERROR, NO_ERROR,
};
use windows_sys::Win32::System::Services::{
    RegisterServiceCtrlHandlerExW, SERVICE_ACCEPT_PRESHUTDOWN, SERVICE_ACCEPT_STOP,
    SERVICE_CONTROL_INTERROGATE, SERVICE_CONTROL_PRESHUTDOWN, SERVICE_CONTROL_STOP,
    SERVICE_RUNNING, SERVICE_STATUS, SERVICE_STATUS_CURRENT_STATE, SERVICE_STOP_PENDING,
    SERVICE_STOPPED, SERVICE_TABLE_ENTRYW, SERVICE_WIN32_OWN_PROCESS, SetServiceStatus,
    StartServiceCtrlDispatcherW,
};
use windows_sys::core::PWSTR;

use super::{last_error, wide};

/// How long the service manager may wait between two signs of life while stopping.
const STOP_HINT_MS: u32 = 40_000;

/// What the service does. An error makes the service manager see a failure, with this number,
/// which is not zero.
pub type Body = fn(&Running) -> std::result::Result<(), u32>;

/// The running service, as its body sees it.
pub struct Running {
    handle: AtomicPtr<c_void>,
    can_stop: bool,
    stop: Mutex<bool>,
    stopping: Condvar,
    checkpoint: AtomicU32,
    body: Body,
}

static SERVICE: OnceLock<Running> = OnceLock::new();

/// Runs `body` as a service and returns when it has ended. Fails when the program was not
/// started by the service manager. With `can_stop` false, only the end of the system
/// interrupts it.
pub fn run(can_stop: bool, body: Body) -> Result<()> {
    SERVICE.get_or_init(|| Running {
        handle: AtomicPtr::new(null_mut()),
        can_stop,
        stop: Mutex::new(false),
        stopping: Condvar::new(),
        checkpoint: AtomicU32::new(0),
        body,
    });
    // The name is ignored for a process with one service.
    let mut name = wide("");
    let table = [
        SERVICE_TABLE_ENTRYW {
            lpServiceName: name.as_mut_ptr(),
            lpServiceProc: Some(main),
        },
        SERVICE_TABLE_ENTRYW::default(),
    ];
    // SAFETY: the table ends with an empty entry and lives through the call.
    if unsafe { StartServiceCtrlDispatcherW(table.as_ptr()) } == 0 {
        return Err(last_error("not started by the service manager"));
    }
    Ok(())
}

/// `_count` and `_arguments` are what the program that started the service chose to pass.
/// That program may be the unprivileged app: they are never read.
unsafe extern "system" fn main(_count: u32, _arguments: *mut PWSTR) {
    let Some(service) = SERVICE.get() else {
        return;
    };
    let name = wide("");
    // SAFETY: the handler has the expected signature and uses no context.
    let handle = unsafe { RegisterServiceCtrlHandlerExW(name.as_ptr(), Some(control), null_mut()) };
    if handle.is_null() {
        return;
    }
    service.handle.store(handle, Ordering::SeqCst);
    service.report(SERVICE_RUNNING, 0);
    let failure = (service.body)(service).err().unwrap_or(0);
    service.report(SERVICE_STOPPED, failure);
}

unsafe extern "system" fn control(
    code: u32,
    _kind: u32,
    _data: *mut c_void,
    _context: *mut c_void,
) -> u32 {
    let Some(service) = SERVICE.get() else {
        return ERROR_CALL_NOT_IMPLEMENTED;
    };
    match code {
        // "Preshutdown" comes before the shutdown, which leaves a service five seconds.
        SERVICE_CONTROL_STOP | SERVICE_CONTROL_PRESHUTDOWN if service.can_stop => {
            service.still_stopping();
            *service.stop.lock().unwrap_or_else(PoisonError::into_inner) = true;
            service.stopping.notify_all();
            NO_ERROR
        }
        SERVICE_CONTROL_INTERROGATE => NO_ERROR,
        _ => ERROR_CALL_NOT_IMPLEMENTED,
    }
}

impl Running {
    /// Waits up to `time`, and tells whether the service must stop.
    pub fn must_stop_within(&self, time: Duration) -> bool {
        let stop = self.stop.lock().unwrap_or_else(PoisonError::into_inner);
        let (stop, _) = self
            .stopping
            .wait_timeout_while(stop, time, |stop| !*stop)
            .unwrap_or_else(PoisonError::into_inner);
        *stop
    }

    /// Tells the service manager that the stop goes on.
    pub fn still_stopping(&self) {
        self.report(SERVICE_STOP_PENDING, 0);
    }

    fn report(&self, state: SERVICE_STATUS_CURRENT_STATE, failure: u32) {
        let pending = state == SERVICE_STOP_PENDING;
        let accepts = state == SERVICE_RUNNING && self.can_stop;
        let status = SERVICE_STATUS {
            dwServiceType: SERVICE_WIN32_OWN_PROCESS,
            dwCurrentState: state,
            dwControlsAccepted: if accepts {
                SERVICE_ACCEPT_STOP | SERVICE_ACCEPT_PRESHUTDOWN
            } else {
                0
            },
            dwWin32ExitCode: if failure != 0 {
                ERROR_SERVICE_SPECIFIC_ERROR
            } else {
                NO_ERROR
            },
            dwServiceSpecificExitCode: failure,
            dwCheckPoint: if pending {
                self.checkpoint.fetch_add(1, Ordering::SeqCst) + 1
            } else {
                0
            },
            dwWaitHint: if pending { STOP_HINT_MS } else { 0 },
        };
        // SAFETY: the handle Windows gave to this service, and a whole structure.
        unsafe { SetServiceStatus(self.handle.load(Ordering::SeqCst), &raw const status) };
    }
}
