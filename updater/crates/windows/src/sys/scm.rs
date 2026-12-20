//! The service manager: creates, changes, starts and stops services.

use std::path::PathBuf;
use std::ptr::{null, null_mut};
use std::time::{Duration, Instant};

use meshloom_update_core::{Error, Result};
use windows_sys::Win32::Foundation::{
    ERROR_SERVICE_ALREADY_RUNNING, ERROR_SERVICE_DOES_NOT_EXIST, ERROR_SERVICE_MARKED_FOR_DELETE,
    ERROR_SERVICE_NOT_ACTIVE, ERROR_SERVICE_SPECIFIC_ERROR, GetLastError, NO_ERROR,
};
use windows_sys::Win32::Security::DACL_SECURITY_INFORMATION;
use windows_sys::Win32::System::Services::{
    ChangeServiceConfig2W, ChangeServiceConfigW, CloseServiceHandle, ControlService,
    CreateServiceW, DeleteService, OpenSCManagerW, OpenServiceW, QUERY_SERVICE_CONFIGW,
    QueryServiceConfigW, QueryServiceStatus, QueryServiceStatusEx, SC_ACTION, SC_ACTION_RESTART,
    SC_HANDLE, SC_MANAGER_CONNECT, SC_MANAGER_CREATE_SERVICE, SC_STATUS_PROCESS_INFO,
    SERVICE_ALL_ACCESS, SERVICE_AUTO_START, SERVICE_CONFIG, SERVICE_CONFIG_DESCRIPTION,
    SERVICE_CONFIG_FAILURE_ACTIONS, SERVICE_CONFIG_FAILURE_ACTIONS_FLAG,
    SERVICE_CONFIG_PRESHUTDOWN_INFO, SERVICE_CONFIG_REQUIRED_PRIVILEGES_INFO,
    SERVICE_CONFIG_SERVICE_SID_INFO, SERVICE_CONTROL_STOP, SERVICE_DEMAND_START,
    SERVICE_DESCRIPTIONW, SERVICE_ERROR_NORMAL, SERVICE_FAILURE_ACTIONS_FLAG,
    SERVICE_FAILURE_ACTIONSW, SERVICE_PRESHUTDOWN_INFO, SERVICE_REQUIRED_PRIVILEGES_INFOW,
    SERVICE_SID_INFO, SERVICE_SID_TYPE_UNRESTRICTED, SERVICE_START, SERVICE_STATUS,
    SERVICE_STATUS_PROCESS, SERVICE_STOPPED, SERVICE_WIN32_OWN_PROCESS, SetServiceObjectSecurity,
    StartServiceW,
};

use super::security::Descriptor;
use super::{last_error, program_of, read_wide, wide, win32_error};

/// Starts a service with no other right on it, as the Meshloom account.
pub fn start_only(name: &str) -> Result<()> {
    let manager = manager(SC_MANAGER_CONNECT)?;
    // SAFETY: a live handle and a string with its final zero.
    let handle = unsafe { OpenServiceW(manager.0, wide(name).as_ptr(), SERVICE_START) };
    if handle.is_null() {
        return Err(last_error(format_args!(
            "could not open the {name} service"
        )));
    }
    Service {
        name: name.into(),
        handle: Handle(handle),
    }
    .start()
}

struct Handle(SC_HANDLE);

impl Drop for Handle {
    fn drop(&mut self) {
        // SAFETY: opened by this module, closed once.
        unsafe { CloseServiceHandle(self.0) };
    }
}

pub struct Definition<'a> {
    pub name: &'a str,
    pub title: &'a str,
    pub description: &'a str,
    pub command: &'a str,
    /// `None` for the system account.
    pub account: Option<&'a str>,
    pub starts_with_windows: bool,
}

pub struct Service {
    name: String,
    handle: Handle,
}

fn manager(access: u32) -> Result<Handle> {
    // SAFETY: the local service manager, default database.
    let handle = unsafe { OpenSCManagerW(null(), null(), access) };
    if handle.is_null() {
        return Err(last_error("could not open the service manager"));
    }
    Ok(Handle(handle))
}

impl Service {
    /// `None` when there is no such service.
    pub fn open(name: &str) -> Result<Option<Self>> {
        let manager = manager(SC_MANAGER_CONNECT)?;
        // SAFETY: a live handle and a string with its final zero.
        let handle = unsafe { OpenServiceW(manager.0, wide(name).as_ptr(), SERVICE_ALL_ACCESS) };
        if !handle.is_null() {
            return Ok(Some(Self {
                name: name.into(),
                handle: Handle(handle),
            }));
        }
        // SAFETY: reads the error of the call above.
        match unsafe { GetLastError() } {
            ERROR_SERVICE_DOES_NOT_EXIST | ERROR_SERVICE_MARKED_FOR_DELETE => Ok(None),
            _ => Err(last_error(format_args!(
                "could not open the {name} service"
            ))),
        }
    }

