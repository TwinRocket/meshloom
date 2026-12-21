//! The installer's program: one window with one button, or no window with `--silent`.
//!
//! Plain Win32 controls: a few kilobytes, the look and the keyboard of every dialog box,
//! and screen readers know them. The work runs in a thread that only posts messages.

use std::ffi::c_void;
use std::os::windows::process::CommandExt;
use std::process::Command;
use std::ptr::{null, null_mut};
use std::sync::atomic::{AtomicPtr, AtomicU16, Ordering};
use std::sync::{Mutex, OnceLock, PoisonError};
use std::thread;

use meshloom_update_core::trust::IS_TEST_BUILD;
use meshloom_update_core::{Error, Result, Version};
use windows_sys::Win32::Foundation::{HWND, LPARAM, LRESULT, WPARAM};
use windows_sys::Win32::Globalization::GetUserDefaultUILanguage;
use windows_sys::Win32::Graphics::Gdi::{COLOR_3DFACE, CreateFontIndirectW, HBRUSH, UpdateWindow};
use windows_sys::Win32::System::Console::{ATTACH_PARENT_PROCESS, AttachConsole};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::System::SystemServices::SS_NOPREFIX;
use windows_sys::Win32::UI::Controls::{
    BST_CHECKED, BST_UNCHECKED, ICC_PROGRESS_CLASS, ICC_STANDARD_CLASSES, INITCOMMONCONTROLSEX,
    InitCommonControlsEx, PBM_SETPOS, PROGRESS_CLASSW, TASKDIALOG_BUTTON, TASKDIALOGCONFIG,
    TDCBF_CANCEL_BUTTON, TDF_ALLOW_DIALOG_CANCELLATION, TDF_SIZE_TO_CONTENT, TDN_CREATED,
    TaskDialogIndirect,
};
use windows_sys::Win32::UI::HiDpi::GetDpiForSystem;
use windows_sys::Win32::UI::Input::KeyboardAndMouse::{EnableWindow, SetFocus};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    BM_GETCHECK, BM_SETCHECK, BN_CLICKED, BS_AUTOCHECKBOX, BS_DEFPUSHBUTTON, CW_USEDEFAULT,
    CreateWindowExW, DefWindowProcW, DestroyWindow, DispatchMessageW, GetMessageW, HICON, ICON_BIG,
    ICON_SMALL, IDC_ARROW, IDCANCEL, IDYES, IsDialogMessageW, LoadCursorW, LoadIconW,
    MB_DEFBUTTON2, MB_ICONERROR, MB_ICONINFORMATION, MB_ICONQUESTION, MB_ICONWARNING, MB_OK,
    MB_YESNO, MESSAGEBOX_STYLE, MSG, MessageBoxW, NONCLIENTMETRICSW, PostMessageW, PostQuitMessage,
    RegisterClassW, SPI_GETNONCLIENTMETRICS, SW_SHOW, SendMessageW, SetWindowTextW, ShowWindow,
    SystemParametersInfoW, TranslateMessage, WM_APP, WM_CLOSE, WM_COMMAND, WM_DESTROY, WM_SETFONT,
    WM_SETICON, WNDCLASSW, WS_CAPTION, WS_CHILD, WS_MINIMIZEBOX, WS_OVERLAPPED, WS_SYSMENU,
    WS_TABSTOP, WS_VISIBLE,
};

use super::args::{Options, USAGE};
use super::install::{Progress, Setup};
use super::text::{Language, Step, Task};
use crate::engine::UNPACKED;
use crate::layout::Settings;
use crate::sys::machine::address;
use crate::sys::{last_error, net, system_dir, wide};

pub const DONE: i32 = 0;
pub const FAILED: i32 = 1;
pub const USAGE_ERROR: i32 = 2;
pub const PORT_IN_USE: i32 = 3;

