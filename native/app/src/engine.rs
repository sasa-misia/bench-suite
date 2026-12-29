//! The engine is the project's own command line (`bench`), started as a hidden process: this file
//! starts it, reads its JSON and stops it. Protocol: docs/app-protocol.md.

use std::collections::VecDeque;
use std::ffi::OsStr;
use std::io::{BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread;

use serde::Deserialize;
use serde::de::DeserializeOwned;

/// Lines of an error shown to the user: the end of the output is where the reason is.
const ERROR_LINES: usize = 12;

#[derive(Deserialize, Debug, PartialEq)]
#[serde(tag = "event", rename_all = "snake_case")]
pub enum Event {
    Say { text: String },
    Ask { text: String },
    Plan { tests: Vec<Planned> },
    TestStart { id: String, i: u32, total: u32, remaining_min: Option<f64> },
    TestDone { id: String, status: String, reason: String, seconds: f64 },
    Report { report: String, folder: String },
    End { code: i32 },
}

#[derive(Deserialize, Debug, PartialEq)]
pub struct Planned {
    pub id: String,
    pub title: String,
}

#[derive(Clone)]
pub struct Engine {
    root: PathBuf,
}

impl Engine {
    pub fn new(root: PathBuf) -> Self {
        Self { root }
    }

    pub fn root(&self) -> &Path {
        &self.root
    }

    pub fn is_ready(&self) -> bool {
        self.program().is_file()
    }

    fn program(&self) -> PathBuf {
        let inside = if cfg!(windows) { "venv/Scripts/bench.exe" } else { "venv/bin/bench" };
        self.root.join(".bench").join(inside)
    }

    /// Runs the launcher once: it downloads what is missing and brings the libraries to the
    /// versions of this project. Without changes it takes under a second.
    pub fn prepare(&self, mut line: impl FnMut(String)) -> Result<(), String> {
        let mut command = if cfg!(windows) {
            let mut c = hidden("powershell.exe");
            c.args(["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"]);
            c.arg(self.root.join("bench.ps1"));
            // Set by PowerShell 7, it would make Windows PowerShell load the wrong modules.
            c.env_remove("PSModulePath");
            c
        } else {
            let mut c = hidden("sh");
            c.arg(self.root.join("bench.sh"));
            c
        };
        command.arg("--version").current_dir(&self.root).stdin(Stdio::null());
        let mut child =
            command.stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().map_err(|e| e.to_string())?;
        let errors = tail_of(child.stderr.take());
        let mut last = String::new();
        for text in lines(child.stdout.take()) {
            last = text.clone();
            line(text);
        }
        let status = child.wait().map_err(|e| e.to_string())?;
        if status.success() && self.is_ready() {
            return Ok(());
        }
        let why = errors.join().unwrap_or_default();
        Err(if why.is_empty() { last } else { why })
    }

    fn command(&self, args: impl IntoIterator<Item = impl AsRef<OsStr>>) -> Command {
        let mut c = hidden(self.program());
        c.args(args).current_dir(&self.root).env("PYTHONUTF8", "1");
        c.env("PYTHONPYCACHEPREFIX", self.root.join(".bench/cache/pycache"));
        c
    }

    /// A short command; its output, or why it failed.
    pub fn call(&self, args: &[&str]) -> Result<String, String> {
        let out = self.command(args).stdin(Stdio::null()).output().map_err(|e| e.to_string())?;
        let text = String::from_utf8_lossy(&out.stdout).trim().to_owned();
        if out.status.success() {
            return Ok(text);
        }
        let errors = String::from_utf8_lossy(&out.stderr).trim().to_owned();
        Err(end_of(&if errors.is_empty() { text } else { errors }))
    }

    pub fn json<T: DeserializeOwned>(&self, args: &[&str]) -> Result<T, String> {
        serde_json::from_str(&self.call(args)?).map_err(|e| e.to_string())
    }

    /// Starts a run. `event` is called from another thread for each event; `ended` once, with the
    /// exit code and the errors printed outside the protocol (a crash).
    pub fn run(
        &self,
        args: &[String],
        mut event: impl FnMut(Event) + Send + 'static,
        ended: impl FnOnce(Option<i32>, String) + Send + 'static,
    ) -> Result<Run, String> {
        let mut child = own_group(&mut self.command(args))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|e| e.to_string())?;
        let input = Arc::new(Mutex::new(child.stdin.take()));
        let run = Run { input };
        let errors = tail_of(child.stderr.take());
        let output = lines(child.stdout.take());
        thread::spawn(move || {
            for line in output {
                match serde_json::from_str(&line) {
                    Ok(found) => event(found),
                    // Not of the protocol: shown as it is, never dropped.
                    Err(_) => event(Event::Say { text: line }),
                }
            }
            let code = wait(child);
            ended(code, errors.join().unwrap_or_default());
        });
        Ok(run)
    }
}

