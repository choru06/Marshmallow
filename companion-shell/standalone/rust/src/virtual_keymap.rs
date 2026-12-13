// SPDX-License-Identifier: MIT
//! Planning for `--virtual-keyboard`, without Wayland: which key types which
//! character, the XKB keymap that says so, and the order of keymap uploads
//! and key taps for one request.
//!
//! Every key has one level and one keysym, so no modifier is ever needed to
//! reach a character. Named keys, printable ASCII and the Hangul
//! compatibility jamo keep fixed keys; any other character borrows one of the
//! remaining keys until it is the least recently used.
use std::io::{self, BufRead, Read};

pub const MAX_BACKSPACES: usize = 64;
pub const MAX_TEXT_CHARS: usize = 256;
/// A full request of escaped astral characters stays far below this.
pub const MAX_LINE_BYTES: usize = 16 * 1024;

/// XKB real modifiers have the same bit in every keymap.
const MODIFIERS: [(&str, u32); 4] = [("shift", 1 << 0), ("ctrl", 1 << 2), ("alt", 1 << 3), ("super", 1 << 6)];

/// Request names that are also XKB keysym names, in slot order.
const NAMED: [&str; 11] =
    ["Return", "Tab", "Escape", "BackSpace", "Delete", "Left", "Right", "Up", "Down", "Home", "End"];
const RETURN: usize = 0;
const TAB: usize = 1;
const BACKSPACE: usize = 3;

const ASCII_FIRST: u32 = 0x20;
const ASCII_COUNT: usize = 0x7e - 0x20 + 1;
const JAMO_FIRST: u32 = 0x3131;
const JAMO_COUNT: usize = 0x3163 - 0x3131 + 1;
const ASCII_BASE: usize = NAMED.len();
const JAMO_BASE: usize = ASCII_BASE + ASCII_COUNT;
const DYNAMIC_BASE: usize = JAMO_BASE + JAMO_COUNT;
/// Slot `n` is XKB keycode `n + 9`, which `wl_keyboard` sends as key `n + 1`.
/// X11 clients cannot see XKB keycodes above 255, so the table ends there.
const SLOTS: usize = 255 - 8;
const DYNAMIC_SLOTS: usize = SLOTS - DYNAMIC_BASE;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Step {
    /// Replace the compositor's keymap with this text before going on.
    Keymap(String),
    /// Press and release this `wl_keyboard` key.
    Tap(u32),
}

#[derive(Clone, Copy)]
enum Key {
    Fixed(usize),
    Dynamic(char),
}

/// The `mods_depressed` mask of these names; `None` if one is unknown.
pub fn modifier_mask<'a>(names: impl IntoIterator<Item = &'a str>) -> Option<u32> {
    names.into_iter().try_fold(0, |mask, name| {
        MODIFIERS.iter().find(|(known, _)| *known == name).map(|(_, bit)| mask | bit)
    })
}

fn fixed_slot(character: char) -> Option<usize> {
    let code = character as u32;
    let within = |first: u32, count: usize, base: usize| {
        code.checked_sub(first).map(|offset| offset as usize).filter(|offset| *offset < count).map(|offset| base + offset)
    };
    within(ASCII_FIRST, ASCII_COUNT, ASCII_BASE).or_else(|| within(JAMO_FIRST, JAMO_COUNT, JAMO_BASE))
}

fn key_for(character: char) -> Result<Key, &'static str> {
    match character {
        '\n' => Ok(Key::Fixed(RETURN)),
        '\t' => Ok(Key::Fixed(TAB)),
        // `U<hex>` keysyms do not exist for the C0 and C1 controls.
        other if other.is_control() => Err("unsupported-character"),
        other => Ok(fixed_slot(other).map_or(Key::Dynamic(other), Key::Fixed)),
    }
}

/// xkbcommon reads `U<hex>` as that code point; below U+0100 it is the
/// Latin-1 keysym of the same value.
fn symbol_line(text: &mut String, slot: usize, keysym: &str) {
    text.push_str(&format!("key <K{}> {{[ {} ]}};\n", slot + 1, keysym));
}

/// The current assignment of the borrowed keys.
pub struct Layout {
    dynamic: [Option<char>; DYNAMIC_SLOTS],
    used: [u64; DYNAMIC_SLOTS],
    clock: u64,
}

impl Layout {
    pub fn new() -> Self {
        Self { dynamic: [None; DYNAMIC_SLOTS], used: [0; DYNAMIC_SLOTS], clock: 0 }
    }

