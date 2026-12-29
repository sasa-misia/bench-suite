//! The devices the options can be pointed at (`bench devices --json`), and the choices they become.

use serde::Deserialize;

use crate::choice::{ALL_GPUS, Options};
use crate::texts::Texts;

/// A list, or the reason why it could not be read.
#[derive(Deserialize, Clone)]
pub struct Found<T> {
    pub found: Option<Vec<T>>,
    pub error: Option<String>,
}

#[derive(Deserialize, Clone)]
pub struct Drive {
    pub path: String,
    pub name: String,
    pub model: String,
    pub size_gb: Option<f64>,
    /// "disk", "network", "no_disk" (cloud or virtual), "unknown".
    pub backing: String,
}

#[derive(Deserialize, Clone)]
pub struct AudioOutput {
    /// `None`: another output has the same name, and it cannot be chosen.
    pub value: Option<String>,
    pub name: String,
    pub host_api: String,
}

#[derive(Deserialize, Clone)]
pub struct Devices {
    /// The main one first.
    pub gpus: Found<String>,
    pub drives: Found<Drive>,
    pub audio_outputs: Found<AudioOutput>,
}

/// One entry to choose: the value of the option, what the user reads, if it is chosen.
#[derive(Debug, PartialEq)]
pub struct Entry {
    pub value: String,
    pub text: String,
    pub checked: bool,
}

/// What the page shows for one option.
#[derive(Default)]
pub struct Offer {
    pub entries: Vec<Entry>,
    pub note: String,
}

impl<T> Found<T> {
    fn items(&self) -> &[T] {
        self.found.as_deref().unwrap_or_default()
    }

    fn unreadable(&self, texts: &Texts) -> Option<String> {
        let why = self.error.as_deref().unwrap_or("?");
        self.found.is_none().then(|| texts.with("app.option.unreadable", &[("error", why)]))
    }
}

impl Drive {
    fn offered(&self) -> bool {
        self.backing != "no_disk"
    }

    fn text(&self, texts: &Texts) -> String {
        // The size of a cloud drive is what the service likes to say.
        let size = self.size_gb.filter(|_| self.offered()).map(|gb| format!("{gb:.0} GB")).unwrap_or_default();
        let kind = match self.backing.as_str() {
            "network" => texts.get("app.option.network"),
            "disk" | "no_disk" => String::new(),
            _ => texts.get("app.option.unknown"),
        };
        let known = [&self.name, &self.model, &size, &kind].map(String::as_str);
        let about: Vec<&str> = known.into_iter().filter(|t| !t.is_empty()).collect();
        format!("{}  {}", self.path.trim_end_matches('\\'), about.join(" · ")).trim_end().to_owned()
    }
}

impl Devices {
    /// The command itself failed: every list says so.
    pub fn failed(why: &str) -> Self {
        fn none<T>(why: &str) -> Found<T> {
            Found { found: None, error: Some(why.to_owned()) }
        }
        Self { gpus: none(why), drives: none(why), audio_outputs: none(why) }
    }

    /// Takes back what was chosen from a list and is not there any more. An audio device stays:
    /// it may have been typed by hand, and its field shows it.
    pub fn forget_missing(&self, options: &mut Options) {
        if let Some(drives) = &self.drives.found {
            options.drives.retain(|path| drives.iter().any(|d| d.offered() && d.path == *path));
        }
        if let Some(gpus) = &self.gpus.found
            && options.gpu != ALL_GPUS
            && !gpus.contains(&options.gpu)
        {
            options.gpu.clear();
        }
    }

    pub fn gpus(&self, options: &Options, texts: &Texts) -> Offer {
        let entry = |value: &str, text: String| Entry { value: value.into(), text, checked: options.gpu == value };
        match self.gpus.items() {
            [] => {
                let note = self.gpus.unreadable(texts).unwrap_or_else(|| texts.get("app.option.gpu_none"));
                Offer { entries: Vec::new(), note }
            }
            [only] => Offer { entries: Vec::new(), note: texts.with("app.option.gpu_one", &[("gpu", only)]) },
            [main, others @ ..] => {
                let mut entries = vec![entry("", texts.with("app.option.gpu_main", &[("gpu", main)]))];
                let all = self.gpus.items();
                let (alone, twins): (Vec<&String>, Vec<&String>) =
                    others.iter().partition(|g| all.iter().filter(|other| other == g).count() == 1);
                entries.extend(alone.iter().map(|g| entry(g, g.to_string())));
                entries.push(entry(ALL_GPUS, texts.get("app.option.gpu_all")));
                let mut note = texts.get("app.option.gpu_about");
                if !twins.is_empty() {
                    note += &format!("\n{}", texts.with("app.option.gpu_twins", &[("devices", &joined(&twins))]));
                }
                Offer { entries, note }
            }
        }
    }

    pub fn drives(&self, options: &Options, texts: &Texts) -> Offer {
        let (offered, apart): (Vec<&Drive>, Vec<&Drive>) = self.drives.items().iter().partition(|d| d.offered());
        let mut note = self.drives.unreadable(texts).map(|why| why + "\n").unwrap_or_default();
        note += &texts.get("app.option.drives_about");
        if !apart.is_empty() {
            let names: Vec<String> = apart.iter().map(|d| d.text(texts)).collect();
            note += &format!("\n{}", texts.with("app.option.drives_apart", &[("drives", &names.join(", "))]));
        }
        let entry = |d: &Drive| Entry {
            value: d.path.clone(),
            text: d.text(texts),
            checked: options.drives.contains(&d.path),
        };
        Offer { entries: offered.into_iter().map(entry).collect(), note }
    }