/// Entry point of the program. Returns its exit code.
pub fn main(args: Vec<String>) -> i32 {
    let language = language();
    let options = match Options::parse(args) {
        Ok(options) => options,
        Err(why) => {
            say(&format!("{why}\n\n{USAGE}"));
            if !has_console() {
                message(null_mut(), &format!("{why}\n\n{USAGE}"), MB_ICONERROR);
            }
            return USAGE_ERROR;
        }
    };
    let setup = match Setup::new() {
        Ok(setup) => setup,
        Err(error) => return fail(&options, language, &error, None),
    };
    if options.uninstall {
        uninstall(&setup, &options, language)
    } else if options.silent {
        silent(&setup, &options)
    } else {
        match window(setup, options, language) {
            Ok(code) => code,
            Err(error) => {
                let text = language.failure(Task::Install, &error, None);
                message(null_mut(), &text, MB_ICONERROR);
                FAILED
            }
        }
    }
}

fn fail(options: &Options, language: Language, error: &Error, setup: Option<&Setup>) -> i32 {
    say(&error.message);
    if !options.silent {
        let task = if options.uninstall {
            Task::Uninstall
        } else {
            Task::Install
        };
        let text = failure(language, task, error, setup);
        message(null_mut(), &text, MB_ICONERROR);
    }
    FAILED
}

fn failure(language: Language, task: Task, error: &Error, setup: Option<&Setup>) -> String {
    let log = setup.map(Setup::log).filter(|log| log.is_file());
    language.failure(task, error, log.as_deref())
}

fn language() -> Language {
    const LANG_FRENCH: u16 = 0x0c;
    // SAFETY: no argument.
    if unsafe { GetUserDefaultUILanguage() } & 0x3ff == LANG_FRENCH {
        Language::French
    } else {
        Language::English
    }
}

fn has_console() -> bool {
    static FOUND: OnceLock<bool> = OnceLock::new();
    // SAFETY: a constant argument. Fails when the caller has no console.
    *FOUND.get_or_init(|| unsafe { AttachConsole(ATTACH_PARENT_PROCESS) } != 0)
}

/// Prints to the console the program was started from, if any.
fn say(text: &str) {
    if has_console() {
        eprintln!("{text}");
    }
}

/// The title names no task: the same boxes speak of installing and of uninstalling.
fn message(owner: HWND, text: &str, style: MESSAGEBOX_STYLE) -> i32 {
    let (text, title) = (wide(text), wide(format!("Meshloom{TEST}")));
    // SAFETY: strings with their final zero.
    unsafe { MessageBoxW(owner, text.as_ptr(), title.as_ptr(), style) }
}

const TEST: &str = if IS_TEST_BUILD { " - TEST BUILD" } else { "" };

// ── without a window ─────────────────────────────────────────────────────────

struct Quiet;

impl Progress for Quiet {
    fn step(&self, step: Step) {
        say(Language::English.step(step));
    }
    fn percent(&self, _: u8) {}
}

fn silent(setup: &Setup, options: &Options) -> i32 {
    let port = match setup.port(options) {
        (port, None) => port,
        (port, Some(free)) => {
            say(&format!("port {port} is in use; try --port {free}"));
            return PORT_IN_USE;
        }
    };
    let settings = setup.chosen(options, port);
    match setup.install(options.zip.as_deref(), settings, &Quiet) {
        Ok(version) => {
            say(&format!("Meshloom {version} is at {}", address(port)));
            if net::on_public_network() {
                say(Language::English.public_network());
            }
            DONE
        }
        Err(error) => fail(options, Language::English, &error, Some(setup)),
    }
}

fn uninstall(setup: &Setup, options: &Options, language: Language) -> i32 {
    let mut delete_data = options.delete_data;
    if !options.silent {
        if !delete_data {
            match ask_what_to_keep(language) {
                Ok(Some(delete)) => delete_data = delete,
                Ok(None) => return FAILED,
                Err(error) => return fail(options, language, &error, Some(setup)),
            }
        }
        let style = MB_YESNO | MB_DEFBUTTON2 | MB_ICONWARNING;
        if delete_data && message(null_mut(), language.confirm_delete(), style) != IDYES {
            return FAILED;
        }
    }
    match setup.uninstall(delete_data) {
        Ok(left) => {
            let (mut text, icon, code) = if left.is_empty() {
                (language.uninstalled().to_owned(), MB_ICONINFORMATION, DONE)
            } else {
                (language.left_behind(&left), MB_ICONWARNING, FAILED)
            };
            if !delete_data && setup.has_data() {
                text = format!("{text}\n\n{}", language.data_kept());
            }
            say(&text);
            if !options.silent {
                message(null_mut(), &text, MB_OK | icon);
            }
            code
        }
        Err(error) => fail(options, language, &error, Some(setup)),
    }
}

