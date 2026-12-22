//! The saved runs, and which ones the user picked (in the order of the clicks: the first is 100).

use std::collections::BTreeSet;

use serde::Deserialize;

#[derive(Deserialize, Default)]
pub struct Saved {
    pub runs: Vec<SavedRun>,
    pub unreadable: Vec<Unreadable>,
}

#[derive(Deserialize)]
pub struct Unreadable {
    pub why: String,
}

impl Saved {
    /// Why some runs cannot be read, each reason once.
    pub fn reasons(&self) -> String {
        self.unreadable.iter().map(|u| u.why.as_str()).collect::<BTreeSet<_>>().into_iter().collect::<Vec<_>>().join("; ")
    }
}

#[derive(Deserialize)]
pub struct SavedRun {
    pub path: String,
    pub host: String,
    pub level: String,
    pub label: String,
    pub started_at: String,
    pub complete: bool,
    pub ok: usize,
    pub total: usize,
    pub reference: bool,
    pub report: Option<String>,
}

impl SavedRun {
    pub fn title(&self) -> String {
        if self.label.is_empty() { self.host.clone() } else { format!("{} · {}", self.host, self.label) }
    }

    /// `2026-12-22T10:30:05+01:00` as `2026-12-22 10:30`.
    pub fn date(&self) -> String {
        self.started_at.chars().take(16).map(|c| if c == 'T' { ' ' } else { c }).collect()
    }
}

#[derive(Default)]
pub struct Picked(Vec<String>);

impl Picked {
    pub fn toggle(&mut self, path: &str) {
        match self.0.iter().position(|p| p == path) {
            Some(at) => {
                self.0.remove(at);
            }
            None => self.0.push(path.to_owned()),
        }
    }

    /// 1 for the first one picked; 0: not picked.
    pub fn order(&self, path: &str) -> usize {
        self.0.iter().position(|p| p == path).map_or(0, |at| at + 1)
    }

    pub fn paths(&self) -> &[String] {
        &self.0
    }

    pub fn clear(&mut self) {
        self.0.clear();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_first_pick_is_the_reference_of_a_comparison() {
        let mut picked = Picked::default();
        for path in ["b", "a", "c", "b"] {
            picked.toggle(path);
        }
        assert_eq!((picked.order("a"), picked.order("c"), picked.order("b")), (1, 2, 0));
    }
}
