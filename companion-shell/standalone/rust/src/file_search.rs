// SPDX-License-Identifier: MIT
//! How a file name matches what was typed: shared by the recent files and the
//! favourite folders, as in recent_files.py. Names beat containing folders, and
//! Hangul initials (ㅁㅅ) find names when nothing matches literally.
use unicode_normalization::UnicodeNormalization;

/// NFKC and full case folding, as Python's normalize + casefold.
pub(super) fn fold(text: &str) -> String {
    if text.is_ascii() { return text.to_ascii_lowercase(); }
    caseless::default_case_fold_str(&text.nfkc().collect::<String>())
}

fn words(text: &str) -> String { fold(text).split_whitespace().collect::<Vec<_>>().join(" ") }

/// Control and bidi characters that could disguise a path.
pub(super) fn unsafe_char(c: char) -> bool {
    c.is_control() || matches!(c, '\u{61c}' | '\u{200e}' | '\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}')
}

/// `.ext` of a file name, or "" (a leading or trailing dot is no extension).
pub(super) fn extension(name: &str) -> &str {
    match name.rfind('.') { Some(at) if at > 0 && at + 1 < name.len() => &name[at..], _ => "" }
}

/// Every character is a leading consonant (NFKC already mapped ㄱ to U+1100).
fn initial_term(term: &str) -> bool { !term.is_empty() && term.chars().all(|c| ('\u{1100}'..='\u{1112}').contains(&c)) }

fn initials(name: &str) -> String {
    name.chars().filter_map(|c| match c {
        '\u{ac00}'..='\u{d7a3}' => char::from_u32(0x1100 + (c as u32 - 0xac00) / 588),
        '\u{1100}'..='\u{1112}' => Some(c),
        _ => None,
    }).collect()
}

pub(super) struct Query { terms: Vec<String>, phrase: String, initials: Vec<String>, literals: Vec<String> }

impl Query {
    /// From already folded terms; None without any.
    pub(super) fn new(terms: Vec<String>) -> Option<Self> {
        if terms.is_empty() { return None; }
        let (mut initials, literals): (Vec<_>, Vec<_>) = terms.iter().cloned().partition(|term| initial_term(term));
        if literals.is_empty() { initials = vec![initials.concat()]; }
        Some(Self { phrase: terms.join(" "), terms, initials, literals })
    }

    /// Lower is better; None does not match. `path` is only built when needed.
    pub(super) fn rank(&self, name: &str, path: impl FnOnce() -> String) -> Option<u8> {
        let folded = words(name);
        if folded == self.phrase { return Some(0); }
        if folded.starts_with(&self.phrase) {
            let stem = &name[..name.len() - extension(name).len()];
            return Some(if words(stem) == self.phrase { 1 } else { 2 });
        }
        let all = |terms: &[String], text: &str| terms.iter().all(|term| text.contains(term.as_str()));
        if all(&self.terms, &folded) { return Some(3); }
        let path = fold(&path());
        if all(&self.terms, &path) { return Some(4); }
        let first = self.initials.first()?;
        if !all(&self.literals, &path) { return None; }
        let found = initials(&folded);
        // A single consonant only starts a name, matching app search behaviour.
        let matches = |term: &String| if term.chars().nth(1).is_none() { found.starts_with(term.as_str()) } else { found.contains(term.as_str()) };
        if !self.initials.iter().all(matches) { return None; }
        Some(if !all(&self.literals, &folded) { 8 }
            else if self.initials.len() == 1 && found == *first { 5 }
            else if found.starts_with(first.as_str()) { 6 } else { 7 })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rank(query: &str, name: &str) -> Option<u8> {
        Query::new(fold(query).split_whitespace().map(str::to_owned).collect()).unwrap().rank(name, || format!("/집/Work/{name}"))
    }

    #[test]
    fn names_come_before_folders_and_initials() {
        for (query, name, expected) in [
            ("a.txt", "A.TXT", Some(0)), ("a", "a.txt", Some(1)), ("a", "a.tar.gz", Some(2)), ("b a", "a b.txt", Some(3)),
            ("work", "x.txt", Some(4)), ("ㅁㅅ", "마쉬.txt", Some(5)), ("ㅁ", "마쉬", Some(6)), ("ㅅㅁ", "한 소마", Some(7)),
            ("ㅅ", "마쉬", None), ("ㅁㅅ work", "마쉬", Some(8)), ("ㅁ ㅅ", "마쉬", Some(5)), ("none", "x", None),
            ("ﬁle", "FILE", Some(0)), ("straße", "STRASSE", Some(0)), ("한", "\u{1112}\u{1161}\u{11ab}", Some(0)),
        ] { assert_eq!(rank(query, name), expected, "{query} {name}"); }
        for (name, expected) in [("a.txt", ".txt"), (".txt", ""), ("a.", ""), ("a", ""), ("a.b.c", ".c")] { assert_eq!(extension(name), expected); }
        assert!(Query::new(Vec::new()).is_none());
    }
}