/// Asks whether to uninstall, and whether the data goes too. `None`: do not uninstall.
/// Keeping is what is chosen when the box opens, and Enter alone uninstalls nothing.
fn ask_what_to_keep(language: Language) -> Result<Option<bool>> {
    const UNINSTALL: i32 = 100;
    const KEEP: i32 = 200;
    const DELETE: i32 = 201;
    let title = wide(format!("Meshloom{TEST}"));
    let question = wide(language.uninstall_question());
    let (keep, delete) = (wide(language.keep_data()), wide(language.delete_data()));
    let uninstall = wide(language.uninstall());
    let buttons = [TASKDIALOG_BUTTON {
        nButtonID: UNINSTALL,
        pszButtonText: uninstall.as_ptr(),
    }];
    let choices = [
        TASKDIALOG_BUTTON {
            nButtonID: KEEP,
            pszButtonText: keep.as_ptr(),
        },
        TASKDIALOG_BUTTON {
            nButtonID: DELETE,
            pszButtonText: delete.as_ptr(),
        },
    ];
    let config = TASKDIALOGCONFIG {
        cbSize: size_of::<TASKDIALOGCONFIG>() as u32,
        dwFlags: TDF_ALLOW_DIALOG_CANCELLATION | TDF_SIZE_TO_CONTENT,
        dwCommonButtons: TDCBF_CANCEL_BUTTON,
        pszWindowTitle: title.as_ptr(),
        pszMainInstruction: question.as_ptr(),
        cButtons: buttons.len() as u32,
        pButtons: buttons.as_ptr(),
        nDefaultButton: IDCANCEL,
        cRadioButtons: choices.len() as u32,
        pRadioButtons: choices.as_ptr(),
        nDefaultRadioButton: KEEP,
        pfCallback: Some(give_icon),
        ..Default::default()
    };
    let (mut button, mut choice) = (0, 0);
    // SAFETY: the texts and the buttons outlive the call, and `give_icon` keeps nothing.
    let result = unsafe { TaskDialogIndirect(&config, &mut button, &mut choice, null_mut()) };
    if result < 0 {
        return Err(Error::other(format!(
            "could not ask what to keep ({result:#x})"
        )));
    }
    Ok((button == UNINSTALL).then_some(choice == DELETE))
}

/// Windows gives this box a general icon, in its title and in the taskbar.
unsafe extern "system" fn give_icon(
    window: HWND,
    notification: u32,
    _: WPARAM,
    _: LPARAM,
    _: isize,
) -> i32 {
    if notification.cast_signed() == TDN_CREATED {
        // SAFETY: the box exists, and Windows keeps a shared icon until the program ends.
        unsafe {
            let icon = our_icon();
            for size in [ICON_BIG, ICON_SMALL] {
                SendMessageW(window, WM_SETICON, size as usize, icon as isize);
            }
        }
    }
    0
}

/// The first resource of `build.rs`.
unsafe fn our_icon() -> HICON {
    // SAFETY: this program's own module, and a resource number.
    unsafe { LoadIconW(GetModuleHandleW(null()), std::ptr::without_provenance(1)) }
}

// ── the window ───────────────────────────────────────────────────────────────

const ID_INSTALL: usize = 1; // IDOK: what Enter presses
const ID_KEEP_AWAKE: usize = 10;
const ID_SCREEN_OFF: usize = 11;
const ON_STEP: u32 = WM_APP + 1;
const ON_PERCENT: u32 = WM_APP + 2;
const ON_END: u32 = WM_APP + 3;

#[derive(Clone, Copy, PartialEq, Eq)]
enum Phase {
    Ready,
    Working,
    Installed,
}

struct Window {
    setup: Setup,
    options: Options,
    language: Language,
    phase: Mutex<Phase>,
    port: AtomicU16,
    status: AtomicPtr<c_void>,
    keep_awake: AtomicPtr<c_void>,
    screen_off: AtomicPtr<c_void>,
    button: AtomicPtr<c_void>,
    bar: AtomicPtr<c_void>,
    /// Left by the working thread for `ON_END`.
    result: Mutex<Option<Result<Version>>>,
}

