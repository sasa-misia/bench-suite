//! The page of the saved runs: read, shown, opened, compared.

use super::*;

impl Controller {
    /// Reads the saved runs; `note` is shown when they are there.
    pub(super) fn read_runs(&mut self, app: &App, note: String) {
        let runs = Runs::get(app);
        runs.set_busy(true);
        runs.set_note(self.text("app.runs.working"));
        self.background(
            |engine| engine.json::<Saved>(&["runs", "--json"]),
            |c, app, result| c.runs_read(app, note, result),
        );
    }

    pub(super) fn runs_read(&mut self, app: &App, mut note: String, result: Result<Saved, String>) {
        let runs = Runs::get(app);
        match result {
            Ok(saved) => {
                if note.is_empty() && !saved.unreadable.is_empty() {
                    let count = saved.unreadable.len().to_string();
                    note = self.with_text("app.runs.unreadable", &[("count", &count), ("why", &saved.reasons())]).into();
                }
                runs.set_none(saved.runs.is_empty() && saved.unreadable.is_empty());
                self.saved = saved;
            }
            Err(why) => {
                runs.set_none(false); // not known
                note = self.with_text("app.error.answer", &[("error", &why)]).into();
            }
        }
        self.picked.clear();
        runs.set_note(note.into());
        runs.set_busy(false);
        self.show_runs(app);
    }

    pub(super) fn show_runs(&self, app: &App) {
        let runs = Runs::get(app);
        runs.set_chosen(self.picked.paths().len() as i32);
        runs.set_items(refill(runs.get_items(), self.saved.runs.iter().map(|run| {
            let level = self.catalog.levels.iter().find(|l| l.id == run.level).map_or(&run.level, |l| &l.title);
            let values = [("level", level.as_str()), ("date", &run.date()), ("ok", &run.ok.to_string()), ("total", &run.total.to_string())];
            RunItem {
                path: run.path.as_str().into(),
                title: run.title().into(),
                about: self.with_text(if run.complete { "app.runs.line" } else { "app.runs.line_stopped" }, &values),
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

    pub(super) fn open_run(&mut self, app: &App) {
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
    pub(super) fn run_command(&mut self, app: &App, args: Vec<String>, done: &'static str) {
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
