//! The power plans of Windows, for `screen.rs`. Machine-wide: the installer runs as an
//! administrator.

use std::ptr::null_mut;

use meshloom_update_core::Result;
use windows_sys::Win32::Foundation::{ERROR_SUCCESS, LocalFree};
use windows_sys::Win32::System::Power::{
    PowerGetActiveScheme, PowerReadACValueIndex, PowerSetActiveScheme, PowerWriteACValueIndex,
};
use windows_sys::Win32::System::SystemServices::{
    GUID_VIDEO_POWERDOWN_TIMEOUT, GUID_VIDEO_SUBGROUP,
};
use windows_sys::core::GUID;

use super::win32_error;
use crate::screen::Plan;

static VIDEO: GUID = GUID_VIDEO_SUBGROUP;
static TIMEOUT: GUID = GUID_VIDEO_POWERDOWN_TIMEOUT;

pub struct PowerPlans;

impl Plan for PowerPlans {
    fn active(&self) -> Result<u128> {
        let mut found: *mut GUID = null_mut();
        // SAFETY: a place for the pointer Windows allocates; freed below.
        let code = unsafe { PowerGetActiveScheme(null_mut(), &raw mut found) };
        if code != ERROR_SUCCESS || found.is_null() {
            return Err(win32_error("could not read the active power plan", code));
        }
        // SAFETY: Windows has just written a GUID there, allocated with `LocalAlloc`.
        let plan = unsafe {
            let plan = to_u128(&*found);
            LocalFree(found.cast());
            plan
        };
        Ok(plan)
    }

    fn display_timeout(&self, plan: u128) -> Result<u32> {
        let plan = GUID::from_u128(plan);
        let mut seconds = 0_u32;
        // SAFETY: GUIDs that outlive the call and a place for the result.
        let code = unsafe {
            PowerReadACValueIndex(
                null_mut(),
                &raw const plan,
                &raw const VIDEO,
                &raw const TIMEOUT,
                &raw mut seconds,
            )
        };
        if code != ERROR_SUCCESS {
            return Err(win32_error("could not read the display timeout", code));
        }
        Ok(seconds)
    }

    fn set_display_timeout(&self, plan: u128, seconds: u32) -> Result<()> {
        let is_active = self.active().is_ok_and(|active| active == plan);
        let plan = GUID::from_u128(plan);
        // SAFETY: GUIDs that outlive the calls.
        let code = unsafe {
            let code = PowerWriteACValueIndex(
                null_mut(),
                &raw const plan,
                &raw const VIDEO,
                &raw const TIMEOUT,
                seconds,
            );
            // A plan is read when it becomes active: this is how a change takes effect now.
            if code == ERROR_SUCCESS && is_active {
                PowerSetActiveScheme(null_mut(), &raw const plan)
            } else {
                code
            }
        };
        if code != ERROR_SUCCESS {
            return Err(win32_error("could not change the display timeout", code));
        }
        Ok(())
    }
}

fn to_u128(guid: &GUID) -> u128 {
    (u128::from(guid.data1) << 96)
        | (u128::from(guid.data2) << 80)
        | (u128::from(guid.data3) << 64)
        | u128::from(u64::from_be_bytes(guid.data4))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Reads only: the tests must not change the power plan of the computer they run on.
    #[test]
    fn guids_go_both_ways_and_the_active_plan_reads() {
        let balanced = 0x381b_4222_f694_41f0_9685_ff5b_b260_df2e;
        assert_eq!(to_u128(&GUID::from_u128(balanced)), balanced);
        if let Ok(active) = PowerPlans.active() {
            PowerPlans.display_timeout(active).unwrap();
        }
    }
}