static WINDOW: OnceLock<Window> = OnceLock::new();

/// Posts to the window from the working thread.
struct Poster(AtomicPtr<c_void>);

impl Poster {
    fn post(&self, what: u32, value: usize) {
        // SAFETY: a window handle, or one that no longer exists: the call then fails.
        unsafe { PostMessageW(self.0.load(Ordering::SeqCst), what, value, 0) };
    }
}

impl Progress for Poster {
    fn step(&self, step: Step) {
        self.post(ON_STEP, step as usize);
    }
    fn percent(&self, percent: u8) {
        self.post(ON_PERCENT, percent.into());
    }
}

fn window(setup: Setup, options: Options, language: Language) -> Result<i32> {
    let settings = setup.chosen(&options, setup.settings().port);
    let state = WINDOW.get_or_init(|| Window {
        setup,
        options,
        language,
        phase: Mutex::new(Phase::Ready),
        port: AtomicU16::new(settings.port),
        status: AtomicPtr::default(),
        keep_awake: AtomicPtr::default(),
        screen_off: AtomicPtr::default(),
        button: AtomicPtr::default(),
        bar: AtomicPtr::default(),
        result: Mutex::new(None),
    });
    // SAFETY: plain calls of one thread. Strings end with a zero and outlive the calls that
    // read them; the class and the window belong to this thread.
    unsafe {
        let classes = INITCOMMONCONTROLSEX {
            dwSize: size_of::<INITCOMMONCONTROLSEX>() as u32,
            dwICC: ICC_PROGRESS_CLASS | ICC_STANDARD_CLASSES,
        };
        InitCommonControlsEx(&raw const classes);
        let instance = GetModuleHandleW(null());
        let class = wide("MeshloomSetup");
        RegisterClassW(&WNDCLASSW {
            lpfnWndProc: Some(on_message),
            hInstance: instance,
            hIcon: our_icon(),
            hCursor: LoadCursorW(null_mut(), IDC_ARROW),
            hbrBackground: (COLOR_3DFACE + 1) as usize as HBRUSH,
            lpszClassName: class.as_ptr(),
            ..Default::default()
        });
        let dpi = GetDpiForSystem().cast_signed();
        let px = |at_96: i32| at_96 * dpi / 96;
        let window = CreateWindowExW(
            0,
            class.as_ptr(),
            wide(format!("{}{TEST}", language.title())).as_ptr(),
            WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX,
            CW_USEDEFAULT,
            CW_USEDEFAULT,
            px(460),
            px(342),
            null_mut(),
            null_mut(),
            instance,
            null(),
        );
        if window.is_null() {
            return Err(last_error("could not open the window"));
        }
        let mut metrics = NONCLIENTMETRICSW {
            cbSize: size_of::<NONCLIENTMETRICSW>() as u32,
            ..Default::default()
        };
        SystemParametersInfoW(
            SPI_GETNONCLIENTMETRICS,
            metrics.cbSize,
            (&raw mut metrics).cast(),
            0,
        );
        let font = CreateFontIndirectW(&raw const metrics.lfMessageFont);
        let add = |class: *const u16, text: &str, style: u32, id: usize, place: [i32; 4]| {
            let [x, y, width, height] = place.map(px);
            let control = CreateWindowExW(
                0,
                class,
                wide(text).as_ptr(),
                WS_CHILD | WS_VISIBLE | style,
                x,
                y,
                width,
                height,
                window,
                id as *mut c_void,
                instance,
                null(),
            );
            SendMessageW(control, WM_SETFONT, font as usize, 1);
            control
        };
        let (label, button) = (wide("STATIC"), wide("BUTTON"));
        let check = WS_TABSTOP | BS_AUTOCHECKBOX as u32;
        let push = WS_TABSTOP | BS_DEFPUSHBUTTON as u32;
        // Without this style, a label takes `&` for the mark of a keyboard shortcut.
        let words = SS_NOPREFIX;
        add(
            label.as_ptr(),
            language.welcome(),
            words,
            0,
            [20, 18, 405, 54],
        );
        let keep = add(
            button.as_ptr(),
            language.keep_awake(),
            check,
            ID_KEEP_AWAKE,
            [20, 80, 405, 24],
        );
        // Under the first: it means something only when the computer stays awake.
        let screen = add(
            button.as_ptr(),
            language.screen_off(),
            check,
            ID_SCREEN_OFF,
            [40, 106, 385, 24],
        );
        set_checked(keep, settings.keep_awake);
        set_checked(screen, settings.screen_off);
        EnableWindow(screen, i32::from(settings.keep_awake));
        // Room for five lines: what to do on a public network.
        let status = add(label.as_ptr(), "", words, 0, [20, 144, 405, 78]);
        let bar = add(PROGRESS_CLASSW, "", 0, 0, [20, 228, 405, 14]);
        let install = add(
            button.as_ptr(),
            language.install(),
            push,
            ID_INSTALL,
            [275, 258, 150, 30],
        );
        state.keep_awake.store(keep, Ordering::SeqCst);
        state.screen_off.store(screen, Ordering::SeqCst);
        state.status.store(status, Ordering::SeqCst);
        state.bar.store(bar, Ordering::SeqCst);
        state.button.store(install, Ordering::SeqCst);

        state.show_advice();
        ShowWindow(window, SW_SHOW);
        UpdateWindow(window);
        SetFocus(install);
        let mut event = MSG::default();
        while GetMessageW(&raw mut event, null_mut(), 0, 0) > 0 {
            if IsDialogMessageW(window, &raw const event) == 0 {
                TranslateMessage(&raw const event);
                DispatchMessageW(&raw const event);
            }
        }
        Ok(event.wParam as i32)
    }
}

