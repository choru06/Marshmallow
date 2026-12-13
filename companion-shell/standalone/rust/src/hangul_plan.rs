// SPDX-License-Identifier: MIT
//! What `--helper hangul-input` (hangul_input.rs) decides without a bus: what
//! one read of fcitx5 means for typing Korean, and the only two edits that are
//! ever written. Rows are fcitx5's `(unique name, layout override)` pairs of
//! one group, in the user's own order.

/// The unique name fcitx5-hangul registers.
pub(super) const ENGINE: &str = "hangul";
pub(super) const MAX_ENTRIES: usize = 128;

pub(super) type Entry = (String, String);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Framework { Running, NotRunning, Unknown }

/// The current group, read so that its name and rows belong together.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct Group { pub(super) name: String, pub(super) layout: String, pub(super) entries: Vec<Entry> }

/// Everything one request learned.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct Seen {
    pub(super) framework: Framework,
    /// Another input method framework is in charge. Only asked while fcitx5 is not running.
    pub(super) other: bool,
    pub(super) group: Option<Group>,
    /// Whether fcitx5 lists the engine as installed; None when that list was not read.
    pub(super) available: Option<bool>,
}

impl Seen {
    pub(super) fn unknown() -> Self { Self { framework: Framework::Unknown, other: false, group: None, available: None } }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum State { Ready, EngineMissing, FrameworkMissing, OtherFramework, Unknown }

impl State {
    pub(super) fn name(self) -> &'static str {
        match self {
            State::Ready => "ready",
            State::EngineMissing => "engine-missing",
            State::FrameworkMissing => "framework-missing",
            State::OtherFramework => "other-framework",
            State::Unknown => "unknown",
        }
    }
}

pub(super) fn valid_id(id: &str) -> bool {
    (1..=128).contains(&id.len()) && id.bytes().all(|b| b.is_ascii_alphanumeric() || b"_.+-".contains(&b))
}

/// A group name is the user's own text: bounded and printable, nothing more.
pub(super) fn valid_group(name: &str) -> bool {
    (1..=256).contains(&name.chars().count()) && !name.chars().any(|c| c < ' ')
}

/// A default layout or a row's override; empty means "none".
pub(super) fn valid_layout(layout: &str) -> bool {
    layout.len() <= 128 && !layout.chars().any(|c| c < ' ')
}

fn unique<T: PartialEq>(items: &[T]) -> bool {
    items.iter().enumerate().all(|(index, item)| !items[..index].contains(item))
}

pub(super) fn unique_ids(ids: &[String]) -> bool { ids.len() <= MAX_ENTRIES && ids.iter().all(|id| valid_id(id)) && unique(ids) }

pub(super) fn valid_entries(entries: &[Entry]) -> bool {
    entries.len() <= MAX_ENTRIES && entries.iter().all(|(id, layout)| valid_id(id) && valid_layout(layout)) && unique(&ids(entries))
}

pub(super) fn ids(entries: &[Entry]) -> Vec<&str> { entries.iter().map(|(id, _)| id.as_str()).collect() }

pub(super) fn configured(entries: &[Entry]) -> bool { entries.iter().any(|(id, _)| id == ENGINE) }

/// The rows are exactly the ids the shell was shown, in the same order.
pub(super) fn same_ids(entries: &[Entry], expected: &[String]) -> bool {
    entries.len() == expected.len() && entries.iter().zip(expected).all(|((id, _), old)| id == old)
}

pub(super) fn decide(seen: &Seen) -> State {
    match (seen.framework, &seen.group) {
        (Framework::Running, Some(group)) if configured(&group.entries) => State::Ready,
        (Framework::Running, Some(_)) => State::EngineMissing,
        (Framework::Running, None) | (Framework::Unknown, _) => State::Unknown,
        (Framework::NotRunning, _) if seen.other => State::OtherFramework,
        (Framework::NotRunning, _) => State::FrameworkMissing,
    }
}

