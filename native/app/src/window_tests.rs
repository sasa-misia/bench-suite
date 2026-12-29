//! Tests of the window as a user meets it: the keyboard, small sizes, choices that appear only on
//! some PCs. No screen is needed (Slint's testing backend).

use std::cell::RefCell;
use std::collections::BTreeSet;
use std::rc::Rc;

use i_slint_backend_testing::{ElementHandle, init_no_event_loop};
use slint::platform::{Key, WindowEvent};
use slint::{ComponentHandle, Global, LogicalSize, ModelRc, SharedString, VecModel};

use crate::controller::refill;
use crate::{App, ChipItem, LevelItem, ModuleItem, Progress, RunItem, Runs, Setup, Shell, TestItem, Tr};

/// The smallest window the app allows (min-width and min-height in app.slint).
const SMALLEST: LogicalSize = LogicalSize { width: 860.0, height: 540.0 };

fn list<T: Clone + 'static>(items: impl IntoIterator<Item = T>) -> ModelRc<T> {
    ModelRc::new(VecModel::from_iter(items))
}

fn chip(value: &str, checked: bool) -> ChipItem {
    ChipItem { value: value.into(), text: value.into(), checked }
}

/// The first page with one level, one module and its test, at the smallest size.
fn first_page() -> App {
    init_no_event_loop();
    let app = App::new().unwrap();
    let setup = Setup::get(&app);
    setup.set_levels(list([LevelItem { id: "quick".into(), title: "Quick".into(), ..LevelItem::default() }]));
    setup.set_modules(list([ModuleItem { id: "cpu".into(), title: "CPU".into(), count: "1/1".into(), state: 2 }]));
    setup.set_tests(list([TestItem { id: "cpu.a".into(), title: "Test A".into(), enabled: true, ..TestItem::default() }]));
    setup.set_shown("cpu".into());
    setup.set_can_start(true);
    let shell = Shell::get(&app);
    shell.set_ready(true);
    shell.set_languages(list(["en", "it", "auto"].map(SharedString::from)));
    shell.set_page("setup".into());
    app.window().set_size(SMALLEST);
    app.show().unwrap();
    app
}

fn press(app: &App, key: impl Into<SharedString>) {
    let text = key.into();
    app.window().dispatch_event(WindowEvent::KeyPressed { text: text.clone() });
    app.window().dispatch_event(WindowEvent::KeyReleased { text });
}

/// Tab after Tab over the whole page, pressing `key` at every stop: what was done, in order.
fn walk(key: Key) -> Vec<String> {
    let app = first_page();
    let done = Rc::new(RefCell::new(Vec::new()));
    let note = |what: &'static str| {
        let done = done.clone();
        move |id: SharedString| done.borrow_mut().push(format!("{what} {id}"))
    };
    let setup = Setup::get(&app);
    setup.on_pick_level(note("level"));
    setup.on_show(note("show"));
    setup.on_toggle_module(note("module"));
    setup.on_toggle_test(note("test"));
    let (all, start) = (note("all"), note("start"));
    setup.on_select_all(move |on| all(if on { "on" } else { "off" }.into()));
    setup.on_start(move || start(SharedString::new()));
    Shell::get(&app).on_go(note("page"));
    Shell::get(&app).on_set_language(note("language"));
    for _ in 0..20 {
        press(&app, Key::Tab);
        press(&app, key);
    }
    let done = done.borrow();
    done.clone()
}

#[test]
fn everything_on_the_first_page_can_be_done_with_the_keyboard() {
    let done = walk(Key::Return);
    for what in [
        "page setup", "page runs", "page about", "language en", "language it", "language auto", "level quick", "all on", "all off",
        "show cpu", "show options", "test cpu.a", "start ",
    ] {
        assert!(done.iter().any(|d| d == what), "{what:?} is missing: {done:?}");
    }
    assert!(!done.iter().any(|d| d == "page run"), "the page of a run that is not there: {done:?}");
}

#[test]
fn space_ticks_a_module_that_enter_opens() {
    let done = walk(Key::Space);
    assert!(done.iter().any(|d| d == "module cpu") && !done.iter().any(|d| d == "show cpu"), "{done:?}");
}

#[test]
fn the_keyboard_keeps_its_place_when_a_choice_changes_the_page() {
    let app = first_page();
    let ticked = Rc::new(RefCell::new(Vec::new()));
    let (seen, window) = (ticked.clone(), app.as_weak());
    Setup::get(&app).on_toggle_module(move |id| {
        seen.borrow_mut().push(id);
        let app = window.unwrap();
        let setup = Setup::get(&app);
        let state = if seen.borrow().len() % 2 == 0 { 2 } else { 0 };
        let row = ModuleItem { id: "cpu".into(), title: "CPU".into(), count: "".into(), state };
        setup.set_modules(refill(setup.get_modules(), std::iter::once(row)));
    });
    for _ in 0..20 {
        press(&app, Key::Tab);
        press(&app, Key::Space);
        if !ticked.borrow().is_empty() {
            break;
        }
    }
    press(&app, Key::Space);
    assert_eq!(ticked.borrow().len(), 2);
}

