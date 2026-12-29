//! What the user chose, what it costs (minutes, downloads) and the command line it becomes.

use std::collections::{BTreeMap, BTreeSet};

use serde::Deserialize;

/// The value of `--gpu` that also measures the GPUs that are not the main one.
pub const ALL_GPUS: &str = "all";

#[derive(Deserialize, Clone, Default)]
pub struct Catalog {
    pub version: String,
    pub lang: String,
    pub drives: Vec<String>,
    /// The main GPU first; `None`: the engine could not list them.
    pub gpus: Option<Vec<String>>,
    pub levels: Vec<Level>,
    /// MB still to download, by tool.
    pub downloads: BTreeMap<String, f64>,
    pub modules: Vec<Module>,
}

/// `bench pc --json`
#[derive(Deserialize)]
pub struct Pc {
    pub level: String,
    pub ram_available_gb: f64,
    pub ram_total_gb: f64,
    pub cpu_pct: f64,
    pub on_battery: Option<bool>,
}

#[derive(Deserialize, Clone)]
pub struct Level {
    pub id: String,
    pub title: String,
}

#[derive(Deserialize, Clone)]
pub struct Module {
    pub id: String,
    pub title: String,
    pub summary: String,
    pub tests: Vec<Test>,
}

#[derive(Deserialize, Clone)]
pub struct Test {
    pub id: String,
    pub title: String,
    pub what: String,
    pub available: bool,
    /// The option it needs, empty when none: it is active when the option is set.
    pub option: String,
    pub asks_admin: bool,
    pub levels: BTreeMap<String, TestLevel>,
}

#[derive(Deserialize, Clone)]
pub struct TestLevel {
    pub minutes: Option<f64>,
    pub tools: Vec<String>,
    pub own_download_mb: f64,
}

#[derive(Clone, Default)]
pub struct Options {
    pub label: String,
    pub drives: BTreeSet<String>,
    /// Name of the GPU to test, `ALL_GPUS`, or empty: the main one.
    pub gpu: String,
    pub audio_device: String,
    pub audio_loopback: bool,
    pub game_process: String,
    pub capture_seconds: String,
    pub temp_dir: String,
    pub offline: bool,
}

#[derive(Clone, Default)]
pub struct Choice {
    pub level: String,
    /// Tests the user switched off: what is new in a later version is on.
    pub off: BTreeSet<String>,
    pub options: Options,
}

/// Minutes of a choice: a sum, and whether some test has no estimate.
#[derive(Clone, Copy, PartialEq, Debug)]
pub struct Minutes {
    pub sum: f64,
    pub partial: bool,
}

impl Catalog {
    /// What `--gpu` can be here, as (value, GPU name): the main GPU, each other one, all.
    /// Empty when there is nothing to choose.
    pub fn gpu_choices(&self) -> Vec<(&str, &str)> {
        let Some([main, others @ ..]) = self.gpus.as_deref() else { return Vec::new() };
        if others.is_empty() {
            return Vec::new();
        }
        let named = others.iter().map(|g| (g.as_str(), g.as_str()));
        std::iter::once(("", main.as_str())).chain(named).chain([(ALL_GPUS, "")]).collect()
    }
}

impl Options {
    pub fn enables(&self, option: &str) -> bool {
        match option {
            "" => true,
            "audio_device" => !self.audio_device.trim().is_empty(),
            "audio_loopback" => self.audio_loopback,
            "game_process" => !self.game_process.trim().is_empty(),
            _ => false, // an option this app does not know: the test stays off, and says why
        }
    }

    /// Seconds of the game capture; `Err` for something that is not a positive number.
    pub fn seconds(&self) -> Result<Option<f64>, ()> {
        let text = self.capture_seconds.trim().replace(',', ".");
        if text.is_empty() {
            return Ok(None);
        }
        text.parse().ok().filter(|s: &f64| s.is_finite() && *s > 0.0).map(Some).ok_or(())
    }
}

impl Choice {
    /// A test that this PC, this level and the options allow.
    pub fn possible(&self, test: &Test) -> bool {
        self.possible_at(test, &self.level)
    }

    fn possible_at(&self, test: &Test, level: &str) -> bool {
        test.available && test.levels.contains_key(level) && self.options.enables(&test.option)
    }

