//! Connects the window with the engine. All the state lives on the window's thread; slow calls run
//! on their own thread and come back with `on_ui`.

use std::cell::RefCell;
use std::collections::HashMap;
use std::io::ErrorKind;
use std::rc::Rc;
use std::thread;
use std::time::{Duration, Instant};

use slint::{ComponentHandle, Global, ModelRc, SharedString, Timer, TimerMode, VecModel};

use crate::choice::{ALL_GPUS, Catalog, Choice, Minutes, Pc, Test, all};
use crate::engine::{self, Engine, Run};
use crate::runs::{Picked, Saved};
use crate::running::Running;
use crate::texts::Texts;
use crate::{
    App, ChipItem, LevelItem, ModuleItem, Progress, RunItem, Runs, Setup, Shell, StepItem, TestItem, Tr, project,
};

/// Size of the window where the screen has room for it.
#[cfg(windows)]
const WIDTH: f32 = 1120.0;
#[cfg(windows)]
const HEIGHT: f32 = 760.0;
#[cfg(windows)]
const TITLE_BAR: f32 = 40.0;
const TICK: Duration = Duration::from_millis(500);
/// Exit code of the engine after a stop (the shells' 128 + SIGINT).
const STOPPED: i32 = 130;
const FIRST_LEVEL: &str = "quick";

struct Controller {
    app: slint::Weak<App>,
    texts: Rc<RefCell<Texts>>,
    engine: Option<Engine>,
    catalog: Catalog,
    choice: Choice,
    shown: String,
    running: Option<Running>,
    process: Option<Run>,
    saved: Saved,
    picked: Picked,
    timer: Timer,
}

thread_local! {
    static CONTROLLER: RefCell<Option<Controller>> = const { RefCell::new(None) };
}

fn with(action: impl FnOnce(&mut Controller, &App)) {
    CONTROLLER.with_borrow_mut(|slot| {
        if let Some(controller) = slot
            && let Some(app) = controller.app.upgrade()
        {
            action(controller, &app);
        }
    });
}

fn on_ui(action: impl FnOnce(&mut Controller, &App) + Send + 'static) {
    // Fails only when the window is already closed: nobody is left to show the result to.
    let _ = slint::invoke_from_event_loop(move || with(action));
}

pub fn start() -> Result<(), Box<dyn std::error::Error>> {
    let app = App::new()?;
    let texts = Rc::new(RefCell::new(Texts::new(system_language())));
    let source = texts.clone();
    Tr::get(&app).on_t(move |key, _| source.borrow().get(&key).into());
    CONTROLLER.set(Some(Controller {
        app: app.as_weak(),
        texts,
        engine: None,
        catalog: Catalog::default(),
        choice: Choice { level: FIRST_LEVEL.into(), ..Choice::default() },
        shown: String::new(),
        running: None,
        process: None,
        saved: Saved::default(),
        picked: Picked::default(),
        timer: Timer::default(),
    }));
    connect(&app);
    with(Controller::load);
    fit_to_screen(app.window());
    app.show()?;
    slint::run_event_loop()?;
    CONTROLLER.set(None); // closes the input of a run in progress: the engine stops and tidies up
    Ok(())
}