unsafe extern "system" fn on_message(
    window: HWND,
    what: u32,
    wide_value: WPARAM,
    long_value: LPARAM,
) -> LRESULT {
    if let Some(state) = WINDOW.get() {
        match what {
            WM_COMMAND if wide_value & 0xffff == ID_INSTALL => {
                state.pressed(window);
                return 0;
            }
            WM_COMMAND
                if wide_value & 0xffff == ID_KEEP_AWAKE
                    && (wide_value >> 16) as u32 == BN_CLICKED =>
            {
                state.enable_screen_off();
                return 0;
            }
            ON_STEP => {
                let steps = [
                    Step::Searching,
                    Step::Downloading,
                    Step::Unpacking,
                    Step::Starting,
                ];
                if let Some(step) = steps.into_iter().find(|s| *s as usize == wide_value) {
                    state.show(state.language.step(step));
                    let done = if step == Step::Starting { UNPACKED } else { 0 };
                    state.set_bar(done.into());
                }
                return 0;
            }
            ON_PERCENT => {
                state.set_bar(wide_value);
                return 0;
            }
            ON_END => {
                state.ended(window);
                return 0;
            }
            WM_CLOSE => {
                if state.phase() == Phase::Working {
                    let text = state.language.busy_closing();
                    message(window, text, MB_ICONINFORMATION);
                } else {
                    // SAFETY: this thread's window.
                    unsafe { DestroyWindow(window) };
                }
                return 0;
            }
            WM_DESTROY => {
                let done = state.phase() == Phase::Installed;
                // SAFETY: ends the loop of this thread.
                unsafe { PostQuitMessage(if done { DONE } else { FAILED }) };
                return 0;
            }
            _ => {}
        }
    }
    // SAFETY: the arguments as received.
    unsafe { DefWindowProcW(window, what, wide_value, long_value) }
}

impl Window {
    fn phase(&self) -> Phase {
        *self.phase.lock().unwrap_or_else(PoisonError::into_inner)
    }

    fn set_phase(&self, window: HWND, phase: Phase) {
        *self.phase.lock().unwrap_or_else(PoisonError::into_inner) = phase;
        let button = self.button.load(Ordering::SeqCst);
        let keep = self.keep_awake.load(Ordering::SeqCst);
        // SAFETY: controls of this thread's window.
        unsafe {
            EnableWindow(button, i32::from(phase != Phase::Working));
            EnableWindow(keep, i32::from(phase == Phase::Ready));
            EnableWindow(
                self.screen_off.load(Ordering::SeqCst),
                i32::from(phase == Phase::Ready && is_checked(keep)),
            );
            if phase == Phase::Installed {
                SetWindowTextW(button, wide(self.language.open()).as_ptr());
            }
            SetFocus(if phase == Phase::Working {
                window
            } else {
                button
            });
        }
    }