    pub fn chosen(&self, test: &Test) -> bool {
        self.possible(test) && !self.off.contains(&test.id)
    }

    pub fn tests<'a>(&'a self, catalog: &'a Catalog) -> impl Iterator<Item = &'a Test> {
        all(catalog).filter(|t| self.chosen(t))
    }

    /// (chosen, possible) tests of a module.
    pub fn count(&self, module: &Module) -> (usize, usize) {
        let possible = module.tests.iter().filter(|t| self.possible(t));
        (module.tests.iter().filter(|t| self.chosen(t)).count(), possible.count())
    }

    pub fn toggle(&mut self, id: &str) {
        if !self.off.remove(id) {
            self.off.insert(id.to_owned());
        }
    }

    /// A module that is not complete becomes complete, a complete one becomes empty.
    pub fn toggle_module(&mut self, module: &Module) {
        let (chosen, possible) = self.count(module);
        self.switch(&module.tests, chosen < possible);
    }

    pub fn switch<'a>(&mut self, tests: impl IntoIterator<Item = &'a Test>, on: bool) {
        for test in tests {
            if on {
                self.off.remove(&test.id);
            } else {
                self.off.insert(test.id.clone());
            }
        }
    }

    pub fn minutes(&self, catalog: &Catalog, level: &str) -> Minutes {
        let mut out = Minutes { sum: 0.0, partial: false };
        for test in all(catalog) {
            if self.possible_at(test, level) && !self.off.contains(&test.id) {
                match test.levels[level].minutes {
                    Some(m) => out.sum += m,
                    None => out.partial = true,
                }
            }
        }
        out
    }

    /// MB to download: a tool shared by several tests counts once.
    pub fn download_mb(&self, catalog: &Catalog) -> f64 {
        if self.options.offline {
            return 0.0;
        }
        let chosen: Vec<&TestLevel> = self.tests(catalog).map(|t| &t.levels[&self.level]).collect();
        let tools: BTreeSet<&String> = chosen.iter().flat_map(|l| &l.tools).collect();
        let shared: f64 = tools.iter().filter_map(|t| catalog.downloads.get(*t)).sum();
        shared + chosen.iter().map(|l| l.own_download_mb).sum::<f64>()
    }

    /// The arguments of `bench run`. Everything chosen: no filter, so that the run counts as a
    /// full one; whole modules: `--domains`; otherwise the list of tests.
    pub fn arguments(&self, catalog: &Catalog) -> Vec<String> {
        let mut out: Vec<String> = ["run", "--level", &self.level, "--events"].map(String::from).into();
        let mut add = |name: &str, value: String| out.extend([name.to_owned(), value]);
        let with_tests = || catalog.modules.iter().map(|m| (m, self.count(m))).filter(|(_, c)| c.1 > 0);
        if with_tests().any(|(_, (chosen, possible))| chosen < possible) {
            if with_tests().all(|(_, (chosen, possible))| chosen == 0 || chosen == possible) {
                let whole = with_tests().filter(|(_, (chosen, _))| *chosen > 0);
                add("--domains", join(whole.map(|(m, _)| &m.id)));
            } else {
                add("--only", join(self.tests(catalog).map(|t| &t.id)));
            }
        }
        let o = &self.options;
        if !o.drives.is_empty() {
            add("--drive", join(o.drives.iter()));
        }
        for (name, value) in [
            ("--label", &o.label),
            ("--gpu", &o.gpu),
            ("--audio-device", &o.audio_device),
            ("--game-process", &o.game_process),
            ("--temp-dir", &o.temp_dir),
        ] {
            if !value.trim().is_empty() {
                // One argument: a value that starts with a dash is not taken for an option.
                out.push(format!("{name}={}", value.trim()));
            }
        }
        if let Ok(Some(seconds)) = o.seconds() {
            out.push(format!("--capture-seconds={seconds}"));
        }
        for (name, on) in [("--audio-loopback", o.audio_loopback), ("--offline", o.offline)] {
            if on {
                out.push(name.to_owned());
            }
        }
        out
    }
}

pub fn all(catalog: &Catalog) -> impl Iterator<Item = &Test> {
    catalog.modules.iter().flat_map(|m| &m.tests)
}

fn join<'a>(items: impl Iterator<Item = &'a String>) -> String {
    items.map(String::as_str).collect::<Vec<_>>().join(",")
}