    /// Creates the service, or gives an existing one this definition.
    pub fn ensure(definition: &Definition) -> Result<Self> {
        let Definition { name, .. } = *definition;
        let command = wide(definition.command);
        let title = wide(definition.title);
        let account = wide(definition.account.unwrap_or("LocalSystem"));
        let start = if definition.starts_with_windows {
            SERVICE_AUTO_START
        } else {
            SERVICE_DEMAND_START
        };
        let service = match Self::open(name)? {
            Some(service) => {
                // SAFETY: a live handle and strings with their final zero.
                let done = unsafe {
                    ChangeServiceConfigW(
                        service.handle.0,
                        SERVICE_WIN32_OWN_PROCESS,
                        start,
                        SERVICE_ERROR_NORMAL,
                        command.as_ptr(),
                        null(),
                        null_mut(),
                        null(),
                        account.as_ptr(),
                        null(),
                        title.as_ptr(),
                    )
                };
                if done == 0 {
                    return Err(last_error(format_args!(
                        "could not change the {name} service"
                    )));
                }
                service
            }
            None => {
                let manager = manager(SC_MANAGER_CONNECT | SC_MANAGER_CREATE_SERVICE)?;
                // SAFETY: a live handle and strings with their final zero.
                let handle = unsafe {
                    CreateServiceW(
                        manager.0,
                        wide(name).as_ptr(),
                        title.as_ptr(),
                        SERVICE_ALL_ACCESS,
                        SERVICE_WIN32_OWN_PROCESS,
                        start,
                        SERVICE_ERROR_NORMAL,
                        command.as_ptr(),
                        null(),
                        null_mut(),
                        null(),
                        account.as_ptr(),
                        null(),
                    )
                };
                if handle.is_null() {
                    return Err(last_error(format_args!(
                        "could not create the {name} service"
                    )));
                }
                Self {
                    name: name.into(),
                    handle: Handle(handle),
                }
            }
        };
        let mut text = wide(definition.description);
        let description = SERVICE_DESCRIPTIONW {
            lpDescription: text.as_mut_ptr(),
        };
        service.configure(SERVICE_CONFIG_DESCRIPTION, &description)?;
        Ok(service)
    }

    /// `info` is the structure that goes with `level`.
    fn configure<T>(&self, level: SERVICE_CONFIG, info: &T) -> Result<()> {
        // SAFETY: the callers below pair each level with its structure.
        let done =
            unsafe { ChangeServiceConfig2W(self.handle.0, level, std::ptr::from_ref(info).cast()) };
        if done == 0 {
            return Err(last_error(format_args!(
                "could not configure the {} service",
                self.name
            )));
        }
        Ok(())
    }

    /// The process carries the identity of the service, which the folder rights name, and no
    /// privilege but the one every process has. A service account otherwise gets the right
    /// to impersonate its clients, a classic way up to the system account.
    pub fn confine(&self) -> Result<()> {
        let identity = SERVICE_SID_INFO {
            dwServiceSidType: SERVICE_SID_TYPE_UNRESTRICTED,
        };
        self.configure(SERVICE_CONFIG_SERVICE_SID_INFO, &identity)?;
        // A list of strings, with one more final zero.
        let mut privileges = wide("SeChangeNotifyPrivilege");
        privileges.push(0);
        let privileges = SERVICE_REQUIRED_PRIVILEGES_INFOW {
            pmszRequiredPrivileges: privileges.as_mut_ptr(),
        };
        self.configure(SERVICE_CONFIG_REQUIRED_PRIVILEGES_INFO, &privileges)
    }

    /// Started again after a crash: at once, then less and less often, for ever.
    pub fn restart_on_failure(&self) -> Result<()> {
        let mut actions = [5_000, 30_000, 120_000].map(|delay| SC_ACTION {
            Type: SC_ACTION_RESTART,
            Delay: delay,
        });
        let failure = SERVICE_FAILURE_ACTIONSW {
            // A day without a crash starts the count again.
            dwResetPeriod: 24 * 3600,
            lpRebootMsg: null_mut(),
            lpCommand: null_mut(),
            cActions: actions.len() as u32,
            lpsaActions: actions.as_mut_ptr(),
        };
        self.configure(SERVICE_CONFIG_FAILURE_ACTIONS, &failure)?;
        // Also when the host reports an error instead of dying.
        let flag = SERVICE_FAILURE_ACTIONS_FLAG {
            fFailureActionsOnNonCrashFailures: 1,
        };
        self.configure(SERVICE_CONFIG_FAILURE_ACTIONS_FLAG, &flag)
    }

    /// Time to close the database when the computer is turned off.
    pub fn allow_time_at_shutdown(&self, time: Duration) -> Result<()> {
        let info = SERVICE_PRESHUTDOWN_INFO {
            dwPreshutdownTimeout: u32::try_from(time.as_millis()).unwrap_or(u32::MAX),
        };
        self.configure(SERVICE_CONFIG_PRESHUTDOWN_INFO, &info)
    }

