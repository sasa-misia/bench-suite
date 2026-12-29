//! What the app asks Windows directly: the free part of the screen, the language, the icons of the exe.

/// Size of the window where the screen has room for it.
#[cfg(windows)]
const WIDTH: f32 = 1120.0;
#[cfg(windows)]
const HEIGHT: f32 = 760.0;
#[cfg(windows)]
const TITLE_BAR: f32 = 40.0;

/// Centres the window and keeps it inside the free part of the screen (small laptops, large text).
#[cfg(windows)]
pub fn fit_to_screen(window: &slint::Window) {
    #[repr(C)]
    #[derive(Default)]
    struct Area {
        left: i32,
        top: i32,
        right: i32,
        bottom: i32,
    }
    #[repr(C)]
    #[derive(Default)]
    struct MonitorInfo {
        size: u32,
        whole: Area,
        work: Area,
        flags: u32,
    }
    #[repr(C)]
    struct Point {
        x: i32,
        y: i32,
    }
    #[link(name = "user32", kind = "raw-dylib")]
    unsafe extern "system" {
        fn MonitorFromPoint(point: Point, flags: u32) -> *mut std::ffi::c_void;
        fn GetDpiForSystem() -> u32;
        fn GetMonitorInfoW(monitor: *mut std::ffi::c_void, info: *mut MonitorInfo) -> i32;
    }
    const PRIMARY: u32 = 1;
    let mut info = MonitorInfo { size: size_of::<MonitorInfo>() as u32, ..MonitorInfo::default() };
    // SAFETY: the structure has the layout Windows expects and says its own size.
    if unsafe { GetMonitorInfoW(MonitorFromPoint(Point { x: 0, y: 0 }, PRIMARY), &mut info) } == 0 {
        return; // Windows does not say: the window stays where it opened
    }
    // SAFETY: takes nothing and only returns a number.
    let dpi = unsafe { GetDpiForSystem() };
    let area = info.work;
    let scale = dpi as f32 / 96.0;
    let (width, height) = ((area.right - area.left) as f32 / scale, (area.bottom - area.top) as f32 / scale);
    let size = slint::LogicalSize::new(WIDTH.min(width * 0.96), HEIGHT.min((height - TITLE_BAR) * 0.96));
    window.set_size(size);
    window.set_position(slint::PhysicalPosition::new(
        area.left + ((width - size.width) / 2.0 * scale) as i32,
        area.top + ((height - TITLE_BAR - size.height) / 2.0 * scale) as i32,
    ));
}

#[cfg(not(windows))]
pub fn fit_to_screen(_window: &slint::Window) {}

/// Gives the window the exe's own icons, each drawn for its size: Slint sets one large picture that
/// Windows then shrinks, and the thin strokes break. Call it once the window exists, and again when it moves to a screen with another scale.
#[cfg(windows)]
pub fn use_exe_icons() {
    use std::ffi::c_void;
    use std::ptr::null_mut;
    type Handle = *mut c_void;
    #[link(name = "user32", kind = "raw-dylib")]
    unsafe extern "system" {
        fn EnumThreadWindows(thread: u32, each: extern "system" fn(Handle, isize) -> i32, data: isize) -> i32;
        fn GetDpiForWindow(window: Handle) -> u32;
        fn GetSystemMetricsForDpi(index: i32, dpi: u32) -> i32;
        fn LoadImageW(module: Handle, name: usize, kind: u32, width: i32, height: i32, flags: u32) -> Handle;
        fn SendMessageW(window: Handle, message: u32, which: usize, icon: Handle) -> isize;
    }
    #[link(name = "kernel32", kind = "raw-dylib")]
    unsafe extern "system" {
        fn GetCurrentThreadId() -> u32;
        fn GetModuleHandleW(name: *const u16) -> Handle;
    }
    extern "system" fn give(window: Handle, _data: isize) -> i32 {
        const EXE_ICON: usize = 1; // the name scripts/build_app.py gives it
        const IMAGE_ICON: u32 = 1;
        const WM_SETICON: u32 = 0x80;
        const TITLE: (usize, i32) = (0, 49); // ICON_SMALL, SM_CXSMICON
        const TASKBAR: (usize, i32) = (1, 11); // ICON_BIG, SM_CXICON
        for (which, metric) in [TITLE, TASKBAR] {
            // SAFETY: the window is one of this thread, alive while it is listed. The icons are
            // not freed, the window uses them: two small ones more at each change of scale.
            unsafe {
                let side = GetSystemMetricsForDpi(metric, GetDpiForWindow(window));
                let icon = LoadImageW(GetModuleHandleW(null_mut()), EXE_ICON, IMAGE_ICON, side, side, 0);
                if !icon.is_null() { // a build without the icon keeps the picture of Slint
                    SendMessageW(window, WM_SETICON, which, icon);
                }
            }
        }
        1 // go on with the next window
    }
    // SAFETY: the callback matches the type Windows expects and keeps nothing.
    unsafe { EnumThreadWindows(GetCurrentThreadId(), give, 0) };
}

#[cfg(not(windows))]
pub fn use_exe_icons() {}

/// The language of the first screens; then the engine says which one it uses.
pub fn system_language() -> &'static str {
    #[cfg(windows)]
    let italian = {
        #[link(name = "kernel32", kind = "raw-dylib")]
        unsafe extern "system" {
            fn GetUserDefaultUILanguage() -> u16;
        }
        const PRIMARY: u16 = 0x3ff;
        const LANG_ITALIAN: u16 = 0x10;
        // SAFETY: takes nothing and only returns a number.
        (unsafe { GetUserDefaultUILanguage() } & PRIMARY) == LANG_ITALIAN
    };
    #[cfg(not(windows))]
    let italian = std::env::var("LANG").is_ok_and(|l| l.starts_with("it"));
    if italian { "it" } else { "en" }
}
