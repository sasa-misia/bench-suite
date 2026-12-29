//! Connects the window with the engine. All the state lives on the window's thread; slow calls run
//! on their own thread and come back with `on_ui`.

use std::cell::RefCell;
use std::collections::HashMap;
use std::io::ErrorKind;
use std::rc::Rc;
use std::thread;
use std::time::{Duration, Instant};

use slint::{CloseRequestResponse, ComponentHandle, Global, Model, ModelRc, SharedString, Timer, TimerMode, VecModel};

use crate::choice::{Catalog, Choice, Minutes, Pc, Test, all};
use crate::devices::{Devices, Entry, Offer};
use crate::engine::{self, Engine, Run};
use crate::runs::{Picked, Saved};
use crate::running::Running;
use crate::system::{fit_to_screen, system_language, use_exe_icons};
use crate::texts::{AUTO, LANGUAGES, Texts};
use crate::{
    App, ChipItem, LevelItem, ModuleItem, Progress, RunItem, Runs, Setup, Shell, StepItem, TestItem, Tr, project,
};

mod results;

const TICK: Duration = Duration::from_millis(500);
/// Between two requests to end, once the window is closed; and the longest wait before the process
/// ends anyway. The engine tidies up in its own process, whatever happens to this one.
const QUIT_AGAIN: Duration = Duration::from_millis(200);
const QUIT_AT_LAST: Duration = Duration::from_secs(5);
/// Exit code of the engine after a stop (the shells' 128 + SIGINT).
const STOPPED: i32 = 130;
/// Exit code of the engine after a No to "very little free memory, start anyway?".
const DECLINED: i32 = 3;
const FIRST_LEVEL: &str = "quick";

/// What the first page says until the tests are there. Keys and not texts: the language can change
/// while it is shown.
#[derive(Default)]
struct Loading {
    key: &'static str,
    /// The last line of the launcher.
    detail: String,
    error: Option<Trouble>,
}

struct Trouble {
    key: &'static str,
    params: Vec<(&'static str, String)>,
    detail: String,
}

struct Controller {
    app: slint::Weak<App>,
    texts: Rc<RefCell<Texts>>,
    engine: Option<Engine>,
    loading: Loading,
    /// `LANGUAGES` or `AUTO`, as saved by the engine.
    language: String,
    /// Chosen before the engine was there to save it.
    wanted_language: Option<String>,
    catalog: Catalog,
    /// `None`: still looking.
    devices: Option<Devices>,
    /// Asked and not answered yet: a second listing would load the audio drivers twice at once.
    looking: bool,
    choice: Choice,
    shown: String,
    running: Option<Running>,
    process: Option<Run>,
    saved: Saved,
    picked: Picked,
    timer: Timer,
    /// Its own timer: the end of a run stops the other one.
    closing: Timer,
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
    CONTROLLER.set(Some(Controller::new(&app, texts)));
    connect(&app);
    app.window().on_close_requested(|| {
        with(|c, _| c.close());
        CloseRequestResponse::HideWindow
    });
    with(Controller::load);
    fit_to_screen(app.window());
    app.show()?;
    Timer::single_shot(Duration::from_millis(100), use_exe_icons); // the window opens with the event loop
    slint::run_event_loop()?;
    CONTROLLER.set(None); // closes the input of a run in progress: the engine stops and tidies up
    Ok(())
}

fn connect(app: &App) {
    let shell = Shell::get(app);
    shell.on_retry(|| with(Controller::load));
    shell.on_rescaled(use_exe_icons);
    shell.on_refresh(|| with(Controller::measure_pc));
    shell.on_set_language(|lang| with(|c, app| c.set_language(app, lang.into())));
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
    setup.on_pick_audio(|value| {
        with(|_, app| Setup::get(app).set_audio_device(value)); // the text field says it too
        edit(|_| {});
    });
    setup.on_look_again(|| with(Controller::read_devices));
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
    fn new(app: &App, texts: Rc<RefCell<Texts>>) -> Self {
        let offered = LANGUAGES.into_iter().chain([AUTO]).map(SharedString::from);
        Shell::get(app).set_languages(ModelRc::new(VecModel::from_iter(offered)));
        Self {
            app: app.as_weak(),
            texts,
            engine: None,
            loading: Loading::default(),
            language: AUTO.into(),
            wanted_language: None,
            catalog: Catalog::default(),
            devices: None,
            looking: false,
            choice: Choice { level: FIRST_LEVEL.into(), ..Choice::default() },
            shown: String::new(),
            running: None,
            process: None,
            saved: Saved::default(),
            picked: Picked::default(),
            timer: Timer::default(),
            closing: Timer::default(),
        }
    }

    /// Stops a run at once and ends the app. Slint ends its loop with one message, sent when the
    /// window hides: seen lost once (2026-12-29), with the run going on behind no window.
    fn close(&mut self) {
        self.process = None; // closes its input: the engine stops and tidies up
        self.closing.start(TimerMode::Repeated, QUIT_AGAIN, || {
            let _ = slint::quit_event_loop(); // fails only when the loop has already ended
        });
        thread::spawn(|| {
            thread::sleep(QUIT_AT_LAST);
            std::process::exit(0);
        });
    }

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
        Shell::get(app).set_page("loading".into());
        self.loading = Loading { key: "app.loading.catalog", ..Loading::default() };
        self.show_loading(app);
        thread::spawn(|| {
            let found = std::env::current_exe()
                .map_err(|e| (std::path::PathBuf::new(), e))
                .and_then(|exe| project::locate(&exe));
            let engine = match found {
                Ok(root) => Engine::new(root),
                Err((folder, e)) => {
                    return on_ui(move |c, app| {
                        let params = vec![("folder", folder.display().to_string()), ("error", e.to_string())];
                        let key = if e.kind() == ErrorKind::ResourceBusy { "app.error.in_use" } else { "app.error.unpack" };
                        c.fail(app, Trouble { key, params, detail: String::new() });
                    });
                }
            };
            let first = !engine.is_ready();
            if first {
                on_ui(|c, app| {
                    c.loading.key = "app.loading.first";
                    c.show_loading(app);
                });
            }
            let prepared = engine.prepare(|line| {
                on_ui(move |c, app| {
                    c.loading.detail = line;
                    c.show_loading(app);
                });
            });
            on_ui(move |c, app| match prepared {
                Ok(()) => {
                    c.engine = Some(engine);
                    let lang = c.wanted_language.take();
                    c.read_catalog(app, lang);
                }
                // The first start downloads everything: without a network it cannot succeed. Which
                // of the two it was is in the details, in the words of the launcher.
                Err(detail) if first => c.fail(app, Trouble { key: "app.error.first", params: Vec::new(), detail }),
                Err(why) => {
                    let params = vec![("error", why)];
                    c.fail(app, Trouble { key: "app.error.engine", params, detail: String::new() });
                }
            });
        });
    }