    /// The keymap for the current assignment, in the shape `wtype` uploads.
    pub fn keymap_text(&self) -> String {
        let mut text = String::with_capacity(12 * 1024);
        text.push_str("xkb_keymap {\nxkb_keycodes \"(unnamed)\" {\nminimum = 8;\nmaximum = 255;\n");
        for slot in 0..SLOTS {
            text.push_str(&format!("<K{}> = {};\n", slot + 1, slot + 9));
        }
        text.push_str("};\nxkb_types \"(unnamed)\" { include \"complete\" };\n");
        text.push_str("xkb_compatibility \"(unnamed)\" { include \"complete\" };\n");
        text.push_str("xkb_symbols \"(unnamed)\" {\n");
        for (slot, name) in NAMED.iter().enumerate() {
            symbol_line(&mut text, slot, name);
        }
        let fixed = (ASCII_FIRST..).take(ASCII_COUNT).zip(ASCII_BASE..)
            .chain((JAMO_FIRST..).take(JAMO_COUNT).zip(JAMO_BASE..));
        for (code, slot) in fixed {
            symbol_line(&mut text, slot, &format!("U{code:04X}"));
        }
        for (index, character) in self.dynamic.iter().enumerate() {
            if let Some(character) = character {
                symbol_line(&mut text, DYNAMIC_BASE + index, &format!("U{:04X}", *character as u32));
            }
        }
        text.push_str("};\n};\n");
        text
    }

    /// BackSpace `backspaces` times, then `text`. Nothing changes on an error.
    pub fn plan_edit(&mut self, backspaces: usize, text: &str) -> Result<Vec<Step>, &'static str> {
        if backspaces > MAX_BACKSPACES {
            return Err("invalid-backspaces");
        }
        let mut keys = vec![Key::Fixed(BACKSPACE); backspaces];
        for (index, character) in text.chars().enumerate() {
            if index == MAX_TEXT_CHARS {
                return Err("text-too-long");
            }
            keys.push(key_for(character)?);
        }
        Ok(self.plan(&keys))
    }

    /// One tap of a named key, `space` or a single character.
    pub fn plan_key(&mut self, name: &str) -> Result<Vec<Step>, &'static str> {
        let mut characters = name.chars();
        let key = match (NAMED.iter().position(|known| *known == name), characters.next(), characters.next()) {
            (Some(slot), _, _) => Key::Fixed(slot),
            (None, Some(character), None) => key_for(character).map_err(|_| "unknown-key")?,
            (None, _, _) if name == "space" => key_for(' ')?,
            _ => return Err("unknown-key"),
        };
        Ok(self.plan(&[key]))
    }

    /// Taps in order. A keymap precedes the first tap that needs a character
    /// it does not hold yet; text with more new characters than borrowed keys
    /// continues after another keymap.
    fn plan(&mut self, keys: &[Key]) -> Vec<Step> {
        let mut steps = Vec::with_capacity(keys.len() + 1);
        let mut rest = keys;
        while !rest.is_empty() {
            let mut wanted: Vec<char> = Vec::new();
            let mut end = 0;
            for key in rest {
                if let Key::Dynamic(character) = key {
                    if !wanted.contains(character) {
                        if wanted.len() == DYNAMIC_SLOTS {
                            break;
                        }
                        wanted.push(*character);
                    }
                }
                end += 1;
            }
            if self.assign(&wanted) {
                steps.push(Step::Keymap(self.keymap_text()));
            }
            for key in &rest[..end] {
                let slot = match *key {
                    Key::Fixed(slot) => Some(slot),
                    Key::Dynamic(character) => self.touch(character),
                };
                // `assign` gave every character of this stretch a key.
                steps.extend(slot.map(|slot| Step::Tap(slot as u32 + 1)));
            }
            rest = &rest[end..];
        }
        steps
    }

    /// Gives each missing character the least recently used key that this
    /// stretch does not need. True if the keymap changed.
    fn assign(&mut self, wanted: &[char]) -> bool {
        let mut changed = false;
        for character in wanted {
            if self.dynamic.contains(&Some(*character)) {
                continue;
            }
            let free = (0..DYNAMIC_SLOTS)
                .filter(|index| !self.dynamic[*index].is_some_and(|held| wanted.contains(&held)))
                .min_by_key(|index| self.used[*index]);
            if let Some(index) = free {
                self.dynamic[index] = Some(*character);
                self.used[index] = 0;
                changed = true;
            }
        }
        changed
    }

    fn touch(&mut self, character: char) -> Option<usize> {
        let index = self.dynamic.iter().position(|held| *held == Some(character))?;
        self.clock += 1;
        self.used[index] = self.clock;
        Some(DYNAMIC_BASE + index)
    }
}

