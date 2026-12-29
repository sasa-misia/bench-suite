//! What the user reads when something does not go as planned.

use super::*;

fn window() -> (App, Controller) {
    i_slint_backend_testing::init_no_event_loop();
    let app = App::new().unwrap();
    let controller = Controller::new(&app, Rc::new(RefCell::new(Texts::new("en"))));
    (app, controller)
}

/// What the run page says after a run that ended with this code, one test done or none.
fn after(code: i32, done: bool) -> (String, String) {
    let (app, mut c) = window();
    let mut running = Running::new(HashMap::new(), Instant::now());
    if done {
        for event in [
            r#"{"event": "plan", "tests": [{"id": "a", "title": "A"}, {"id": "b", "title": "B"}]}"#,
            r#"{"event": "test_done", "id": "a", "status": "ok", "reason": "", "seconds": 1.0}"#,
        ] {
            running.event(serde_json::from_str(event).unwrap(), Instant::now());
        }
    }
    c.running = Some(running);
    c.end_run(&app, Some(code), "");
    let progress = Progress::get(&app);
    (progress.get_title().into(), progress.get_subtitle().into())
}

#[test]
fn a_no_before_the_first_test_is_not_a_failure() {
    let texts = Texts::new("en");
    assert_eq!(after(DECLINED, false), (texts.get("app.run.declined"), texts.get("app.run.declined_about")));
}

#[test]
fn a_stopped_run_says_where_its_results_are() {
    assert_eq!(after(STOPPED, true).1, Texts::new("en").get("app.run.stopped_about"));
}

#[test]
fn a_run_stopped_before_a_result_promises_none() {
    assert_eq!(after(STOPPED, false).1, Texts::new("en").get("app.run.stopped_empty"));
}

#[test]
fn results_that_cannot_be_read_are_not_no_results() {
    let (app, mut c) = window();
    let runs = Runs::get(&app);
    c.runs_read(&app, String::new(), Err("disk gone".into()));
    assert!(!runs.get_none() && !runs.get_busy() && runs.get_note().contains("disk gone"));
    let broken = r#"{"runs": [], "unreadable": [{"path": "x", "why": "cut off"}]}"#;
    c.runs_read(&app, String::new(), Ok(serde_json::from_str(broken).unwrap()));
    assert!(!runs.get_none() && runs.get_note().contains("cut off"));
    c.runs_read(&app, String::new(), Ok(Saved::default()));
    assert!(runs.get_none());
}

#[test]
fn a_first_start_that_fails_says_what_is_needed_and_why() {
    let (app, mut c) = window();
    c.fail(&app, Trouble { key: "app.error.first", params: Vec::new(), detail: "no such host".into() });
    let shell = Shell::get(&app);
    assert_eq!(shell.get_error(), Texts::new("en").get("app.error.first").as_str());
    assert_eq!(shell.get_error_detail(), "no such host");
}

#[test]
fn a_language_chosen_before_the_engine_is_there_is_kept_to_be_saved() {
    let (app, mut c) = window();
    c.set_language(&app, "it".into());
    assert_eq!(Shell::get(&app).get_language(), "it");
    assert_eq!(c.wanted_language.as_deref(), Some("it"));
    c.set_language(&app, "auto".into());
    assert_eq!((Shell::get(&app).get_language(), c.texts.borrow().lang()), ("auto".into(), system_language()));
    assert_eq!(c.wanted_language.as_deref(), Some("auto"));
}

#[test]
fn the_languages_are_offered_in_order_and_the_saved_choice_is_marked() {
    let (app, mut c) = window();
    let shell = Shell::get(&app);
    assert_eq!(shell.get_languages().iter().collect::<Vec<_>>(), ["en", "it", "auto"]);
    c.use_catalog(&app, Catalog { lang: "it".into(), lang_saved: "auto".into(), ..Catalog::default() });
    assert_eq!((shell.get_language(), c.texts.borrow().lang()), ("auto".into(), "it"));
    c.use_catalog(&app, Catalog { lang: "it".into(), lang_saved: "it".into(), ..Catalog::default() });
    assert_eq!(shell.get_language(), "it");
}

#[test]
fn a_stopped_run_does_not_look_finished() {
    let (app, mut c) = window();
    let run = r#"{"unreadable": [], "runs": [{"path": "a", "host": "PC", "level": "quick", "label": "", "started_at": "2026-12-29T11:35:05",
        "complete": false, "ok": 3, "total": 5, "reference": false, "report": null}]}"#;
    c.runs_read(&app, String::new(), Ok(serde_json::from_str(run).unwrap()));
    let about = Runs::get(&app).get_items().row_data(0).unwrap().about;
    assert!(about.ends_with("tests done before the stop: 5"), "{about}");
}

#[test]
fn a_state_of_the_pc_that_cannot_be_read_is_said() {
    let (app, c) = window();
    c.pc_unknown(&app);
    c.pc_read(&app, Err("no answer".into()));
    let shell = Shell::get(&app);
    assert_eq!(shell.get_pc_title(), Texts::new("en").get("app.pc.unknown").as_str());
    assert!(shell.get_pc_about().contains("no answer"));
}

#[test]
fn the_devices_found_follow_the_language() {
    let (app, mut c) = window();
    c.devices = Some(Devices::failed("driver lost"));
    c.use_catalog(&app, Catalog { lang: "it".into(), lang_saved: "it".into(), ..Catalog::default() });
    let setup = Setup::get(&app);
    let italian = Texts::new("it").with("app.option.unreadable", &[("error", "driver lost")]);
    assert!(!setup.get_looking() && setup.get_audio_note() == italian.as_str());
}