    fn fail(&mut self, app: &App, trouble: Trouble) {
        self.loading.error = Some(trouble);
        self.show_loading(app);
    }

    fn show_loading(&self, app: &App) {
        let shell = Shell::get(app);
        shell.set_language(self.language.as_str().into());
        shell.set_loading(self.text(self.loading.key));
        shell.set_loading_detail(self.loading.detail.as_str().into());
        let (error, detail) = self.loading.error.as_ref().map_or_else(Default::default, |t| {
            let params: Vec<(&str, &str)> = t.params.iter().map(|(name, value)| (*name, value.as_str())).collect();
            (self.with_text(t.key, &params), t.detail.as_str().into())
        });
        shell.set_error(error);
        shell.set_error_detail(detail);
    }

    /// The engine saves the language and gives its texts; before it is there, the app's own change.
    fn set_language(&mut self, app: &App, lang: String) {
        if self.engine.is_some() {
            return self.read_catalog(app, Some(lang));
        }
        self.use_language(app, if lang == AUTO { system_language() } else { &lang });
        self.language.clone_from(&lang);
        self.wanted_language = Some(lang);
        self.show_loading(app);
    }

    fn use_language(&self, app: &App, lang: &str) {
        self.texts.borrow_mut().set(lang);
        let texts = Tr::get(app);
        texts.set_lang(texts.get_lang() + 1); // every text of the window is asked for again
    }