#[test]
fn no_results_is_said_only_after_looking() {
    init_no_event_loop();
    let app = App::new().unwrap();
    Shell::get(&app).set_page("runs".into());
    Tr::get(&app).on_t(|key, _| key);
    app.show().unwrap();
    let said = || ElementHandle::find_by_accessible_label(&app, "app.runs.empty").next().is_some();
    let runs = Runs::get(&app);
    runs.set_busy(true);
    assert!(!said());
    runs.set_busy(false);
    assert!(!said(), "nothing was read: the list is not known to be empty");
    runs.set_none(true);
    assert!(said());
}

/// The top of the highest element of these kinds.
fn top(app: &App, kinds: &[&str]) -> f32 {
    let found = kinds.iter().flat_map(|kind| ElementHandle::find_by_element_type_name(app, kind));
    let highest = found.map(|e| e.absolute_position().y).fold(f32::INFINITY, f32::min);
    assert!(highest.is_finite(), "no {kinds:?}");
    highest
}

#[test]
fn every_page_starts_right_under_its_title() {
    let app = first_page();
    Tr::get(&app).on_t(|key, _| key);
    Runs::get(&app).set_none(true);
    // What the page had before the line under its title: 24 of edge, 32 of title, 14 of space; one
    // line of text more in the results. A run in progress has no title.
    for (page, kinds, limit) in [
        ("setup", ["LevelCard"], 72.0), ("runs", ["Card"], 105.0), ("about", ["Card"], 72.0), ("run", ["Card"], 26.0),
    ] {
        Shell::get(&app).set_page(page.into());
        for (width, height) in [(860.0, 540.0), (1120.0, 760.0), (1120.0, 1600.0), (2560.0, 1400.0)] {
            app.window().set_size(LogicalSize::new(width, height));
            let start = top(&app, &kinds);
            assert!(start <= limit, "{page} at {width}x{height}: the first card starts at {start}");
        }
    }
}

#[test]
fn the_list_of_the_modules_keeps_its_rows() {
    let app = first_page();
    let row = |i: i32| ModuleItem { id: format!("m{i}").into(), title: format!("M{i}").into(), count: "1/1".into(), state: 2 };
    Setup::get(&app).set_modules(list((0..14).map(row)));
    Tr::get(&app).on_t(|key, _| key);
    for (width, height, rows) in [(860.0, 540.0, 3), (1120.0, 760.0, 8)] {
        app.window().set_size(LogicalSize::new(width, height));
        let end = ElementHandle::find_by_accessible_label(&app, "app.setup.options ").next().unwrap().absolute_position().y;
        let whole = |i: &i32| {
            let found = ElementHandle::find_by_accessible_label(&app, &format!("M{i} 1/1")).next();
            found.is_some_and(|e| e.absolute_position().y + e.size().height <= end)
        };
        let seen = (0..14).filter(whole).count();
        assert!(seen >= rows, "{seen} rows at {width}x{height}");
    }
}

#[test]
fn every_text_field_has_the_same_height() {
    let app = first_page();
    app.window().set_size(LogicalSize::new(1120.0, 1800.0));
    Setup::get(&app).set_shown("options".into());
    let heights: Vec<f32> = ElementHandle::find_by_element_type_name(&app, "Entry").map(|e| e.size().height).collect();
    assert!(heights.len() >= 5 && heights.iter().all(|h| (h - heights[0]).abs() < 0.1), "{heights:?}");
}

#[test]
fn the_details_follow_the_last_line() {
    init_no_event_loop();
    let app = App::new().unwrap();
    let progress = Progress::get(&app);
    Shell::get(&app).set_page("run".into());
    app.window().set_size(SMALLEST);
    app.show().unwrap();
    let bottom = |lines: usize| {
        progress.set_log((0..lines).map(|i| format!("line {i}")).collect::<Vec<_>>().join("\n").into());
        slint::platform::update_timers_and_animations();
        let text = progress.get_log();
        let shown = ElementHandle::find_by_accessible_label(&app, &text).next().expect("the details are shown");
        shown.absolute_position().y + shown.size().height
    };
    assert!(bottom(2) < SMALLEST.height);
    let end = bottom(200);
    assert!(end > 0.0 && end < SMALLEST.height, "the last line is at {end}");
}

/// Every element with this label is inside the window, from side to side.
fn assert_inside(app: &App, label: &str) {
    let found: Vec<ElementHandle> = ElementHandle::find_by_accessible_label(app, label).collect();
    assert!(!found.is_empty(), "{label} is not shown");
    for element in found {
        let right = element.absolute_position().x + element.size().width;
        assert!(right <= SMALLEST.width, "{label} ends at {right}");
    }
}

