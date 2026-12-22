//! The state of one run as its events tell it: steps, times, and how far it is.

use std::collections::HashMap;
use std::time::{Duration, Instant};

use crate::engine::{Event, Planned};

/// Minutes assumed for a test without an estimate (the inventory every run starts with takes some
/// seconds). Only the bar uses it: the time left shown in words is the engine's.
const UNKNOWN_MINUTES: f64 = 0.3;
/// A test longer than its estimate does not fill its part of the bar before it ends.
const CURRENT_MAX: f64 = 0.95;
const LOG_LINES: usize = 400;

pub struct Step {
    pub id: String,
    pub title: String,
    /// Empty: not started; `running`; then the engine's status.
    pub status: String,
    pub reason: String,
    pub seconds: f64,
}

pub struct Running {
    pub steps: Vec<Step>,
    pub log: Vec<String>,
    pub question: String,
    pub stopping: bool,
    pub report: Option<(String, String)>,
    pub position: (u32, u32),
    minutes: HashMap<String, f64>,
    started: Instant,
    current: Instant,
    left_at_current: Option<f64>,
    /// Set at the end: exit code, time taken.
    pub ended: Option<(Option<i32>, Duration)>,
}

impl Running {
    pub fn new(minutes: HashMap<String, f64>, now: Instant) -> Self {
        Self {
            steps: Vec::new(),
            log: Vec::new(),
            question: String::new(),
            stopping: false,
            report: None,
            position: (0, 0),
            minutes,
            started: now,
            current: now,
            left_at_current: None,
            ended: None,
        }
    }

    pub fn event(&mut self, event: Event, now: Instant) {
        match event {
            Event::Say { text } => self.say(text),
            Event::Ask { text } => self.question = text,
            Event::Plan { tests } => {
                let step = |test: Planned| Step {
                    id: test.id,
                    title: test.title,
                    status: String::new(),
                    reason: String::new(),
                    seconds: 0.0,
                };
                self.steps = tests.into_iter().map(step).collect();
            }
            Event::TestStart { id, i, total, remaining_min } => {
                self.position = (i, total);
                self.current = now;
                self.left_at_current = remaining_min;
                if let Some(step) = self.step(&id) {
                    step.status = "running".into();
                }
            }
            Event::TestDone { id, status, reason, seconds } => {
                if let Some(step) = self.step(&id) {
                    (step.status, step.reason, step.seconds) = (status, reason, seconds);
                }
            }
            Event::Report { report, folder } => self.report = Some((report, folder)),
            Event::End { .. } => {} // the exit code comes with the end of the process
        }
    }

    pub fn say(&mut self, text: String) {
        if self.log.len() == LOG_LINES {
            self.log.remove(0);
        }
        self.log.push(text.trim().to_owned());
    }

    pub fn end(&mut self, code: Option<i32>, now: Instant) {
        self.question.clear();
        for step in self.steps.iter_mut().filter(|s| s.status == "running") {
            step.status.clear(); // interrupted: it has no result
        }
        self.ended = Some((code, now - self.started));
    }

    fn step(&mut self, id: &str) -> Option<&mut Step> {
        self.steps.iter_mut().find(|s| s.id == id)
    }

    fn weight(&self, id: &str) -> f64 {
        self.minutes.get(id).copied().filter(|m| *m > 0.0).unwrap_or(UNKNOWN_MINUTES)
    }

    /// 0..1, by the estimated time of the tests.
    pub fn value(&self, now: Instant) -> f64 {
        let total: f64 = self.steps.iter().map(|s| self.weight(&s.id)).sum();
        let done: f64 = self
            .steps
            .iter()
            .map(|s| match s.status.as_str() {
                "" => 0.0,
                "running" => {
                    let weight = self.weight(&s.id);
                    weight * ((now - self.current).as_secs_f64() / 60.0 / weight).min(CURRENT_MAX)
                }
                _ => self.weight(&s.id),
            })
            .sum();
        if total > 0.0 { done / total } else { 0.0 }
    }

    pub fn elapsed(&self, now: Instant) -> Duration {
        self.ended.map_or(now - self.started, |(_, taken)| taken)
    }

    /// Minutes left by the engine's estimate, less the time since it was given.
    pub fn minutes_left(&self, now: Instant) -> Option<f64> {
        let since = (now - self.current).as_secs_f64() / 60.0;
        self.left_at_current.map(|left| (left - since).max(0.0))
    }

    /// (done, everything else that was planned)
    pub fn counts(&self) -> (usize, usize) {
        let ok = self.steps.iter().filter(|s| s.status == "ok").count();
        (ok, self.steps.len() - ok)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn plan(ids: &[&str]) -> Event {
        let test = |id: &&str| Planned { id: (*id).into(), title: (*id).into() };
        Event::Plan { tests: ids.iter().map(test).collect() }
    }

    fn start(id: &str, i: u32, left: f64) -> Event {
        Event::TestStart { id: id.into(), i, total: 2, remaining_min: Some(left) }
    }

    #[test]
    fn the_bar_follows_the_estimated_time() {
        let t0 = Instant::now();
        let at = |s: u64| t0 + Duration::from_secs(s);
        let mut run = Running::new(HashMap::from([("a".into(), 1.0), ("b".into(), 3.0)]), t0);
        assert_eq!(run.value(t0), 0.0);
        run.event(plan(&["a", "b"]), t0);
        run.event(start("a", 1, 4.0), t0);
        assert!((run.value(at(30)) - 0.125).abs() < 1e-9);
        assert!((run.value(at(600)) - 0.2375).abs() < 1e-9); // late: waits below its part
        assert_eq!(run.minutes_left(at(30)), Some(3.5));
        assert_eq!(run.minutes_left(at(600)), Some(0.0));
        let done = |id: &str, status: &str| Event::TestDone { id: id.into(), status: status.into(), reason: String::new(), seconds: 1.0 };
        run.event(done("a", "ok"), at(60));
        assert_eq!(run.value(at(60)), 0.25);
        run.event(start("b", 2, 3.0), at(60));
        run.event(done("b", "failed"), at(90));
        assert_eq!((run.value(at(90)), run.counts()), (1.0, (1, 1)));
    }

    #[test]
    fn a_stopped_test_has_no_result() {
        let t0 = Instant::now();
        let mut run = Running::new(HashMap::new(), t0);
        run.event(plan(&["a"]), t0);
        run.event(start("a", 1, 1.0), t0);
        run.event(Event::Ask { text: "?".into() }, t0);
        run.end(Some(130), t0 + Duration::from_secs(5));
        assert_eq!((run.steps[0].status.as_str(), run.question.as_str()), ("", ""));
        assert_eq!(run.elapsed(t0 + Duration::from_secs(99)), Duration::from_secs(5));
    }
}