    /// Reads tests and state of the PC again; with a language, saves it first.
    fn read_catalog(&mut self, app: &App, lang: Option<String>) {
        let shell = Shell::get(app);
        self.loading = Loading { key: "app.loading.catalog", ..Loading::default() };
        self.show_loading(app);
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
                    let params = vec![("error", why)];
                    c.fail(app, Trouble { key: "app.error.answer", params, detail: String::new() });
                    Shell::get(app).set_page("loading".into());
                }
            },
        );
    }

    fn use_catalog(&mut self, app: &App, catalog: Catalog) {
        self.catalog = catalog;
        self.use_language(app, &self.catalog.lang);
        self.language.clone_from(&self.catalog.lang_saved);
        if !self.catalog.modules.iter().any(|m| m.id == self.shown) && self.shown != "options" {
            self.shown = self.catalog.modules.first().map(|m| m.id.clone()).unwrap_or_default();
        }
        let shell = Shell::get(app);
        shell.set_language(self.language.as_str().into());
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
            |c, app, result| {
                c.pc_read(app, result);
                // Only now, because asking the drivers loads the CPU. Kept when the language changes.
                if c.devices.is_none() && c.running.as_ref().is_none_or(|r| r.ended.is_some()) {
                    c.read_devices(app);
                }
            },
        );
    }

    fn pc_read(&self, app: &App, result: Result<Pc, String>) {
        match result {
            Ok(pc) => self.show_pc(app, &pc),
            Err(why) => {
                let shell = Shell::get(app);
                shell.set_pc_title(self.text("app.pc.unknown"));
                shell.set_pc_about(self.with_text("app.error.answer", &[("error", &why)]));
            }
        }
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

    /// Asking the drivers takes seconds: the page does not wait for it either.
    fn read_devices(&mut self, app: &App) {
        if std::mem::replace(&mut self.looking, true) {
            return;
        }
        self.devices = None;
        self.show_devices(&Setup::get(app));
        self.background(
            |engine| engine.json::<Devices>(&["devices", "--json"]),
            |c, app, result| {
                let devices = result.unwrap_or_else(|why| Devices::failed(&why));
                devices.forget_missing(&mut c.choice.options);
                c.devices = Some(devices);
                c.looking = false;
                c.show_setup(app);
            },
        );
    }

    fn show_devices(&self, setup: &Setup) {
        setup.set_looking(self.devices.is_none());
        let Some(devices) = &self.devices else { return };
        let (options, texts) = (&self.choice.options, self.texts.borrow());
        let chips = |shown: ModelRc<ChipItem>, offer: Offer| {
            let chip = |e: Entry| ChipItem { value: e.value.into(), text: e.text.into(), checked: e.checked };
            (refill(shown, offer.entries.into_iter().map(chip)), SharedString::from(offer.note))
        };
        let (gpus, note) = chips(setup.get_gpus(), devices.gpus(options, &texts));
        setup.set_gpus(gpus);
        setup.set_gpus_note(note);
        let (drives, note) = chips(setup.get_drives(), devices.drives(options, &texts));
        setup.set_drives(drives);
        setup.set_drives_note(note);
        let (audio, note) = chips(setup.get_audio_outputs(), devices.audio(options, &texts));
        setup.set_audio_outputs(audio);
        setup.set_audio_note(note);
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
        setup.set_levels(refill(setup.get_levels(), catalog.levels.iter().map(|level| LevelItem {
            id: level.id.as_str().into(),
            title: capital(&level.title).into(),
            about: self.text(&format!("app.level.{}", level.id)),
            minutes: self.time(choice.minutes(catalog, &level.id)),
        })));
        setup.set_modules(refill(setup.get_modules(), catalog.modules.iter().map(|module| {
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
            setup.set_tests(refill(setup.get_tests(), module.tests.iter().map(|test| TestItem {
                id: test.id.as_str().into(),
                title: test.title.as_str().into(),
                about: test.what.as_str().into(),
                note: self.test_note(test),
                checked: choice.chosen(test),
                enabled: choice.possible(test),
            })));
        }
        self.show_devices(&setup);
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
        if self.devices.is_none() {
            self.read_devices(app); // it had waited, not to disturb the tests
        }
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
            (Some((Some(STOPPED), _)), false) => {
                let about = if running.steps.iter().all(|s| s.status.is_empty()) { "app.run.stopped_empty" } else { "app.run.stopped_about" };
                (self.text("app.run.stopped"), self.text(about))
            }
            (Some((Some(DECLINED), _)), false) => (self.text("app.run.declined"), self.text("app.run.declined_about")),
            (Some(_), false) => (self.text("app.run.failed"), self.text("app.run.failed_about")),
        };
        progress.set_title(title);
        progress.set_subtitle(subtitle);
        progress.set_running(running.ended.is_none());
        progress.set_stopping(running.stopping);
        progress.set_has_report(running.report.is_some());
        progress.set_question(running.question.as_str().into());
        progress.set_steps(refill(progress.get_steps(), running.steps.iter().map(|step| StepItem {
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
        progress.set_log(running.log.iter().map(String::as_str).collect::<Vec<_>>().join("\n").into());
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
}

/// New content for the rows on screen. A new model would build every row again, and the keyboard
/// would lose its place at each key: the model is replaced only when the number of rows changes.
pub fn refill<T: Clone + PartialEq + 'static>(shown: ModelRc<T>, items: impl Iterator<Item = T>) -> ModelRc<T> {
    let items: Vec<T> = items.collect();
    if shown.row_count() != items.len() {
        return ModelRc::new(VecModel::from(items));
    }
    for (row, item) in items.into_iter().enumerate() {
        if shown.row_data(row).as_ref() != Some(&item) {
            shown.set_row_data(row, item);
        }
    }
    shown
}

fn capital(text: &str) -> String {
    let mut letters = text.chars();
    letters.next().map(|first| first.to_uppercase().chain(letters).collect()).unwrap_or_default()
}

#[cfg(test)]
mod gallery;
#[cfg(test)]
mod tests;