#[test]
fn many_drives_and_long_gpu_names_fit_in_the_smallest_window() {
    let app = first_page();
    // As narrow as it gets, but tall: what is scrolled out of sight cannot be found.
    app.window().set_size(LogicalSize { height: 2000.0, ..SMALLEST });
    let setup = Setup::get(&app);
    let drives = ["C:\\", "D:\\", "E:\\", "F:\\", "G:\\", "H:\\", "I:\\", "P:\\"];
    let gpus = ["Main: NVIDIA GeForce RTX 5070 Laptop GPU", "AMD Radeon(TM) 890M Graphics (integrated)", "All"];
    setup.set_drives(list(drives.map(|d| chip(d, false))));
    setup.set_gpus(list(gpus.map(|g| chip(g, false))));
    setup.set_shown("options".into());
    for label in drives.into_iter().chain(gpus) {
        assert_inside(&app, label);
    }
}

#[test]
fn a_gpu_is_asked_for_only_when_there_is_a_choice() {
    let app = first_page();
    app.window().set_size(LogicalSize::new(1120.0, 760.0)); // a smaller one has to be scrolled
    let setup = Setup::get(&app);
    setup.set_shown("options".into());
    let shown = || ElementHandle::find_by_accessible_label(&app, "Iris").next().is_some();
    assert!(!shown());
    let picked = Rc::new(RefCell::new(String::new()));
    let seen = picked.clone();
    setup.on_pick_gpu(move |value| *seen.borrow_mut() = value.into());
    setup.set_gpus(list([chip("Main: RTX", true), chip("Iris", false), chip("All", false)]));
    assert!(shown());
    ElementHandle::find_by_accessible_label(&app, "Iris").next().unwrap().invoke_accessible_default_action();
    assert_eq!(*picked.borrow(), "Iris");
}

#[test]
fn a_control_switched_off_ignores_the_keys_even_with_the_focus() {
    let app = first_page();
    let started = Rc::new(RefCell::new(0));
    let seen = started.clone();
    let setup = Setup::get(&app);
    setup.on_start(move || *seen.borrow_mut() += 1);
    for _ in 0..20 {
        press(&app, Key::Tab);
        press(&app, Key::Return);
        if *started.borrow() > 0 {
            break;
        }
    }
    setup.set_can_start(false);
    press(&app, Key::Return);
    press(&app, Key::Space);
    assert_eq!(*started.borrow(), 1);
    setup.set_can_start(true);
    app.window().dispatch_event(WindowEvent::KeyPressRepeated { text: Key::Return.into() });
    assert_eq!(*started.borrow(), 1, "a key held down");
}

#[test]
fn every_saved_run_can_be_reached_with_the_keyboard() {
    init_no_event_loop();
    let app = App::new().unwrap();
    Shell::get(&app).set_page("runs".into());
    let run = |i: i32| RunItem { path: format!("{i}").into(), title: "PC".into(), ..RunItem::default() };
    Runs::get(&app).set_items(list((0..40).map(run)));
    let seen = Rc::new(RefCell::new(BTreeSet::new()));
    let reached = seen.clone();
    Runs::get(&app).on_toggle(move |path| { reached.borrow_mut().insert(path.to_string()); });
    app.window().set_size(SMALLEST);
    app.show().unwrap();
    for _ in 0..60 {
        press(&app, Key::Tab);
        press(&app, Key::Return);
    }
    assert_eq!(seen.borrow().len(), 40);
}

#[test]
fn the_details_open_at_the_end_and_move_with_the_keys() {
    init_no_event_loop();
    let app = App::new().unwrap();
    let log = (0..200).map(|i| format!("line {i}")).collect::<Vec<_>>().join("\n");
    Progress::get(&app).set_log(log.as_str().into());
    app.window().set_size(SMALLEST);
    Shell::get(&app).set_page("run".into()); // the page is built with the text already there
    app.show().unwrap();
    slint::platform::update_timers_and_animations();
    let top = || ElementHandle::find_by_accessible_label(&app, &log).next().unwrap().absolute_position().y;
    let opened = top();
    assert!(opened < 0.0, "it opens at {opened}");
    for _ in 0..20 {
        press(&app, Key::Tab);
        press(&app, Key::Home);
        if top() > 0.0 {
            return;
        }
    }
    panic!("Home never reached the details");
}

#[test]
fn choosing_an_audio_device_leaves_the_keyboard_on_the_choice() {
    let app = first_page();
    app.window().set_size(LogicalSize::new(1120.0, 1600.0));
    let setup = Setup::get(&app);
    setup.set_shown("options".into());
    setup.set_audio_outputs(list([chip("None", true), chip("Realtek", false)]));
    let picked = Rc::new(RefCell::new(Vec::new()));
    let (seen, window) = (picked.clone(), app.as_weak());
    setup.on_pick_audio(move |value| {
        Setup::get(&window.unwrap()).set_audio_device(value.clone());
        seen.borrow_mut().push(value.to_string());
    });
    for _ in 0..40 {
        press(&app, Key::Tab);
        press(&app, Key::Space);
        if picked.borrow().iter().any(|p| p == "Realtek") {
            break;
        }
    }
    let before = picked.borrow().len();
    press(&app, Key::Space);
    assert_eq!(picked.borrow().len(), before + 1, "{:?}", picked.borrow());
}
