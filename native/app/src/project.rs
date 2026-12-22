//! Where the project is: next to the exe (a copy of the repository), or unpacked from the exe into
//! a `bench-suite` folder beside it. Nothing is written anywhere else.

use std::path::{Path, PathBuf};
use std::{fs, io};

mod bundle {
    include!(env!("BENCH_BUNDLE"));
}

const FOLDER: &str = "bench-suite";
const STAMP_FILE: &str = ".app-version";
const LOCK_FILE: &str = ".app-lock";
const UNFINISHED: &str = "unfinished";
/// Program folders replaced by an update, so that no file of an older version stays behind. The
/// results and the downloads are in `.bench` and are never touched.
const REPLACED: [&str; 3] = ["src", "native", "docs"];

pub fn is_project(folder: &Path) -> bool {
    folder.join("bench.ps1").is_file() && folder.join("src/benchsuite/cli.py").is_file()
}

/// The project folder for an exe, ready to use.
pub fn locate(exe: &Path) -> Result<PathBuf, (PathBuf, io::Error)> {
    let beside = exe.parent().unwrap_or(Path::new("."));
    // In the repository the exe is in `dist/`.
    let own = [Some(beside), beside.parent()].into_iter().flatten().find(|f| is_project(f));
    if let Some(folder) = own {
        return Ok(folder.to_path_buf());
    }
    let folder = beside.join(FOLDER);
    if is_project(&folder) && !folder.join(STAMP_FILE).exists() {
        return Ok(folder); // somebody's own copy, such as a clone: used, never written over
    }
    let in_use = unpack(&folder, bundle::STAMP, bundle::FILES).map_err(|e| (folder.clone(), e))?;
    std::mem::forget(in_use); // held until this app ends: no other version replaces the files
    Ok(folder)
}

/// Writes the files unless this very version is already there. The stamp says that the folder is
/// the app's: written first as "unfinished", so an interrupted unpack is done again, and with the
/// version at the end. A folder with other files and no stamp is somebody else's: refused.
/// So is a folder in use, by another app or by a run (`ResourceBusy`). Returns the open lock.
fn unpack(folder: &Path, stamp: &str, files: &[(&str, &[u8])]) -> io::Result<fs::File> {
    let stamp_file = folder.join(STAMP_FILE);
    let lock;
    match fs::read_to_string(&stamp_file) {
        Ok(found) if found == stamp => {
            let lock = open_lock(folder)?;
            lock.lock_shared()?; // waits for an app that is still writing
            return Ok(lock);
        }
        Ok(_) => {
            lock = alone(folder)?;
            fs::write(&stamp_file, UNFINISHED)?; // before the first change
            // Made by this app (the stamp says so): its program folders can be replaced.
            for name in REPLACED {
                match fs::remove_dir_all(folder.join(name)) {
                    Err(e) if e.kind() != io::ErrorKind::NotFound => return Err(e),
                    _ => {}
                }
            }
        }
        Err(e) if e.kind() == io::ErrorKind::NotFound => {
            fs::create_dir_all(folder)?;
            for entry in fs::read_dir(folder)? {
                if entry?.file_name() != LOCK_FILE {
                    return Err(io::Error::from(io::ErrorKind::DirectoryNotEmpty));
                }
            }
            lock = alone(folder)?;
            fs::write(&stamp_file, UNFINISHED)?;
        }
        Err(e) => return Err(e),
    }
    for (name, bytes) in files {
        let path = folder.join(name);
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent)?;
        }
        fs::write(path, bytes)?;
    }
    fs::write(stamp_file, stamp)?;
    lock.unlock()?;
    lock.lock_shared()?; // a second window of this version may open
    Ok(lock)
}

fn open_lock(folder: &Path) -> io::Result<fs::File> {
    fs::OpenOptions::new().create(true).truncate(false).write(true).read(true).open(folder.join(LOCK_FILE))
}

/// The lock of an app that is about to change the files.
fn alone(folder: &Path) -> io::Result<fs::File> {
    // Written by the engine for the length of a run (core/lock.py): the PID of the run.
    if let Ok(pid) = fs::read_to_string(folder.join(".bench/run.lock"))
        && pid.trim().parse().is_ok_and(is_running)
    {
        return Err(io::Error::from(io::ErrorKind::ResourceBusy));
    }
    let lock = open_lock(folder)?;
    lock.try_lock().map_err(|_| io::Error::from(io::ErrorKind::ResourceBusy))?;
    Ok(lock)
}