fn connect(app: &App) {
    let shell = Shell::get(app);
    shell.on_retry(|| with(Controller::load));
    shell.on_refresh(|| with(Controller::measure_pc));
    shell.on_set_language(|lang| with(|c, app| c.read_catalog(app, Some(lang.into()))));
    shell.on_go(|page| {
        with(|c, app| {
            if page == "runs" {
                c.read_runs(app, String::new());
            }
            Shell::get(app).set_page(page);
        });
    });
    shell.on_open_home(|| {
        with(|c, app| {
            if let Some(engine) = &c.engine {
                let path = engine.root().display().to_string();
                if let Err(why) = engine::open(&path) {
                    Shell::get(app).set_clean_result(c.open_error(&path, &why));
                }
            }
        });
    });
    shell.on_clean(|| with(|c, _| c.background(|e| e.call(&["clean"]), |_, app, result| {
        Shell::get(app).set_clean_result(result.unwrap_or_else(|why| why).into());
    })));

    let setup = Setup::get(app);
    setup.on_pick_level(|id| edit(move |c| c.choice.level = id.into()));
    setup.on_show(|id| edit(move |c| c.shown = id.into()));
    setup.on_toggle_test(|id| edit(move |c| c.choice.toggle(&id)));
    setup.on_toggle_module(|id| {
        edit(move |c| {
            if let Some(module) = c.catalog.modules.iter().find(|m| id == m.id) {
                c.choice.toggle_module(module);
            }
        });
    });
    setup.on_select_all(|on| edit(move |c| c.choice.switch(all(&c.catalog), on)));
    setup.on_toggle_drive(|path| {
        edit(move |c| {
            let drives = &mut c.choice.options.drives;
            if !drives.remove(path.as_str()) {
                drives.insert(path.into());
            }
        });
    });
    setup.on_pick_gpu(|value| edit(move |c| c.choice.options.gpu = value.into()));
    setup.on_options_changed(|| edit(|_| {}));
    setup.on_start(|| with(Controller::start_run));

    let progress = Progress::get(app);
    progress.on_stop(|| {
        with(|c, app| {
            if let (Some(process), Some(running)) = (&c.process, &mut c.running) {
                running.stopping = true;
                running.question.clear();
                process.stop();
            }
            c.show_run(app);
        });
    });
    progress.on_answer(|yes| {
        with(|c, app| {
            if let (Some(process), Some(running)) = (&c.process, &mut c.running) {
                running.question.clear();
                process.answer(yes);
            }
            c.show_run(app);
        });
    });
    progress.on_again(|| with(|c, app| c.read_catalog(app, None)));
    progress.on_open_report(|| with(|c, app| c.open_result(app, |(report, _)| report)));
    progress.on_open_folder(|| with(|c, app| c.open_result(app, |(_, folder)| folder)));

    let runs = Runs::get(app);
    runs.on_toggle(|path| with(|c, app| {
        c.picked.toggle(&path);
        c.show_runs(app);
    }));
    runs.on_open(|| with(Controller::open_run));
    runs.on_compare(|| with(|c, app| {
        let mut args = vec!["compare".to_owned(), "--open".to_owned()];
        args.extend_from_slice(c.picked.paths());
        c.run_command(app, args, "");
    }));
    runs.on_reference(|| with(|c, app| {
        let args = ["config", "reference"].map(String::from).into_iter().chain(c.picked.paths().iter().cloned());
        c.run_command(app, args.collect(), "app.runs.reference_saved");
    }));
}

/// A change of the choice, and the page drawn again.
fn edit(change: impl FnOnce(&mut Controller)) {
    with(|c, app| {
        c.read_options(app);
        change(c);
        c.show_setup(app);
    });
}

impl Controller {
    fn text(&self, key: &str) -> SharedString {
        self.texts.borrow().get(key).into()
    }

    fn with_text(&self, key: &str, params: &[(&str, &str)]) -> SharedString {
        self.texts.borrow().with(key, params).into()
    }

    fn open_error(&self, path: &str, why: &str) -> SharedString {
        self.with_text("app.error.open", &[("path", path), ("error", why)])
    }