pub enum Line {
    Request(Vec<u8>),
    /// Longer than the limit; it was read to its end and dropped.
    TooLong,
}

/// The next line without its newline, or `None` at the end of the input.
pub fn read_line(input: &mut impl BufRead, limit: usize) -> io::Result<Option<Line>> {
    let mut line = Vec::new();
    if Read::take(&mut *input, limit as u64 + 1).read_until(b'\n', &mut line)? == 0 {
        return Ok(None);
    }
    if line.last() == Some(&b'\n') {
        line.pop();
        return Ok(Some(Line::Request(line)));
    }
    if line.len() <= limit {
        return Ok(Some(Line::Request(line)));
    }
    loop {
        line.clear();
        let read = Read::take(&mut *input, 4096).read_until(b'\n', &mut line)?;
        if read == 0 || line.last() == Some(&b'\n') {
            return Ok(Some(Line::TooLong));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeMap;

    /// What a client holding the uploaded keymap reads from the taps.
    struct Client {
        symbols: BTreeMap<u32, String>,
        typed: String,
        keymaps: usize,
    }

    impl Client {
        fn new(layout: &Layout) -> Self {
            let mut client = Self { symbols: BTreeMap::new(), typed: String::new(), keymaps: 0 };
            client.load(&layout.keymap_text());
            client.keymaps = 0;
            client
        }

        fn load(&mut self, text: &str) {
            self.keymaps += 1;
            self.symbols.clear();
            let mut declared = Vec::new();
            for line in text.lines() {
                if let Some(rest) = line.strip_prefix("<K") {
                    let (name, code) = rest.strip_suffix(';').unwrap().split_once("> = ").unwrap();
                    let (name, code) = (name.parse::<u32>().unwrap(), code.parse::<u32>().unwrap());
                    // wl_keyboard key = XKB keycode - 8 = the number in the key name.
                    assert_eq!(code, name + 8);
                    declared.push(name);
                } else if let Some(rest) = line.strip_prefix("key <K") {
                    let (name, symbol) = rest.strip_suffix(" ]};").unwrap().split_once("> {[ ").unwrap();
                    let name = name.parse::<u32>().unwrap();
                    assert!(declared.contains(&name), "symbol for undeclared key {name}");
                    assert!(self.symbols.insert(name, symbol.to_owned()).is_none(), "key {name} twice");
                }
            }
            assert_eq!(declared, (1..=247).collect::<Vec<_>>());
        }

        fn run(&mut self, steps: &[Step]) {
            for step in steps {
                match step {
                    Step::Keymap(text) => self.load(text),
                    Step::Tap(key) => {
                        let symbol = &self.symbols[key];
                        match symbol.strip_prefix('U').and_then(|hex| u32::from_str_radix(hex, 16).ok()) {
                            Some(code) => self.typed.push(char::from_u32(code).unwrap()),
                            None => self.typed.push_str(&format!("<{symbol}>")),
                        }
                    }
                }
            }
        }
    }

    fn syllables(range: std::ops::Range<u32>) -> String {
        range.map(|index| char::from_u32(0xAC00 + index * 7).unwrap()).collect()
    }

    #[test]
    fn the_table_ends_at_xkb_keycode_255_with_90_borrowed_keys() {
        assert_eq!((ASCII_BASE, JAMO_BASE, DYNAMIC_BASE), (11, 106, 157));
        assert_eq!((SLOTS, DYNAMIC_SLOTS), (247, 90));
        assert_eq!((NAMED[RETURN], NAMED[TAB], NAMED[BACKSPACE]), ("Return", "Tab", "BackSpace"));
        assert_eq!(fixed_slot(' '), Some(11));
        assert_eq!(fixed_slot('~'), Some(105));
        assert_eq!(fixed_slot('ㄱ'), Some(106));
        assert_eq!(fixed_slot('ㅣ'), Some(156));
        for other in ['\u{1f}', '\u{7f}', '\u{3130}', '\u{3164}', '한', 'é'] {
            assert_eq!(fixed_slot(other), None, "{other:?}");
        }
    }

    #[test]
    fn the_first_keymap_declares_every_key_and_only_the_fixed_symbols() {
        let text = Layout::new().keymap_text();
        assert!(text.starts_with("xkb_keymap {\nxkb_keycodes \"(unnamed)\" {\nminimum = 8;\nmaximum = 255;\n<K1> = 9;\n"));
        assert!(text.contains("<K247> = 255;\n};\nxkb_types \"(unnamed)\" { include \"complete\" };\n\
            xkb_compatibility \"(unnamed)\" { include \"complete\" };\nxkb_symbols \"(unnamed)\" {\nkey <K1> {[ Return ]};\n"));
        assert!(text.contains("key <K4> {[ BackSpace ]};\n"));
        assert!(text.contains("key <K12> {[ U0020 ]};\n"));
        assert!(text.contains("key <K106> {[ U007E ]};\nkey <K107> {[ U3131 ]};\n"));
        assert!(text.ends_with("key <K157> {[ U3163 ]};\n};\n};\n"));
        assert!(text.is_ascii() && !text.contains('\0'));
        assert_eq!(text.matches('{').count(), text.matches('}').count());
        assert_eq!(Client::new(&Layout::new()).symbols.len(), 157);
    }

    #[test]
    fn ascii_and_jamo_are_typed_without_a_new_keymap() {
        let mut layout = Layout::new();
        let steps = layout.plan_edit(0, "Hi ㅎㅏㄴ~").unwrap();
        assert_eq!(steps, [52, 85, 12, 136, 137, 110, 106].map(Step::Tap));
        let mut client = Client::new(&layout);
        client.run(&steps);
        assert_eq!((client.typed.as_str(), client.keymaps), ("Hi ㅎㅏㄴ~", 0));
    }

    #[test]
    fn a_new_character_is_uploaded_once_and_then_remembered() {
        let mut layout = Layout::new();
        let mut client = Client::new(&layout);
        let first = layout.plan_edit(0, "abc 한글").unwrap();
        assert!(matches!(&first[0], Step::Keymap(text) if text.contains("key <K158> {[ UD55C ]};\nkey <K159> {[ UAE00 ]};\n")));
        assert_eq!(first[1..], [Step::Tap(77), Step::Tap(78), Step::Tap(79), Step::Tap(12), Step::Tap(158), Step::Tap(159)]);
        client.run(&first);
        let again = layout.plan_edit(1, "글한 é😀").unwrap();
        assert_eq!(again.iter().filter(|step| matches!(step, Step::Keymap(_))).count(), 1);
        client.run(&again);
        client.run(&layout.plan_edit(0, "😀한").unwrap());
        assert_eq!((client.typed.as_str(), client.keymaps), ("abc 한글<BackSpace>글한 é😀😀한", 2));
    }

    #[test]
    fn backspaces_come_first_and_newline_and_tab_are_named_keys() {
        let mut layout = Layout::new();
        assert_eq!(layout.plan_edit(2, "a\n\tb").unwrap(),
            [Step::Tap(4), Step::Tap(4), Step::Tap(77), Step::Tap(1), Step::Tap(2), Step::Tap(78)]);
        assert!(layout.plan_edit(0, "").unwrap().is_empty());
        assert_eq!(layout.plan_edit(64, "").unwrap().len(), 64);
    }

    #[test]
    fn the_least_recently_used_borrowed_key_is_replaced() {
        let mut layout = Layout::new();
        let mut client = Client::new(&layout);
        let filling = syllables(0..90);
        client.run(&layout.plan_edit(0, &filling).unwrap());
        let (oldest, second) = (filling.chars().next().unwrap(), filling.chars().nth(1).unwrap());
        client.run(&layout.plan_edit(0, &oldest.to_string()).unwrap());
        assert_eq!(client.keymaps, 1);
        client.run(&layout.plan_edit(0, "나다").unwrap());
        assert_eq!(client.keymaps, 2);
        // The second and third syllables made room; the reused first one stayed.
        assert!(layout.dynamic.contains(&Some(oldest)) && !layout.dynamic.contains(&Some(second)));
        assert_eq!(layout.dynamic[1..3], [Some('나'), Some('다')]);
        assert_eq!(client.typed, format!("{filling}{oldest}나다"));
    }

    #[test]
    fn more_new_characters_than_borrowed_keys_are_typed_in_stretches() {
        let mut layout = Layout::new();
        let mut client = Client::new(&layout);
        client.run(&layout.plan_edit(0, "가나다").unwrap());
        // 200 distinct syllables with repeats and fixed keys in between.
        let long: String = syllables(100..300).chars().flat_map(|c| [c, 'x', c]).take(256).collect();
        let steps = layout.plan_edit(3, &long).unwrap();
        let keymaps: Vec<usize> = steps.iter().enumerate()
            .filter_map(|(index, step)| matches!(step, Step::Keymap(_)).then_some(index)).collect();
        assert_eq!(keymaps.len(), 1);
        assert_eq!(keymaps[0], 0, "backspaces follow the first keymap of their stretch");
        client.run(&steps);
        assert_eq!(client.typed, format!("가나다<BackSpace><BackSpace><BackSpace>{long}"));

        let every = syllables(1000..1256);
        let steps = layout.plan_edit(0, &every).unwrap();
        assert_eq!(steps.iter().filter(|step| matches!(step, Step::Keymap(_))).count(), 3);
        let mut taps = 0;
        for step in &steps {
            match step {
                // No stretch asks for more characters than there are keys.
                Step::Keymap(_) => taps = 0,
                Step::Tap(_) => { taps += 1; assert!(taps <= 90); }
            }
        }
        client.typed.clear();
        client.run(&steps);
        assert_eq!(client.typed, every);
    }

    #[test]
    fn rejected_edits_change_nothing() {
        let mut layout = Layout::new();
        let before = layout.keymap_text();
        assert_eq!(layout.plan_edit(65, ""), Err("invalid-backspaces"));
        assert_eq!(layout.plan_edit(0, &"한".repeat(257)), Err("text-too-long"));
        assert_eq!(layout.plan_edit(0, &"한".repeat(256)).map(|steps| steps.len()), Ok(257));
        for control in ["가\u{0}", "나\r", "다\u{1b}", "라\u{7f}", "마\u{85}"] {
            assert_eq!(layout.plan_edit(0, control), Err("unsupported-character"), "{control:?}");
        }
        let mut expected = Layout::new();
        expected.plan_edit(0, "한").unwrap();
        assert_ne!(layout.keymap_text(), before);
        assert_eq!(layout.keymap_text(), expected.keymap_text());
    }

    #[test]
    fn keys_are_named_keys_space_or_one_character() {
        let mut layout = Layout::new();
        for (name, key) in [("Return", 1), ("Tab", 2), ("Escape", 3), ("BackSpace", 4), ("Delete", 5), ("Left", 6),
            ("Right", 7), ("Up", 8), ("Down", 9), ("Home", 10), ("End", 11), ("space", 12), (" ", 12), ("c", 79),
            ("C", 47), ("ㅎ", 136), ("\n", 1), ("\t", 2)] {
            assert_eq!(layout.plan_key(name), Ok(vec![Step::Tap(key)]), "{name:?}");
        }
        let borrowed = layout.plan_key("한").unwrap();
        assert!(matches!(&borrowed[..], [Step::Keymap(_), Step::Tap(158)]));
        assert_eq!(layout.plan_key("한"), Ok(vec![Step::Tap(158)]));
        for name in ["", "return", "Space", "F1", "ab", "\u{7}", "한글", "Control_L"] {
            assert_eq!(layout.plan_key(name), Err("unknown-key"), "{name:?}");
        }
    }

    #[test]
    fn modifiers_are_the_fixed_xkb_bits() {
        assert_eq!(modifier_mask([]), Some(0));
        assert_eq!(modifier_mask(["ctrl"]), Some(4));
        assert_eq!(modifier_mask(["shift", "alt", "super", "ctrl", "shift"]), Some(0x4d));
        for unknown in ["Ctrl", "control", "meta", ""] {
            assert_eq!(modifier_mask(["shift", unknown]), None, "{unknown:?}");
        }
    }

    fn lines(input: &[u8], limit: usize) -> Vec<Option<Vec<u8>>> {
        let mut input = io::BufReader::with_capacity(3, input);
        let mut seen = Vec::new();
        while let Some(line) = read_line(&mut input, limit).unwrap() {
            seen.push(match line {
                Line::Request(bytes) => Some(bytes),
                Line::TooLong => None,
            });
        }
        seen
    }

    #[test]
    fn lines_are_bounded_and_an_overlong_one_is_skipped_whole() {
        assert!(lines(b"", 8).is_empty());
        assert_eq!(lines(b"one\n\ntwo", 8), [Some(b"one".to_vec()), Some(vec![]), Some(b"two".to_vec())]);
        assert_eq!(lines(b"12345678\nnext\n", 8), [Some(b"12345678".to_vec()), Some(b"next".to_vec())]);
        assert_eq!(lines(b"123456789\nnext\n", 8), [None, Some(b"next".to_vec())]);
        assert_eq!(lines(&[&[b'x'; 10000][..], &b"\nok\n"[..]].concat(), 8), [None, Some(b"ok".to_vec())]);
        assert_eq!(lines(b"12345678", 8), [Some(b"12345678".to_vec())]);
        assert_eq!(lines(b"123456789", 8), [None]);
    }
}