#[cfg(windows)]
fn is_running(pid: u32) -> bool {
    type Handle = *mut std::ffi::c_void;
    #[link(name = "kernel32", kind = "raw-dylib")]
    unsafe extern "system" {
        fn OpenProcess(access: u32, inherit: i32, pid: u32) -> Handle;
        fn WaitForSingleObject(handle: Handle, ms: u32) -> u32;
        fn CloseHandle(handle: Handle) -> i32;
    }
    const SYNCHRONIZE: u32 = 0x0010_0000;
    const STILL_RUNNING: u32 = 0x102; // WAIT_TIMEOUT
    // SAFETY: plain calls; the handle is used only when valid and closed once.
    unsafe {
        let process = OpenProcess(SYNCHRONIZE, 0, pid);
        if process.is_null() {
            return false;
        }
        let state = WaitForSingleObject(process, 0);
        CloseHandle(process);
        state == STILL_RUNNING
    }
}

#[cfg(not(windows))]
fn is_running(pid: u32) -> bool {
    // Signal 0 asks without sending anything; `kill` is on every Unix.
    std::process::Command::new("kill").args(["-0", &pid.to_string()]).status().is_ok_and(|s| s.success())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_update_replaces_the_program_and_keeps_the_results() {
        let folder = std::env::temp_dir().join(format!("bench-app-test-{}", std::process::id()));
        unpack(&folder, "1", &[("src/old.py", b"old"), ("bench.ps1", b"1")]).unwrap();
        fs::create_dir_all(folder.join(".bench/results")).unwrap();
        fs::write(folder.join(".bench/results/run.json"), "{}").unwrap();
        unpack(&folder, "2", &[("src/new.py", b"new"), ("bench.ps1", b"2")]).unwrap();
        assert!(!folder.join("src/old.py").exists());
        assert_eq!(fs::read(folder.join("bench.ps1")).unwrap(), b"2");
        assert!(folder.join(".bench/results/run.json").is_file());
        fs::write(folder.join("src/new.py"), "mine").unwrap();
        unpack(&folder, "2", &[("src/new.py", b"new")]).unwrap(); // same version: nothing written
        assert_eq!(fs::read(folder.join("src/new.py")).unwrap(), b"mine");
        fs::remove_dir_all(folder).unwrap();
    }

    #[test]
    fn a_broken_update_is_done_again_and_a_folder_in_use_is_left_alone() {
        let folder = std::env::temp_dir().join(format!("bench-app-busy-{}", std::process::id()));
        let open = unpack(&folder, "1", &[("src/a.py", b"1")]).unwrap();
        let second = unpack(&folder, "1", &[]).unwrap(); // two windows of one version: fine
        let busy = |stamp| unpack(&folder, stamp, &[("src/a.py", b"2")]).unwrap_err().kind();
        assert_eq!(busy("2"), io::ErrorKind::ResourceBusy);
        drop((open, second));
        fs::create_dir_all(folder.join(".bench")).unwrap();
        fs::write(folder.join(".bench/run.lock"), std::process::id().to_string()).unwrap();
        assert_eq!(busy("2"), io::ErrorKind::ResourceBusy); // a run started from a terminal
        assert_eq!(fs::read(folder.join("src/a.py")).unwrap(), b"1");
        fs::remove_file(folder.join(".bench/run.lock")).unwrap();
        fs::remove_dir_all(folder.join("src")).unwrap();
        fs::write(folder.join("src"), "in the way").unwrap();
        assert!(unpack(&folder, "2", &[("src/a.py", b"2")]).is_err());
        fs::remove_file(folder.join("src")).unwrap();
        unpack(&folder, "1", &[("src/a.py", b"1")]).unwrap(); // the old version does not trust it
        assert_eq!(fs::read(folder.join("src/a.py")).unwrap(), b"1");
        fs::remove_dir_all(folder).unwrap();
    }

    #[test]
    fn a_folder_of_somebody_else_is_never_written_over() {
        let beside = std::env::temp_dir().join(format!("bench-app-own-{}", std::process::id()));
        let own = beside.join(FOLDER);
        fs::create_dir_all(own.join("src/benchsuite")).unwrap();
        fs::write(own.join("bench.ps1"), "mine").unwrap();
        let exe = beside.join("bench-suite.exe");
        assert!(locate(&exe).is_err()); // not a project, not empty, not ours
        fs::write(own.join("src/benchsuite/cli.py"), "mine").unwrap();
        assert_eq!(locate(&exe).unwrap(), own); // a clone: used as it is
        assert_eq!(fs::read(own.join("bench.ps1")).unwrap(), b"mine");
        assert!(!own.join(STAMP_FILE).exists());
        fs::remove_dir_all(beside).unwrap();
    }

    #[test]
    fn the_exe_carries_a_working_project() {
        let has = |name: &str| bundle::FILES.iter().any(|(n, _)| *n == name);
        assert!(["bench.ps1", "bench.sh", ".python-version", "uv.lock", "pyproject.toml"].iter().all(|n| has(n)));
        assert!(has("src/benchsuite/cli.py") && has("native/windows/inventory.ps1"));
        assert!(!bundle::FILES.iter().any(|(n, _)| n.starts_with(".agents/")));
    }
}