    /// Runs `work` on another thread and `then` back here.
    fn background<T: Send + 'static>(
        &self,
        work: impl FnOnce(&Engine) -> T + Send + 'static,
        then: impl FnOnce(&mut Self, &App, T) + Send + 'static,
    ) {
        if let Some(engine) = self.engine.clone() {
            thread::spawn(move || {
                let result = work(&engine);
                on_ui(move |c, app| then(c, app, result));
            });
        }
    }

    // --- start -----------------------------------------------------------------------------

    /// From nothing to the first page: project files, libraries, tests.
    fn load(&mut self, app: &App) {
        let shell = Shell::get(app);
        shell.set_page("loading".into());
        shell.set_error(SharedString::new());
        shell.set_language(self.texts.borrow().lang().into());
        shell.set_loading(self.text("app.loading.catalog"));
        thread::spawn(|| {
            let found = std::env::current_exe()
                .map_err(|e| (std::path::PathBuf::new(), e))
                .and_then(|exe| project::locate(&exe));
            let engine = match found {
                Ok(root) => Engine::new(root),
                Err((folder, e)) => {
                    return on_ui(move |c, app| {
                        let folder = folder.display().to_string();
                        let why = [("folder", folder.as_str()), ("error", &e.to_string())];
                        let key = if e.kind() == ErrorKind::ResourceBusy { "app.error.in_use" } else { "app.error.unpack" };
                        Shell::get(app).set_error(c.with_text(key, &why));
                    });
                }
            };
            if !engine.is_ready() {
                on_ui(|c, app| Shell::get(app).set_loading(c.text("app.loading.first")));
            }
            let prepared = engine.prepare(|line| {
                on_ui(move |_, app| Shell::get(app).set_loading(line.into()));
            });
            on_ui(move |c, app| match prepared {
                Ok(()) => {
                    c.engine = Some(engine);
                    c.read_catalog(app, None);
                }
                Err(why) => {
                    Shell::get(app).set_error(c.with_text("app.error.engine", &[("error", &why)]));
                }
            });
        });
    }

    /// Reads tests and state of the PC again; with a language, saves it first.
    fn read_catalog(&mut self, app: &App, lang: Option<String>) {
        let shell = Shell::get(app);
        shell.set_loading(self.text("app.loading.catalog"));
        if !shell.get_ready() || shell.get_page() == "run" {
            shell.set_page("loading".into());
        }
        self.pc_unknown(app);
        self.background(
            move |engine| {
                if let Some(lang) = lang {
                    engine.call(&["config", "lang", &lang])?;
                }
                engine.json::<Catalog>(&["list", "--json"])
            },
            |c, app, result| match result {
                Ok(catalog) => c.use_catalog(app, catalog),
                Err(why) => {
                    let shell = Shell::get(app);
                    shell.set_error(c.with_text("app.error.answer", &[("error", &why)]));
                    shell.set_page("loading".into());
                }
            },
        );
    }

    fn use_catalog(&mut self, app: &App, catalog: Catalog) {
        self.catalog = catalog;
        self.texts.borrow_mut().set(&self.catalog.lang);
        let lang = Tr::get(app);
        lang.set_lang(lang.get_lang() + 1); // every text of the window is asked for again
        if !self.catalog.modules.iter().any(|m| m.id == self.shown) && self.shown != "options" {
            self.shown = self.catalog.modules.first().map(|m| m.id.clone()).unwrap_or_default();
        }
        let shell = Shell::get(app);
        shell.set_error(SharedString::new());
        shell.set_language(self.texts.borrow().lang().into());
        shell.set_version(self.catalog.version.as_str().into());
        shell.set_folder(self.engine.as_ref().map(|e| e.root().display().to_string()).unwrap_or_default().into());
        self.read_pc();
        shell.set_ready(true);
        if shell.get_page() == "loading" {
            shell.set_page("setup".into());
        }
        self.pc_unknown(app); // again, in the language just read
        self.show_setup(app);
        if shell.get_page() == "runs" {
            self.show_runs(app);
        }
    }

    fn measure_pc(&mut self, app: &App) {
        self.pc_unknown(app);
        self.read_pc();
    }

    fn pc_unknown(&self, app: &App) {
        let shell = Shell::get(app);
        shell.set_pc_status(SharedString::new());
        shell.set_pc_title(self.text("app.pc.measuring"));
        shell.set_pc_about(SharedString::new());
    }

    /// The state of the PC takes some seconds: the page does not wait for it.
    fn read_pc(&self) {
        self.background(
            |engine| engine.json::<Pc>(&["pc", "--json"]),
            |c, app, result| match result {
                Ok(pc) => c.show_pc(app, &pc),
                Err(why) => Shell::get(app).set_pc_about(c.with_text("app.error.answer", &[("error", &why)])),
            },
        );
    }

    fn show_pc(&self, app: &App, pc: &Pc) {
        let shell = Shell::get(app);
        let battery = pc.on_battery == Some(true);
        let status = if battery && pc.level == "ok" { "warning" } else { pc.level.as_str() };
        shell.set_pc_status(status.into());
        shell.set_pc_title(self.text(&format!("app.pc.{}", pc.level)));
        let mut about = String::new();
        if battery {
            about = format!("{}\n", self.text("app.pc.battery"));
        }
        if pc.level != "ok" {
            about += &format!("{}\n", self.text("app.pc.close_programs"));
        }
        about += &self.with_text(
            "app.pc.about",
            &[
                ("cpu", &format!("{:.0}", pc.cpu_pct)),
                ("free", &format!("{:.1}", pc.ram_available_gb)),
                ("total", &format!("{:.0}", pc.ram_total_gb)),
            ],
        );
        shell.set_pc_about(about.into());
    }

    // --- choice ----------------------------------------------------------------------------

    fn read_options(&mut self, app: &App) {
        let setup = Setup::get(app);
        let options = &mut self.choice.options;
        options.label = setup.get_label().into();
        options.audio_device = setup.get_audio_device().into();
        options.audio_loopback = setup.get_audio_loopback();
        options.game_process = setup.get_game_process().into();
        options.capture_seconds = setup.get_capture_seconds().into();
        options.temp_dir = setup.get_temp_dir().into();
        options.offline = setup.get_offline();
    }

    fn time(&self, minutes: Minutes) -> SharedString {
        let total = minutes.sum.ceil() as u64;
        let known = match (total, total / 60) {
            (0, _) if minutes.partial => return self.text("app.minutes_unknown"),
            (0, _) => return SharedString::new(), // no test chosen
            (_, 0) => self.with_text("app.minutes", &[("n", &total.to_string())]),
            (_, h) => self.with_text("app.hours", &[("h", &h.to_string()), ("m", &(total % 60).to_string())]),
        };
        if minutes.partial { self.with_text("app.at_least", &[("time", &known)]) } else { known }
    }

    fn show_setup(&self, app: &App) {
        let setup = Setup::get(app);
        let (catalog, choice) = (&self.catalog, &self.choice);
        setup.set_level(choice.level.as_str().into());
        setup.set_levels(model(catalog.levels.iter().map(|level| LevelItem {
            id: level.id.as_str().into(),
            title: capital(&level.title).into(),
            about: self.text(&format!("app.level.{}", level.id)),
            minutes: self.time(choice.minutes(catalog, &level.id)),
        })));
        setup.set_modules(model(catalog.modules.iter().map(|module| {
            let (chosen, possible) = choice.count(module);
            ModuleItem {
                id: module.id.as_str().into(),
                title: module.title.as_str().into(),
                count: if possible == 0 { "–".into() } else { format!("{chosen}/{possible}").into() },
                state: if chosen == 0 { 0 } else if chosen < possible { 1 } else { 2 },
            }
        })));
        setup.set_shown(self.shown.as_str().into());
        if let Some(module) = catalog.modules.iter().find(|m| m.id == self.shown) {
            setup.set_shown_title(module.title.as_str().into());
            setup.set_shown_about(module.summary.as_str().into());
            setup.set_tests(model(module.tests.iter().map(|test| TestItem {
                id: test.id.as_str().into(),
                title: test.title.as_str().into(),
                about: test.what.as_str().into(),
                note: self.test_note(test),
                checked: choice.chosen(test),
                enabled: choice.possible(test),
            })));
        }
        setup.set_drives(model(catalog.drives.iter().map(|path| ChipItem {
            value: path.as_str().into(),
            text: path.as_str().into(),
            checked: choice.options.drives.contains(path),
        })));
        setup.set_gpus(model(catalog.gpu_choices().into_iter().map(|(value, name)| ChipItem {
            value: value.into(),
            text: match value {
                "" => self.with_text("app.option.gpu_main", &[("gpu", name)]),
                ALL_GPUS => self.text("app.option.gpu_all"),
                _ => name.into(),
            },
            checked: choice.options.gpu == value,
        })));
        let count = choice.tests(catalog).count();
        let bad_seconds = choice.options.seconds().is_err();
        setup.set_can_start(count > 0 && !bad_seconds && self.process.is_none());
        setup.set_summary(self.summary(count));
        let admin: Vec<&str> = choice.tests(catalog).filter(|t| t.asks_admin).map(|t| t.title.as_str()).collect();
        setup.set_warning(if bad_seconds {
            self.text("app.setup.bad_seconds")
        } else if admin.is_empty() {
            SharedString::new()
        } else {
            self.with_text("app.setup.admin", &[("tests", &admin.join(", "))])
        });
    }

    fn summary(&self, count: usize) -> SharedString {
        if count == 0 {
            return self.text("app.setup.nothing");
        }
        let time = self.time(self.choice.minutes(&self.catalog, &self.choice.level));
        let mb = self.choice.download_mb(&self.catalog);
        let mut values = vec![("tests", count.to_string()), ("minutes", time.to_string())];
        let key = if mb > 0.0 { "app.setup.summary_download" } else { "app.setup.summary" };
        values.push(("mb", format!("{:.0}", mb.ceil())));
        self.with_text(key, &values.iter().map(|(k, v)| (*k, v.as_str())).collect::<Vec<_>>())
    }

    /// Why a test cannot be chosen, or how long it takes.
    fn test_note(&self, test: &Test) -> SharedString {
        if !test.available {
            return self.text("app.test.not_here");
        }
        let Some(level) = test.levels.get(&self.choice.level) else {
            let first = self.catalog.levels.iter().find(|l| test.levels.contains_key(&l.id));
            return self.with_text("app.test.from", &[("level", first.map_or("", |l| &l.title))]);
        };
        if !self.choice.options.enables(&test.option) {
            let key = match test.option.as_str() {
                "audio_device" => "app.option.audio_device",
                "audio_loopback" => "app.option.audio_loopback",
                "game_process" => "app.option.game",
                other => return self.with_text("app.test.needs_option", &[("option", other)]),
            };
            return self.with_text("app.test.needs_option", &[("option", &self.text(key))]);
        }
        level.minutes.map_or_else(|| self.text("app.minutes_unknown"), |m| self.time(Minutes { sum: m, partial: false }))
    }

    // --- run -------------------------------------------------------------------------------

    fn start_run(&mut self, app: &App) {
        self.read_options(app);
        let Some(engine) = &self.engine else { return };
        if self.process.is_some() {
            return; // two runs at once would spoil each other's numbers
        }
        let minutes: HashMap<String, f64> = all(&self.catalog)
            .filter_map(|t| Some((t.id.clone(), t.levels.get(&self.choice.level)?.minutes?)))
            .collect();
        let mut running = Running::new(minutes, Instant::now());
        let started = engine.run(
            &self.choice.arguments(&self.catalog),
            |event| on_ui(move |c, app| {
                if let Some(running) = &mut c.running {
                    running.event(event, Instant::now());
                }
                c.show_run(app);
            }),
            |code, why| on_ui(move |c, app| c.end_run(app, code, &why)),
        );
        match started {
            Ok(process) => self.process = Some(process),
            Err(why) => {
                running.say(self.with_text("app.error.engine", &[("error", &why)]).into());
                running.end(None, Instant::now());
            }
        }
        self.running = Some(running);
        let shell = Shell::get(app);
        shell.set_has_run(true);
        shell.set_page("run".into());
        self.show_run(app);
        if self.process.is_some() {
            self.timer.start(TimerMode::Repeated, TICK, || with(|c, app| c.show_times(app)));
        }
    }

    fn end_run(&mut self, app: &App, code: Option<i32>, why: &str) {
        self.timer.stop();
        self.process = None;
        if let Some(running) = &mut self.running {
            for line in why.lines().filter(|l| !l.trim().is_empty() && code != Some(STOPPED)) {
                running.say(line.to_owned());
            }
            running.end(code, Instant::now());
        }
        self.show_run(app);
        self.show_setup(app); // a new run can start
    }

    fn show_times(&self, app: &App) {
        let Some(running) = &self.running else { return };
        let now = Instant::now();
        let progress = Progress::get(app);
        progress.set_value(running.value(now) as f32);
        let seconds = running.elapsed(now).as_secs();
        let elapsed = format!("{}:{:02}", seconds / 60, seconds % 60);
        let left = running.minutes_left(now).filter(|_| running.ended.is_none());
        progress.set_times(match left {
            Some(left) => {
                let left = format!("{:.0}", left.ceil().max(1.0));
                self.with_text("app.run.times", &[("elapsed", &elapsed), ("left", &left)])
            }
            None => self.with_text("app.run.times_elapsed", &[("elapsed", &elapsed)]),
        });
    }

    fn show_run(&self, app: &App) {
        let Some(running) = &self.running else { return };
        let progress = Progress::get(app);
        let (title, subtitle) = match (&running.ended, running.report.is_some()) {
            (None, _) => match running.steps.iter().find(|s| s.status == "running") {
                Some(step) => (step.title.as_str().into(), {
                    let (i, total) = running.position;
                    let place = self.with_text("app.run.running", &[("i", &i.to_string()), ("total", &total.to_string())]);
                    format!("{place} · {}", self.text("app.run.hint")).into()
                }),
                None => (self.text("app.run.starting"), self.text("app.run.hint")),
            },
            (Some(_), true) => {
                let (ok, other) = running.counts();
                let counts = [("ok", ok.to_string()), ("other", other.to_string())];
                let about = self.with_text("app.run.done_about", &[("ok", &counts[0].1), ("other", &counts[1].1)]);
                (self.text("app.run.done"), about)
            }
            (Some((Some(STOPPED), _)), false) => (self.text("app.run.stopped"), self.text("app.run.stopped_about")),
            (Some(_), false) => (self.text("app.run.failed"), self.text("app.run.failed_about")),
        };
        progress.set_title(title);
        progress.set_subtitle(subtitle);
        progress.set_running(running.ended.is_none());
        progress.set_stopping(running.stopping);
        progress.set_has_report(running.report.is_some());
        progress.set_question(running.question.as_str().into());
        progress.set_steps(model(running.steps.iter().map(|step| StepItem {
            id: step.id.as_str().into(),
            title: step.title.as_str().into(),
            status: step.status.as_str().into(),
            note: match step.status.as_str() {
                "" | "running" => SharedString::new(),
                status => self.with_text(
                    &format!("app.status.{status}"),
                    &[("seconds", &format!("{:.0}", step.seconds)), ("reason", &step.reason)],
                ),
            },
        })));
        // Newest first: the line that matters is always in sight.
        progress.set_log(model(running.log.iter().rev().map(SharedString::from)));
        self.show_times(app);
    }

    fn open_result(&mut self, app: &App, which: fn(&(String, String)) -> &String) {
        let Some(path) = self.running.as_ref().and_then(|r| r.report.as_ref()).map(which).cloned() else { return };
        if let Err(why) = engine::open(&path) {
            let line = self.open_error(&path, &why).into();
            if let Some(running) = &mut self.running {
                running.say(line);
            }
            self.show_run(app);
        }
    }

    // --- results ---------------------------------------------------------------------------

    /// Reads the saved runs; `note` is shown when they are there.
    fn read_runs(&mut self, app: &App, note: String) {
        let runs = Runs::get(app);
        runs.set_busy(true);
        runs.set_note(self.text("app.runs.working"));
        self.background(
            |engine| engine.json::<Saved>(&["runs", "--json"]),
            move |c, app, result| {
                let mut note = note;
                match result {
                    Ok(saved) => {
                        if note.is_empty() && !saved.unreadable.is_empty() {
                            let count = saved.unreadable.len().to_string();
                            note = c.with_text("app.runs.unreadable", &[("count", &count), ("why", &saved.reasons())]).into();
                        }
                        c.saved = saved;
                    }
                    Err(why) => note = c.with_text("app.error.answer", &[("error", &why)]).into(),
                }
                c.picked.clear();
                Runs::get(app).set_note(note.into());
                Runs::get(app).set_busy(false);
                c.show_runs(app);
            },
        );
    }

    fn show_runs(&self, app: &App) {
        let runs = Runs::get(app);
        runs.set_chosen(self.picked.paths().len() as i32);
        runs.set_items(model(self.saved.runs.iter().map(|run| {
            let level = self.catalog.levels.iter().find(|l| l.id == run.level).map_or(&run.level, |l| &l.title);
            let values = [("level", level.as_str()), ("date", &run.date()), ("ok", &run.ok.to_string()), ("total", &run.total.to_string())];
            RunItem {
                path: run.path.as_str().into(),
                title: run.title().into(),
                about: self.with_text("app.runs.line", &values),
                tag: if run.reference {
                    self.text("app.runs.is_reference")
                } else if !run.complete {
                    self.text("app.runs.incomplete")
                } else {
                    SharedString::new()
                },
                order: self.picked.order(&run.path) as i32,
            }
        })));
    }

    fn open_run(&mut self, app: &App) {
        let Some(path) = self.picked.paths().first().cloned() else { return };
        let report = self.saved.runs.iter().find(|r| r.path == path).and_then(|r| r.report.clone());
        match report {
            Some(report) => {
                if let Err(why) = engine::open(&report) {
                    Runs::get(app).set_note(self.open_error(&report, &why));
                }
            }
            // An interrupted run has no report yet: it is written now, from what was measured.
            None => self.run_command(app, vec!["report".into(), path, "--open".into()], ""),
        }
    }

    /// A command on the picked runs, then the list again with `done` (a key) or the error.
    fn run_command(&mut self, app: &App, args: Vec<String>, done: &'static str) {
        let runs = Runs::get(app);
        runs.set_busy(true);
        runs.set_note(self.text("app.runs.working"));
        self.background(
            move |engine| engine.call(&args.iter().map(String::as_str).collect::<Vec<_>>()),
            move |c, app, result| {
                let note = match result {
                    Ok(_) if done.is_empty() => String::new(),
                    Ok(_) => c.text(done).into(),
                    Err(why) => why,
                };
                c.read_runs(app, note);
            },
        );
    }
}

fn model<T: Clone + 'static>(items: impl Iterator<Item = T>) -> ModelRc<T> {
    ModelRc::new(VecModel::from_iter(items))
}

fn capital(text: &str) -> String {
    let mut letters = text.chars();
    letters.next().map(|first| first.to_uppercase().chain(letters).collect()).unwrap_or_default()
}

/// Centres the window and keeps it inside the free part of the screen (small laptops, large text).
#[cfg(windows)]
fn fit_to_screen(window: &slint::Window) {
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
fn fit_to_screen(_window: &slint::Window) {}

/// The language of the first screens; then the engine says which one it uses.
fn system_language() -> &'static str {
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