/// One tap may add the engine: it is installed, it is missing, and the group
/// already has a keyboard to switch back to.
pub(super) fn can_add(seen: &Seen) -> bool {
    decide(seen) == State::EngineMissing && seen.available == Some(true)
        && seen.group.as_ref().is_some_and(|group| with_engine(&group.entries).is_some())
}

/// The same rows with the engine appended. None when there is nothing to
/// append to, it is already there, or the list is full.
pub(super) fn with_engine(entries: &[Entry]) -> Option<Vec<Entry>> {
    if entries.is_empty() || configured(entries) || entries.len() >= MAX_ENTRIES { return None; }
    let mut next = entries.to_vec();
    next.push((ENGINE.to_owned(), String::new()));
    Some(next)
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) enum Undo {
    /// Write these rows: the list without the appended engine.
    Rows(Vec<Entry>),
    /// The list is already what it was.
    Already,
    /// The user changed the list since; nothing of theirs is taken away.
    Changed,
}

/// What "되돌리기" may write: only the row `with_engine` appended, and only
/// while everything before it is still what the user had.
pub(super) fn without_engine(entries: &[Entry], before: &[String]) -> Undo {
    if same_ids(entries, before) { return Undo::Already; }
    match entries.split_last() {
        Some(((id, layout), rest)) if id == ENGINE && layout.is_empty() && same_ids(rest, before) && !rest.is_empty()
            && !configured(rest) => Undo::Rows(rest.to_vec()),
        _ => Undo::Changed,
    }
}

/// Whether an input method variable (`GTK_IM_MODULE`, `QT_IM_MODULE`,
/// `XMODIFIERS`) or a running ibus says another framework serves input.
pub(super) fn other_framework(modules: &[&str], ibus: bool) -> bool {
    ibus || modules.iter().any(|value| {
        matches!(value.strip_prefix("@im=").unwrap_or(value), "ibus" | "kime" | "nimf" | "uim" | "scim" | "hime" | "gcin")
    })
}

fn valid_key(key: &str) -> bool {
    (1..=48).contains(&key.len()) && key.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'+' || b == b'_')
}