fn wait(mut child: Child) -> Option<i32> {
    child.wait().ok().and_then(|status| status.code())
}

/// The run in progress. Dropping it closes its input, which the engine takes as a stop.
pub struct Run {
    input: Arc<Mutex<Option<ChildStdin>>>,
}

impl Run {
    pub fn answer(&self, yes: bool) {
        self.write(if yes { "yes\n" } else { "no\n" });
    }

    pub fn stop(&self) {
        self.write("stop\n");
    }

    fn write(&self, word: &str) {
        if let Ok(mut input) = self.input.lock() {
            // An engine that ended by itself cannot be told anything: `ended` reports it.
            let sent = input.as_mut().is_some_and(|i| i.write_all(word.as_bytes()).and_then(|()| i.flush()).is_ok());
            if !sent {
                *input = None;
            }
        }
    }
}

fn hidden(program: impl AsRef<OsStr>) -> Command {
    #[allow(unused_mut)]
    let mut command = Command::new(program);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        // A console of its own that is not shown: no black window, and the engine's Ctrl+C
        // reaches the programs it started and nothing else.
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }
    command
}

/// On Unix the engine interrupts its process group: it must not be the app's.
fn own_group(command: &mut Command) -> &mut Command {
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0);
    }
    command
}

fn lines(from: Option<impl Read + Send>) -> impl Iterator<Item = String> + Send {
    let mut reader = from.map(BufReader::new);
    std::iter::from_fn(move || {
        let mut bytes = Vec::new();
        match reader.as_mut()?.read_until(b'\n', &mut bytes) {
            Ok(0) | Err(_) => None, // the end, or a pipe the process closed badly: `wait` tells
            Ok(_) => Some(String::from_utf8_lossy(&bytes).trim_end().to_owned()),
        }
    })
}

/// Reads to the end on its own thread (a full pipe would block the process); keeps the end.
fn tail_of(from: Option<impl Read + Send + 'static>) -> thread::JoinHandle<String> {
    thread::spawn(move || {
        let mut last = VecDeque::new();
        for line in lines(from) {
            if last.len() == ERROR_LINES {
                last.pop_front();
            }
            last.push_back(line);
        }
        Vec::from(last).join("\n")
    })
}

fn end_of(text: &str) -> String {
    let all: Vec<&str> = text.lines().collect();
    all[all.len().saturating_sub(ERROR_LINES)..].join("\n")
}

/// Opens a file or a folder with the program the system uses for it.
pub fn open(path: &str) -> Result<(), String> {
    // Explorer opens another folder for a path that is not there, and says nothing.
    std::fs::metadata(path).map_err(|e| e.to_string())?;
    let opener = if cfg!(windows) {
        "explorer.exe"
    } else if cfg!(target_os = "macos") {
        "open"
    } else {
        "xdg-open"
    };
    Command::new(opener).arg(path).spawn().map(|_| ()).map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn events_are_read_as_the_engine_writes_them() {
        let read = |line: &str| serde_json::from_str::<Event>(line).unwrap();
        assert_eq!(
            read(r#"{"event": "test_start", "id": "cpu.blas", "i": 1, "total": 2, "remaining_min": null}"#),
            Event::TestStart { id: "cpu.blas".into(), i: 1, total: 2, remaining_min: None }
        );
        assert_eq!(
            read(r#"{"event": "plan", "folder": "x", "tests": [{"id": "a", "title": "A"}]}"#),
            Event::Plan { tests: vec![Planned { id: "a".into(), title: "A".into() }] }
        );
        assert_eq!(read(r#"{"event": "end", "code": 130}"#), Event::End { code: 130 });
    }

    #[test]
    fn a_report_deleted_by_hand_is_an_error_and_not_another_folder() {
        assert!(open("not-there/report.html").is_err());
    }

    #[test]
    fn only_the_end_of_an_error_is_kept() {
        let text: Vec<String> = (0..40).map(|i| i.to_string()).collect();
        assert_eq!(end_of(&text.join("\n")).lines().next(), Some("28"));
        assert_eq!(end_of("one"), "one");
    }
}
