//! Every page of the window as a picture, to look at after a change of the look: both themes, both
//! languages, three sizes. Run by `scripts/build_app.py --pages FOLDER`, which leaves in that folder
//! what the engine says of this PC; the runs and the state of the PC are made up here.

use std::path::Path;

use slint::platform::software_renderer::{MinimalSoftwareWindow, RepaintBufferType};
use slint::platform::{Platform, WindowAdapter};
use slint::{PhysicalSize, PlatformError, Rgb8Pixel};

use super::*;
use crate::Theme;

const SCALE: f32 = 1.5;
const SIZES: [(&str, f32, f32); 3] = [("minimum", 860.0, 540.0), ("default", 1120.0, 760.0), ("maximised", 1720.0, 980.0)];
const PC: &str = r#"{"level": "warning", "ram_available_gb": 2.7, "ram_total_gb": 17.0, "cpu_pct": 21.0, "on_battery": false}"#;
const RUNS: &str = r#"{"unreadable": [], "runs": [
    {"path": "c", "host": "Example", "level": "quick", "label": "studio", "started_at": "2026-12-29T12:19:05", "complete": true, "ok": 27, "total": 28, "reference": true, "report": "x"},
    {"path": "b", "host": "Example", "level": "quick", "label": "", "started_at": "2026-12-29T11:35:05", "complete": false, "ok": 1, "total": 1, "reference": false, "report": null},
    {"path": "a", "host": "Example", "level": "standard", "label": "", "started_at": "2026-12-28T10:02:05", "complete": true, "ok": 30, "total": 30, "reference": false, "report": "x"}]}"#;

struct Headless(Rc<MinimalSoftwareWindow>, Instant);

impl Platform for Headless {
    fn create_window_adapter(&self) -> Result<Rc<dyn WindowAdapter>, PlatformError> {
        Ok(self.0.clone())
    }
    fn duration_since_start(&self) -> Duration {
        self.1.elapsed()
    }
}

/// An uncompressed picture (BMP): no library is needed to write it.
fn save(path: &Path, size: PhysicalSize, pixels: &[Rgb8Pixel]) {
    let row = (size.width as usize * 3).div_ceil(4) * 4;
    let body = row * size.height as usize;
    let mut out = b"BM".to_vec();
    for number in [54 + body as u32, 0, 54, 40, size.width, size.height] {
        out.extend(number.to_le_bytes());
    }
    out.extend([1, 0, 24, 0]);
    out.extend([0; 24]);
    for line in pixels.chunks(size.width as usize).rev() {
        let start = out.len();
        out.extend(line.iter().flat_map(|p| [p.b, p.g, p.r]));
        out.resize(start + row, 0);
    }
    std::fs::write(path, out).unwrap();
}

fn a_run(c: &mut Controller, app: &App) {
    let tests: Vec<_> = all(&c.catalog).take(8).map(|t| serde_json::json!({"id": t.id, "title": t.title})).collect();
    let mut running = Running::new(HashMap::new(), Instant::now());
    let mut events = vec![serde_json::json!({"event": "plan", "folder": "x", "tests": tests})];
    for (i, status) in ["ok", "ok", "skipped", "failed"].into_iter().enumerate() {
        events.push(serde_json::json!({"event": "test_done", "id": tests[i]["id"], "status": status, "reason": "Example", "seconds": 21.0}));
    }
    events.push(serde_json::json!({"event": "test_start", "id": tests[4]["id"], "i": 5, "total": 8, "remaining_min": 9.0}));
    events.extend((0..30).map(|i| serde_json::json!({"event": "say", "text": format!("[{i}/30] Example 12.3 s")})));
    for event in events {
        running.event(serde_json::from_value(event).unwrap(), Instant::now());
    }
    c.running = Some(running);
    c.show_run(app);
}

#[test]
#[ignore = "writes pictures to look at"]
fn every_page() {
    let folder = std::env::var("BENCH_PAGES").expect("run by scripts/build_app.py --pages");
    let folder = Path::new(&folder);
    let read = |name: String| std::fs::read_to_string(folder.join(name)).unwrap();
    let window = MinimalSoftwareWindow::new(RepaintBufferType::NewBuffer);
    slint::platform::set_platform(Box::new(Headless(window.clone(), Instant::now()))).unwrap();
    let app = App::new().unwrap();
    let texts = Rc::new(RefCell::new(Texts::new("en")));
    let source = texts.clone();
    Tr::get(&app).on_t(move |key, _| source.borrow().get(&key).into());
    let mut c = Controller::new(&app, texts);
    window.dispatch_event(slint::platform::WindowEvent::ScaleFactorChanged { scale_factor: SCALE });
    app.show().unwrap();
    window.dispatch_event(slint::platform::WindowEvent::WindowActiveChanged(true));
    let shell = Shell::get(&app);
    c.loading.key = "app.loading.first";
    for lang in ["en", "it"] {
        c.use_language(&app, lang);
        c.loading.error = None;
        c.show_loading(&app);
        shell.set_ready(false);
        shell.set_page("loading".into());
        draw(folder, &window, &app, lang, "loading");
        c.fail(&app, Trouble { key: "app.error.first", params: Vec::new(), detail: "no such host is known".into() });
        draw(folder, &window, &app, lang, "loading-failed");
        c.use_catalog(&app, serde_json::from_str(&read(format!("list-{lang}.json"))).unwrap());
        c.pc_read(&app, Ok(serde_json::from_str(PC).unwrap()));
        c.devices = Some(serde_json::from_str(&read("devices.json".into())).unwrap());
        shell.set_page("setup".into());
        c.shown = c.catalog.modules[1].id.clone();
        c.show_setup(&app);
        draw(folder, &window, &app, lang, "setup");
        c.shown = "options".into();
        c.show_setup(&app);
        draw(folder, &window, &app, lang, "options");
        a_run(&mut c, &app);
        shell.set_has_run(true);
        shell.set_page("run".into());
        draw(folder, &window, &app, lang, "progress");
        Progress::get(&app).set_running(false);
        shell.set_has_run(false);
        shell.set_page("runs".into());
        c.runs_read(&app, String::new(), Ok(Saved::default()));
        draw(folder, &window, &app, lang, "results-empty");
        c.runs_read(&app, String::new(), Ok(serde_json::from_str(RUNS).unwrap()));
        c.picked.toggle("c");
        c.show_runs(&app);
        draw(folder, &window, &app, lang, "results");
        shell.set_page("about".into());
        shell.set_folder("C:\\Example\\bench-suite".into());
        draw(folder, &window, &app, lang, "about");
    }
}

fn draw(folder: &Path, window: &MinimalSoftwareWindow, app: &App, lang: &str, page: &str) {
    for (theme, scheme) in [("dark", slint::language::ColorScheme::Dark), ("light", slint::language::ColorScheme::Light)] {
        Theme::get(app).set_scheme(scheme);
        for (name, width, height) in SIZES {
            let size = PhysicalSize::new((width * SCALE) as u32, (height * SCALE) as u32);
            window.set_size(size);
            slint::platform::update_timers_and_animations();
            window.request_redraw();
            let mut pixels = vec![Rgb8Pixel::default(); (size.width * size.height) as usize];
            window.draw_if_needed(|renderer| {
                renderer.render(&mut pixels, size.width as usize);
            });
            save(&folder.join(format!("{page}-{theme}-{lang}-{name}.bmp")), size, &pixels);
        }
    }
}