/// The keys fcitx5 is set to switch input methods with, from the text of its
/// `config` file. None unless the file itself lists them: fcitx5's built-in
/// defaults are never guessed here.
pub(super) fn trigger_keys(config: &str) -> Option<Vec<String>> {
    let (mut inside, mut keys) = (false, Vec::new());
    for line in config.lines().map(str::trim) {
        if line.is_empty() || line.starts_with('#') { continue; }
        if line.starts_with('[') {
            inside = line == "[Hotkey/TriggerKeys]";
            continue;
        }
        if !inside { continue; }
        let (index, key) = line.split_once('=')?;
        let key = key.trim();
        if index.trim().parse::<u8>().is_err() || !valid_key(key) || keys.len() >= 8 { return None; }
        if !keys.iter().any(|known| known == key) { keys.push(key.to_owned()); }
    }
    (!keys.is_empty()).then_some(keys)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rows(ids: &[&str]) -> Vec<Entry> { ids.iter().map(|id| ((*id).to_owned(), String::new())).collect() }
    fn names(ids: &[&str]) -> Vec<String> { ids.iter().map(|id| (*id).to_owned()).collect() }
    fn group(ids: &[&str]) -> Option<Group> { Some(Group { name: "기본".into(), layout: "us".into(), entries: rows(ids) }) }
    fn running(ids: &[&str], available: Option<bool>) -> Seen {
        Seen { framework: Framework::Running, other: false, group: group(ids), available }
    }

    #[test]
    fn each_read_has_one_meaning() {
        // No bus, or a bus that did not answer.
        assert_eq!(decide(&Seen::unknown()), State::Unknown);
        // The service has no owner.
        let stopped = Seen { framework: Framework::NotRunning, ..Seen::unknown() };
        assert_eq!(decide(&stopped), State::FrameworkMissing);
        assert_eq!(decide(&Seen { other: true, ..stopped.clone() }), State::OtherFramework);
        // Running, but its group could not be read consistently.
        assert_eq!(decide(&Seen { framework: Framework::Running, ..Seen::unknown() }), State::Unknown);
        assert_eq!(decide(&running(&[], Some(true))), State::EngineMissing);
        assert_eq!(decide(&running(&["keyboard-us"], Some(true))), State::EngineMissing);
        assert_eq!(decide(&running(&["keyboard-us"], Some(false))), State::EngineMissing);
        assert_eq!(decide(&running(&["keyboard-us", "hangul"], Some(true))), State::Ready);
        // Configured counts even when the available list was not read.
        assert_eq!(decide(&running(&["hangul"], None)), State::Ready);
        // Another framework never hides a running fcitx5.
        assert_eq!(decide(&Seen { other: true, ..running(&["keyboard-us"], Some(true)) }), State::EngineMissing);
        for (state, name) in [(State::Ready, "ready"), (State::EngineMissing, "engine-missing"), (State::FrameworkMissing, "framework-missing"),
            (State::OtherFramework, "other-framework"), (State::Unknown, "unknown")] {
            assert_eq!(state.name(), name);
        }
    }

    #[test]
    fn one_tap_is_offered_only_when_it_can_work() {
        assert!(can_add(&running(&["keyboard-us"], Some(true))));
        assert!(can_add(&running(&["keyboard-us", "mozc"], Some(true))));
        // Not installed, not known to be installed, already there, or no keyboard to return to.
        assert!(!can_add(&running(&["keyboard-us"], Some(false))));
        assert!(!can_add(&running(&["keyboard-us"], None)));
        assert!(!can_add(&running(&["keyboard-us", "hangul"], Some(true))));
        assert!(!can_add(&running(&[], Some(true))));
        assert!(!can_add(&Seen { framework: Framework::NotRunning, ..Seen::unknown() }));
        assert!(!can_add(&Seen::unknown()));
    }

    #[test]
    fn the_engine_is_appended_once_and_every_row_keeps_its_place() {
        let mut before = rows(&["keyboard-us", "mozc", "keyboard-de"]);
        before[2].1 = "de".into();
        let after = with_engine(&before).unwrap();
        assert_eq!(after[..3], before[..]);
        assert_eq!(after[3], ("hangul".to_owned(), String::new()));
        assert_eq!(with_engine(&after), None, "adding twice changes nothing");
        assert_eq!(with_engine(&rows(&["hangul", "keyboard-us"])), None);
        assert_eq!(with_engine(&[]), None);
        let full: Vec<String> = (0..MAX_ENTRIES).map(|index| format!("keyboard-{index}")).collect();
        let full: Vec<Entry> = full.into_iter().map(|id| (id, String::new())).collect();
        assert_eq!(with_engine(&full), None);
        assert!(valid_entries(&after) && unique_ids(&names(&["keyboard-us", "hangul"])));
    }

    #[test]
    fn undo_takes_back_only_the_appended_row() {
        let before = names(&["keyboard-us", "mozc"]);
        let mut current = rows(&["keyboard-us", "mozc"]);
        current[1].1 = "jp".into();
        let added = with_engine(&current).unwrap();
        assert_eq!(without_engine(&added, &before), Undo::Rows(current.clone()), "layout overrides survive");
        assert_eq!(without_engine(&current, &before), Undo::Already);
        // Anything the user did since is left alone.
        for changed in [rows(&["keyboard-us", "hangul", "mozc"]), rows(&["mozc", "keyboard-us", "hangul"]),
            rows(&["keyboard-us", "mozc", "hangul", "pinyin"]), rows(&["keyboard-us", "hangul"]), rows(&["keyboard-us"]), rows(&[])] {
            assert_eq!(without_engine(&changed, &before), Undo::Changed, "{changed:?}");
        }
        // The user gave the engine a layout of its own: it is theirs now.
        let mut customised = added.clone();
        customised[2].1 = "kr".into();
        assert_eq!(without_engine(&customised, &before), Undo::Changed);
        // A list that already had the engine was never changed by this helper.
        assert_eq!(without_engine(&rows(&["keyboard-us", "hangul", "hangul"]), &names(&["keyboard-us", "hangul"])), Undo::Changed);
        assert_eq!(without_engine(&rows(&["hangul"]), &[]), Undo::Changed, "an empty list is never written");
    }

    #[test]
    fn only_bounded_plain_names_are_accepted() {
        for id in ["hangul", "keyboard-us", "keyboard-us-intl", "a.b+c_d"] { assert!(valid_id(id), "{id}"); }
        let long = "x".repeat(129);
        for id in ["", "han gul", "한글", "a/b", "a\n", long.as_str()] { assert!(!valid_id(id), "{id:?}"); }
        assert!(valid_group("Default") && valid_group("기본 그룹") && valid_group(&"가".repeat(256)));
        assert!(!valid_group("") && !valid_group("a\tb") && !valid_group(&"가".repeat(257)));
        assert!(valid_layout("") && valid_layout("us-intl") && !valid_layout("u\0s") && !valid_layout(&"u".repeat(129)));
        assert!(same_ids(&rows(&["a", "b"]), &names(&["a", "b"])));
        assert!(!same_ids(&rows(&["a", "b"]), &names(&["b", "a"])) && !same_ids(&rows(&["a"]), &names(&["a", "b"])));
        assert!(!valid_entries(&rows(&["a", "a"])) && !valid_entries(&rows(&["a b"])) && valid_entries(&[]));
        assert!(!valid_entries(&[("a".to_owned(), "x\ny".to_owned())]));
        assert!(!unique_ids(&names(&["a", "a"])) && !unique_ids(&names(&[""])) && unique_ids(&[]));
        assert_eq!(ids(&rows(&["a", "b"])), ["a", "b"]);
    }

    #[test]
    fn another_framework_is_named_by_its_own_variables() {
        assert!(!other_framework(&["", "", ""], false));
        assert!(!other_framework(&["fcitx", "fcitx5", "@im=fcitx"], false));
        assert!(!other_framework(&["wayland", "xim", "/home/me/x"], false));
        assert!(other_framework(&["", "", ""], true));
        for value in ["ibus", "@im=ibus", "kime", "@im=nimf", "uim"] { assert!(other_framework(&["", value, ""], false), "{value}"); }
    }

    #[test]
    fn switch_keys_are_read_only_from_the_file() {
        let config = "# fcitx5\n[Hotkey]\nEnumerateWithTriggerKeys=True\n\n[Hotkey/TriggerKeys]\n0=Control+space\n1=Hangul\n2=Control+space\n\n[Hotkey/AltTriggerKeys]\n0=Shift_L\n";
        assert_eq!(trigger_keys(config), Some(vec!["Control+space".to_owned(), "Hangul".to_owned()]));
        assert_eq!(trigger_keys(" [Hotkey/TriggerKeys] \r\n 0 = Alt_R \r\n"), Some(vec!["Alt_R".to_owned()]));
        // No file, no section, an emptied section or anything unexpected: say nothing.
        for unread in ["", "[Hotkey]\nTriggerKeys=\n", "[Hotkey/TriggerKeys]\n", "[Hotkey/TriggerKeys]\n0=Control space\n",
            "[Hotkey/TriggerKeys]\nx=Hangul\n", "[Hotkey/TriggerKeys]\nHangul\n", "[Hotkey/TriggerKeys]\n0=\n"] {
            assert_eq!(trigger_keys(unread), None, "{unread:?}");
        }
        let many: String = (0..9).map(|index| format!("{index}=F{}\n", index + 1)).collect();
        assert_eq!(trigger_keys(&format!("[Hotkey/TriggerKeys]\n{many}")), None);
    }
}