#[cfg(test)]
mod tests {
    use super::*;

    fn catalog() -> Catalog {
        let level = |m: f64, tools: &[&str]| {
            serde_json::json!({"minutes": m, "tools": tools, "own_download_mb": 0.0})
        };
        let test = |id: &str, option: &str, levels: serde_json::Value| {
            serde_json::json!({"id": id, "title": id, "what": "", "available": true,
                "option": option, "asks_admin": false, "levels": levels})
        };
        serde_json::from_value(serde_json::json!({
            "version": "1", "lang": "en", "drives": [], "gpus": ["RTX", "Iris"], "levels": [],
            "downloads": {"zig": 100.0, "llm": 900.0},
            "modules": [
                {"id": "cpu", "title": "CPU", "summary": "", "tests": [
                    test("cpu.a", "", serde_json::json!({"quick": level(1.0, &["zig"]), "deep": level(5.0, &["zig"])})),
                    test("cpu.b", "", serde_json::json!({"deep": level(9.0, &["llm"])}))]},
                {"id": "audio", "title": "Audio", "summary": "", "tests": [
                    test("audio.x", "", serde_json::json!({"quick": level(2.0, &["zig"]), "deep": level(2.0, &["zig"])})),
                    test("audio.y", "", serde_json::json!({"quick": level(2.0, &[]), "deep": level(2.0, &[])})),
                    test("audio.d", "audio_device", serde_json::json!({"quick": level(4.0, &[])}))]}
            ]
        }))
        .unwrap()
    }

    fn quick() -> Choice {
        Choice { level: "quick".into(), ..Choice::default() }
    }

    fn filter(choice: &Choice) -> String {
        choice.arguments(&catalog())[4..].join(" ")
    }

    #[test]
    fn everything_is_a_full_run_and_shared_tools_count_once() {
        let choice = quick();
        assert_eq!(choice.arguments(&catalog()), ["run", "--level", "quick", "--events"]);
        assert_eq!(choice.minutes(&catalog(), "quick"), Minutes { sum: 5.0, partial: false });
        assert_eq!(choice.minutes(&catalog(), "deep").sum, 18.0);
        assert_eq!(choice.download_mb(&catalog()), 100.0);
    }

    #[test]
    fn whole_modules_and_single_tests_become_filters() {
        let mut choice = quick();
        choice.toggle_module(&catalog().modules[1]);
        assert_eq!(filter(&choice), "--domains cpu");
        choice.toggle("audio.x");
        assert_eq!(filter(&choice), "--only cpu.a,audio.x");
        choice.toggle_module(&catalog().modules[1]); // from partial to complete
        assert_eq!(filter(&choice), "");
        choice.switch(all(&catalog()), false);
        assert_eq!(choice.tests(&catalog()).count(), 0);
    }

    #[test]
    fn an_option_switches_its_test_on() {
        let mut choice = quick();
        assert_eq!(choice.tests(&catalog()).count(), 3);
        choice.options.audio_device = " -my card ".into();
        assert_eq!(choice.tests(&catalog()).count(), 4);
        assert_eq!(filter(&choice), "--audio-device=-my card");
    }

    #[test]
    fn the_gpu_is_chosen_only_where_there_are_several() {
        let mut catalog = catalog();
        fn values(c: &Catalog) -> Vec<&str> {
            c.gpu_choices().into_iter().map(|(v, _)| v).collect()
        }
        assert_eq!(values(&catalog), ["", "Iris", ALL_GPUS]);
        catalog.gpus = Some(vec!["Iris".into()]);
        assert!(values(&catalog).is_empty());
        catalog.gpus = None;
        assert!(values(&catalog).is_empty());
        let mut choice = quick();
        choice.options.gpu = "Iris".into();
        assert_eq!(filter(&choice), "--gpu=Iris");
    }

    #[test]
    fn a_capture_length_is_a_positive_number() {
        let seconds = |text: &str| Options { capture_seconds: text.into(), ..Options::default() }.seconds();
        assert_eq!(seconds(""), Ok(None));
        assert_eq!(seconds("30,5"), Ok(Some(30.5)));
        assert!(seconds("abc").is_err() && seconds("-1").is_err() && seconds("inf").is_err());
    }
}