    pub fn set_rights(&self, sddl: &str) -> Result<()> {
        let descriptor = Descriptor::new(sddl)?;
        // SAFETY: a live handle and a valid descriptor.
        let done = unsafe {
            SetServiceObjectSecurity(
                self.handle.0,
                DACL_SECURITY_INFORMATION,
                descriptor.as_ptr(),
            )
        };
        if done == 0 {
            return Err(last_error(format_args!(
                "could not protect the {} service",
                self.name
            )));
        }
        Ok(())
    }

    /// The program it runs.
    pub fn program(&self) -> Result<Option<PathBuf>> {
        // The documented maximum, aligned as the structure needs.
        let mut buffer = vec![0_u64; 1024];
        let config: *mut QUERY_SERVICE_CONFIGW = buffer.as_mut_ptr().cast();
        let mut needed = 0;
        // SAFETY: the buffer has the length said; the string inside points into it.
        let command = unsafe {
            if QueryServiceConfigW(self.handle.0, config, 8 * 1024, &raw mut needed) == 0 {
                return Err(last_error(format_args!(
                    "could not read the {} service",
                    self.name
                )));
            }
            read_wide((*config).lpBinaryPathName)
        };
        Ok(program_of(&command))
    }

    /// Its process, `None` when it does not run.
    pub fn process(&self) -> Result<Option<u32>> {
        let mut status = SERVICE_STATUS_PROCESS::default();
        let mut needed = 0;
        // SAFETY: a live handle and a place for the result, with its length.
        let done = unsafe {
            QueryServiceStatusEx(
                self.handle.0,
                SC_STATUS_PROCESS_INFO,
                (&raw mut status).cast(),
                size_of_val(&status) as u32,
                &raw mut needed,
            )
        };
        if done == 0 {
            return Err(last_error(format_args!(
                "could not query the {} service",
                self.name
            )));
        }
        Ok((status.dwProcessId != 0).then_some(status.dwProcessId))
    }

    /// Waits for it to end, and returns the number it ended with: 0 when all went well.
    pub fn result(&self, limit: Duration) -> Result<u32> {
        let start = Instant::now();
        loop {
            let status = self.status()?;
            if status.dwCurrentState == SERVICE_STOPPED {
                return match status.dwWin32ExitCode {
                    NO_ERROR => Ok(0),
                    ERROR_SERVICE_SPECIFIC_ERROR => Ok(status.dwServiceSpecificExitCode),
                    code => {
                        let what = format!("the {} service failed", self.name);
                        Err(win32_error(what, code))
                    }
                };
            }
            if start.elapsed() > limit {
                return Err(Error::other(format!(
                    "the {} service does not end",
                    self.name
                )));
            }
            std::thread::sleep(Duration::from_millis(200));
        }
    }

    pub fn is_stopped(&self) -> Result<bool> {
        Ok(self.status()?.dwCurrentState == SERVICE_STOPPED)
    }

    fn status(&self) -> Result<SERVICE_STATUS> {
        let mut status = SERVICE_STATUS::default();
        // SAFETY: a live handle and a place for the result.
        if unsafe { QueryServiceStatus(self.handle.0, &raw mut status) } == 0 {
            return Err(last_error(format_args!(
                "could not query the {} service",
                self.name
            )));
        }
        Ok(status)
    }

    /// Returns once it is stopped.
    pub fn stop(&self, limit: Duration) -> Result<()> {
        let start = Instant::now();
        while !self.is_stopped()? {
            if start.elapsed() > limit {
                return Err(Error::other(format!(
                    "the {} service does not stop",
                    self.name
                )));
            }
            let mut status = SERVICE_STATUS::default();
            // Refused while it starts or already stops: asked again at the next turn.
            // SAFETY: a live handle and a place for the result.
            unsafe { ControlService(self.handle.0, SERVICE_CONTROL_STOP, &raw mut status) };
            std::thread::sleep(Duration::from_millis(500));
        }
        Ok(())
    }

    pub fn start(&self) -> Result<()> {
        // SAFETY: a live handle, no arguments.
        if unsafe { StartServiceW(self.handle.0, 0, null()) } == 0 {
            // SAFETY: reads the error of the call above.
            if unsafe { GetLastError() } != ERROR_SERVICE_ALREADY_RUNNING {
                return Err(last_error(format_args!(
                    "could not start the {} service",
                    self.name
                )));
            }
        }
        Ok(())
    }

    /// Stops and removes it.
    pub fn delete(self) -> Result<()> {
        self.stop(Duration::from_secs(90))?;
        // SAFETY: a live handle.
        if unsafe { DeleteService(self.handle.0) } == 0 {
            // SAFETY: reads the error of the call above.
            let error = unsafe { GetLastError() };
            if error != ERROR_SERVICE_MARKED_FOR_DELETE && error != ERROR_SERVICE_NOT_ACTIVE {
                return Err(last_error(format_args!(
                    "could not remove the {} service",
                    self.name
                )));
            }
        }
        Ok(())
    }
}