    fn enable_screen_off(&self) {
        let keep = is_checked(self.keep_awake.load(Ordering::SeqCst));
        // SAFETY: a control of this thread's window.
        unsafe { EnableWindow(self.screen_off.load(Ordering::SeqCst), i32::from(keep)) };
    }

    fn show(&self, text: &str) {
        // SAFETY: a control of this thread's window and a string with its final zero.
        unsafe { SetWindowTextW(self.status.load(Ordering::SeqCst), wide(text).as_ptr()) };
    }

    /// What to know before pressing the button: nothing, most of the time.
    fn show_advice(&self) {
        self.show(if net::on_public_network() {
            self.language.public_network()
        } else {
            ""
        });
    }

    fn set_bar(&self, percent: usize) {
        // SAFETY: a control of this thread's window.
        unsafe { SendMessageW(self.bar.load(Ordering::SeqCst), PBM_SETPOS, percent, 0) };
    }

    fn pressed(&'static self, window: HWND) {
        match self.phase() {
            Phase::Working => return,
            Phase::Installed => {
                open_browser(self.port.load(Ordering::SeqCst));
                // SAFETY: this thread's window.
                unsafe { DestroyWindow(window) };
                return;
            }
            Phase::Ready => {}
        }
        let port = match self.setup.port(&self.options) {
            (port, None) => port,
            (port, Some(free)) => {
                let question = self.language.port_in_use(port, free);
                let style = MB_YESNO | MB_ICONQUESTION;
                if message(window, &question, style) != IDYES {
                    return;
                }
                free
            }
        };
        self.port.store(port, Ordering::SeqCst);
        let settings = Settings {
            port,
            keep_awake: is_checked(self.keep_awake.load(Ordering::SeqCst)),
            // Kept as it is shown, for the next run, even when it does nothing.
            screen_off: is_checked(self.screen_off.load(Ordering::SeqCst)),
        };
        self.set_phase(window, Phase::Working);
        let poster = Poster(AtomicPtr::new(window));
        thread::spawn(move || {
            let install = || {
                self.setup
                    .install(self.options.zip.as_deref(), settings, &poster)
            };
            let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(install))
                .unwrap_or_else(|_| Err(Error::other("internal error")));
            *self.result.lock().unwrap_or_else(PoisonError::into_inner) = Some(result);
            poster.post(ON_END, 0);
        });
    }

    fn ended(&self, window: HWND) {
        let result = self
            .result
            .lock()
            .unwrap_or_else(PoisonError::into_inner)
            .take();
        match result {
            Some(Ok(_)) => {
                self.set_bar(100);
                self.set_phase(window, Phase::Installed);
                if net::on_public_network() {
                    // The browser would hide the advice; the button opens it.
                    let advice = self.language.public_network();
                    self.show(&format!("{} {advice}", self.language.done()));
                } else {
                    self.show(self.language.done());
                    open_browser(self.port.load(Ordering::SeqCst));
                }
            }
            Some(Err(error)) => {
                self.set_bar(0);
                self.show_advice();
                self.set_phase(window, Phase::Ready);
                let text = failure(self.language, Task::Install, &error, Some(&self.setup));
                message(window, &text, MB_ICONERROR);
            }
            None => {}
        }
    }
}

fn is_checked(control: HWND) -> bool {
    // SAFETY: a check box of this thread's window.
    unsafe { SendMessageW(control, BM_GETCHECK, 0, 0) as u32 == BST_CHECKED }
}

fn set_checked(control: HWND, checked: bool) {
    let state = if checked { BST_CHECKED } else { BST_UNCHECKED };
    // SAFETY: a check box of this thread's window.
    unsafe { SendMessageW(control, BM_SETCHECK, state as usize, 0) };
}

/// Through the desktop, which runs without administrator rights: the browser must not
/// inherit those of the installer.
fn open_browser(port: u16) {
    let Some(explorer) = system_dir()
        .ok()
        .and_then(|dir| Some(dir.parent()?.join("explorer.exe")))
    else {
        return;
    };
    let _ = Command::new(explorer)
        .raw_arg(format!("\"{}\"", address(port)))
        .spawn();
}
