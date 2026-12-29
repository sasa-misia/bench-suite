// Checks the colours of the window: the pairs of text and background in use (listed here by hand) can be read, in both
// themes (WCAG 2.2: 4.5 for text, 1.4.3; 3 for the marks and edges of controls, 1.4.11).
const THEME: &str = include_str!("../ui/theme.slint");
const TEXT: f64 = 4.5;
const MARK: f64 = 3.0;

/// The dark and the light value of a colour of `Theme`.
fn colour(name: &str) -> [u32; 2] {
    let start = format!("out property <color> {name}: dark ? #");
    let rest = THEME.split_once(&start).unwrap_or_else(|| panic!("no colour {name}")).1;
    let (dark, rest) = rest.split_once(" : #").unwrap();
    let light = rest.split_once(';').unwrap().0;
    [dark, light].map(|hex| u32::from_str_radix(hex, 16).unwrap())
}

fn luminance(rgb: u32) -> f64 {
    let part = |shift: u32| {
        let c = f64::from((rgb >> shift) & 0xff) / 255.0;
        if c <= 0.04045 { c / 12.92 } else { ((c + 0.055) / 1.055).powf(2.4) }
    };
    0.2126 * part(16) + 0.7152 * part(8) + 0.0722 * part(0)
}

fn contrast(a: u32, b: u32) -> f64 {
    let (a, b) = (luminance(a), luminance(b));
    (a.max(b) + 0.05) / (a.min(b) + 0.05)
}

#[test]
fn the_contrast_of_known_colours() {
    assert!((contrast(0x000000, 0xffffff) - 21.0).abs() < 1e-9);
    assert!((contrast(0x777777, 0xffffff) - 4.48).abs() < 0.01);
}

#[test]
fn every_text_and_mark_can_be_read() {
    let grounds: &[&str] = &["page", "side", "card", "soft", "tint"];
    let uses: &[(&str, &[&str], f64)] = &[
        ("fg", grounds, TEXT),
        ("mut", grounds, TEXT),
        ("link", grounds, TEXT),
        ("on-accent", &["accent", "accent-hover"], TEXT),
        ("outline", grounds, MARK),
        ("accent", &["card", "soft", "tint"], MARK),
        ("good", &["card", "soft"], MARK),
        ("warn", &["card", "soft"], MARK),
        ("crit", &["card", "soft"], MARK),
    ];
    let mut poor = Vec::new();
    for (front, backs, least) in uses {
        for back in *backs {
            for (theme, (f, b)) in ["dark", "light"].iter().zip(colour(front).into_iter().zip(colour(back))) {
                let found = contrast(f, b);
                if found < *least {
                    poor.push(format!("{front} on {back}, {theme}: {found:.2} < {least}"));
                }
            }
        }
    }
    assert!(poor.is_empty(), "{}", poor.join("\n"));
}

#[test]
fn page_cards_and_what_is_chosen_are_told_apart() {
    // No standard says how much: these are the steps that could be told apart when looking at the pages.
    for (back, front, least) in [("page", "card", 1.2), ("card", "tint", 1.35)] {
        for (b, f) in colour(back).into_iter().zip(colour(front)) {
            assert!(contrast(b, f) >= least, "{front} on {back}: {:.2}", contrast(b, f));
        }
    }
}