    pub fn audio(&self, options: &Options, texts: &Texts) -> Offer {
        let chosen = options.audio_device.trim();
        let entry = |value: &str, text: String| Entry { value: value.into(), text, checked: chosen == value };
        let mut entries = vec![entry("", texts.get("app.option.audio_none"))];
        let found = self.audio_outputs.items();
        let chosen_by = |o: &AudioOutput| o.value.as_ref().map(|v| entry(v, format!("{} · {}", o.name, o.host_api)));
        entries.extend(found.iter().filter_map(chosen_by));
        let twins: Vec<&String> = found.iter().filter(|o| o.value.is_none()).map(|o| &o.name).collect();
        let mut note = match self.audio_outputs.unreadable(texts) {
            Some(why) => why,
            None if found.is_empty() => texts.get("app.option.audio_empty"),
            None => texts.get("app.option.audio_device_about"),
        };
        if !twins.is_empty() {
            note += &format!("\n{}", texts.with("app.option.audio_twins", &[("devices", &joined(&twins))]));
        }
        Offer { entries, note }
    }
}

fn joined(names: &[&String]) -> String {
    names.iter().map(|n| n.as_str()).collect::<Vec<_>>().join(", ")
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A laptop with a cloud drive, as the engine writes it.
    fn devices(gpus: &[&str]) -> Devices {
        serde_json::from_value(serde_json::json!({
            "gpus": {"found": gpus, "error": null},
            "drives": {"found": [
                {"path": "C:\\", "name": "win-ssd", "model": "SAMSUNG X", "size_gb": 654.8, "backing": "disk"},
                {"path": "Z:\\", "name": "", "model": "", "size_gb": null, "backing": "network"},
                {"path": "U:\\", "name": "", "model": "", "size_gb": 9.0, "backing": "unknown"},
                {"path": "G:\\", "name": "Google Drive", "model": "", "size_gb": 654.8, "backing": "no_disk"}
            ], "error": null},
            "audio_outputs": {"found": [
                {"value": "Realtek", "name": "Speakers (Realtek)", "host_api": "Windows WASAPI"}
            ], "error": null}
        }))
        .unwrap()
    }

    fn values(offer: &Offer) -> Vec<&str> {
        offer.entries.iter().map(|e| e.value.as_str()).collect()
    }

    #[test]
    fn a_gpu_is_a_choice_only_among_several_and_always_named() {
        let (texts, options) = (Texts::new("en"), Options::default());
        assert_eq!(values(&devices(&["RTX", "Iris"]).gpus(&options, &texts)), ["", "Iris", ALL_GPUS]);
        let one = devices(&["Iris"]).gpus(&options, &texts);
        assert!(one.entries.is_empty() && one.note.contains("Iris"));
        assert_ne!(devices(&[]).gpus(&options, &texts).note, "");
    }

    #[test]
    fn devices_with_the_same_name_are_not_offered_as_a_choice_that_fails() {
        let (texts, options) = (Texts::new("en"), Options::default());
        let offer = devices(&["RTX", "RTX", "Iris"]).gpus(&options, &texts);
        assert_eq!(values(&offer), ["", "Iris", ALL_GPUS]);
        assert!(offer.note.contains("same name: RTX."));
        let mut twins = devices(&[]);
        let outputs = twins.audio_outputs.found.as_mut().unwrap();
        outputs.push(AudioOutput { value: None, name: "USB Codec".into(), host_api: "ASIO".into() });
        let offer = twins.audio(&options, &texts);
        assert_eq!(values(&offer), ["", "Realtek"]);
        assert!(offer.note.contains("USB Codec"));
    }

    #[test]
    fn a_cloud_drive_is_named_apart_and_never_offered() {
        let texts = Texts::new("en");
        let offer = devices(&[]).drives(&Options::default(), &texts);
        assert_eq!(values(&offer), ["C:\\", "Z:\\", "U:\\"]);
        assert_eq!(offer.entries[0].text, "C:  win-ssd · SAMSUNG X · 655 GB");
        assert_eq!(offer.entries[1].text, "Z:  network");
        assert_eq!(offer.entries[2].text, "U:  9 GB · not known what is behind it");
        assert!(offer.note.contains("Google Drive.") && !offer.note.contains("655"));
    }

    #[test]
    fn the_audio_choice_starts_from_none_and_follows_the_text() {
        let texts = Texts::new("en");
        let mut options = Options::default();
        let checked = |options: &Options| {
            let offer = devices(&[]).audio(options, &texts);
            offer.entries.into_iter().filter(|e| e.checked).map(|e| e.value).collect::<Vec<_>>()
        };
        assert_eq!(checked(&options), [""]);
        options.audio_device = "Realtek".into();
        assert_eq!(checked(&options), ["Realtek"]);
        options.audio_device = "typed by hand".into();
        assert!(checked(&options).is_empty());
    }

    #[test]
    fn a_list_that_cannot_be_read_says_why() {
        let (texts, options) = (Texts::new("en"), Options::default());
        let failed = Devices::failed("driver lost");
        for offer in [failed.gpus(&options, &texts), failed.drives(&options, &texts), failed.audio(&options, &texts)] {
            assert!(offer.note.contains("driver lost"), "{}", offer.note);
        }
    }

    #[test]
    fn what_was_unplugged_is_no_longer_chosen() {
        let mut options = Options { gpu: "Arc".into(), audio_device: "gone".into(), ..Options::default() };
        options.drives.extend(["C:\\".to_owned(), "E:\\".to_owned()]);
        devices(&["RTX", "Iris"]).forget_missing(&mut options);
        assert_eq!((options.gpu.as_str(), options.audio_device.as_str()), ("", "gone"));
        assert_eq!(options.drives.iter().collect::<Vec<_>>(), ["C:\\"]);
        Devices::failed("no answer").forget_missing(&mut options); // not known is not gone
        assert_eq!(options.drives.len(), 1);
    }
}
