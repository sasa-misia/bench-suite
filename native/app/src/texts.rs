//! The app's texts: the project's catalogs (`locales/<lang>/app.json`), built into the exe because
//! the first screens come before the engine is there.

use std::collections::HashMap;

use serde_json::Value;

const ENGLISH: &str = include_str!("../../../src/benchsuite/locales/en/app.json");
const ITALIAN: &str = include_str!("../../../src/benchsuite/locales/it/app.json");
/// In the order they are offered, as `SUPPORTED` in the engine (a test compares the two).
pub const LANGUAGES: [&str; 2] = ["en", "it"];
/// Not a language: the one of the system.
pub const AUTO: &str = "auto";

pub struct Texts {
    lang: usize,
    catalogs: [HashMap<String, String>; 2],
}

impl Texts {
    pub fn new(lang: &str) -> Self {
        let mut texts = Self { lang: 0, catalogs: [flat(ENGLISH), flat(ITALIAN)] };
        texts.set(lang);
        texts
    }

    /// An unknown language is English, like in the engine.
    pub fn set(&mut self, lang: &str) {
        self.lang = LANGUAGES.iter().position(|l| *l == lang).unwrap_or(0);
    }

    #[cfg(test)]
    pub fn lang(&self) -> &'static str {
        LANGUAGES[self.lang]
    }

    /// The text of a key; a missing one shows its key (a test keeps the catalogs complete).
    pub fn get(&self, key: &str) -> String {
        self.catalogs[self.lang].get(key).cloned().unwrap_or_else(|| key.to_owned())
    }

    pub fn with(&self, key: &str, params: &[(&str, &str)]) -> String {
        params.iter().fold(self.get(key), |text, (name, value)| {
            text.replace(&format!("{{{name}}}"), value)
        })
    }
}

fn flat(json: &str) -> HashMap<String, String> {
    fn walk(prefix: &str, value: &Value, out: &mut HashMap<String, String>) {
        match value {
            Value::Object(items) => {
                for (key, inner) in items {
                    let path = if prefix.is_empty() { key.clone() } else { format!("{prefix}.{key}") };
                    walk(&path, inner, out);
                }
            }
            Value::String(text) => {
                out.insert(prefix.to_owned(), text.clone());
            }
            _ => {}
        }
    }
    let mut out = HashMap::new();
    walk("", &serde_json::from_str(json).expect("a catalog of the project is valid JSON"), &mut out);
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn texts_follow_the_language_and_take_values() {
        let mut texts = Texts::new("it");
        assert_eq!(texts.with("app.minutes", &[("n", "12")]), "circa 12 min");
        texts.set("xx");
        assert_eq!(texts.with("app.minutes", &[("n", "12")]), "about 12 min");
        assert_eq!(texts.get("app.not_there"), "app.not_there");
    }
}
