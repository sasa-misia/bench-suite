//! bench-suite's window: starts the engine, shows its tests, a run in progress and the results.
#![cfg_attr(all(windows, not(test)), windows_subsystem = "windows")]

mod choice;
mod controller;
mod devices;
mod engine;
mod project;
mod runs;
mod running;
mod system;
mod texts;
#[cfg(test)]
mod look_tests;
#[cfg(test)]
mod window_tests;

slint::include_modules!();

fn main() {
    if let Err(error) = controller::start() {
        fatal(&error.to_string());
    }
}

/// Without a window there is no other place to say why.
#[cfg(windows)]
fn fatal(message: &str) {
    #[link(name = "user32", kind = "raw-dylib")]
    unsafe extern "system" {
        fn MessageBoxW(window: *const u8, text: *const u16, title: *const u16, kind: u32) -> i32;
    }
    const ICON_ERROR: u32 = 0x10;
    let wide = |text: &str| text.encode_utf16().chain([0]).collect::<Vec<u16>>();
    // SAFETY: both strings are valid, zero-terminated UTF-16 that outlives the call.
    unsafe {
        MessageBoxW(std::ptr::null(), wide(message).as_ptr(), wide("bench-suite").as_ptr(), ICON_ERROR);
    }
}

#[cfg(not(windows))]
fn fatal(message: &str) {
    eprintln!("bench-suite: {message}");
}
