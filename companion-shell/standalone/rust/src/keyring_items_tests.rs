// SPDX-License-Identifier: MIT
use super::*;
use std::collections::BTreeMap;

/// A value no reply, message or log may ever contain.
const MARKER: &str = "mm-leak-marker-7f3a9c1e-do-not-print";

fn secret(text: &str) -> Secret { read_secret(&mut text.as_bytes()).unwrap() }

fn id(text: &str) -> ItemId { ItemId::parse(text).unwrap() }

/// What a prompt, once the user answers it, carries out.
#[derive(Clone, Debug)]
enum Pending { Unlock(String), Delete(ItemId) }

/// An in-memory Secret Service: collections, items with attributes, and
/// prompts that end the way a test says.
struct Fake {
    default: Option<String>,
    collections: BTreeMap<String, bool>,
    items: BTreeMap<ItemId, (String, Vec<(String, String)>)>,
    next: u32,
    /// How the next prompts end, in order; Completed once the list is empty.
    answers: Vec<PromptEnd>,
    /// Writes ask for their own confirmation prompt.
    write_prompts: bool,
    lock_prompts: bool,
    /// secret-tool is installed in a fixed directory.
    tool: bool,
    /// How the tool ends without writing anything.
    write_end: Option<ToolEnd>,
    /// The item is written but the tool never finishes.
    lose_reply: bool,
    /// The unlock prompt completes, but the collection stays locked.
    stay_locked: bool,
    /// While the user answers the unlock prompt, another store of this purpose lands.
    appears_on_unlock: Option<&'static str>,
    /// While the user answers the unlock prompt, the default alias moves.
    default_on_unlock: Option<&'static str>,
    delete_fault: Option<Fault>,
    /// The service accepts a delete but keeps the item.
    keep_deleted: bool,
    replaced: bool,
    pending: BTreeMap<String, Pending>,
    prompts: Vec<String>,
    dismissed: Vec<String>,
    calls: Vec<&'static str>,
    received: Vec<Vec<u8>>,
}

impl Fake {
    fn new() -> Self {
        Self { default: Some("login".into()), collections: BTreeMap::from([("login".into(), false), ("session".into(), false)]),
               items: BTreeMap::new(), next: 1, answers: Vec::new(), write_prompts: false, lock_prompts: false, tool: true,
               write_end: None, lose_reply: false, stay_locked: false, appears_on_unlock: None, default_on_unlock: None,
               delete_fault: None, keep_deleted: false, replaced: false, pending: BTreeMap::new(),
               prompts: Vec::new(), dismissed: Vec::new(), calls: Vec::new(), received: Vec::new() }
    }
    fn ours(purpose: &str) -> Vec<(String, String)> {
        vec![(SCHEMA_KEY.into(), SCHEMA.into()), (PURPOSE_KEY.into(), purpose.into())]
    }
    fn add(&mut self, collection: &str, label: &str, attributes: Vec<(String, String)>) -> ItemId {
        let id = ItemId { collection: collection.into(), item: self.next.to_string() };
        self.next += 1;
        self.items.insert(id.clone(), (label.into(), attributes));
        id
    }
    /// Another application's item, with its own schema.
    fn foreign(&mut self) -> ItemId {
        self.add("login", "Mail password", vec![("xdg:schema".into(), "org.example.Mail".into()), ("purpose".into(), "rdp".into())])
    }
    fn purposes(&self) -> Vec<String> {
        self.items.values().filter(|(_, attributes)| attributes.iter().any(|(key, value)| key == SCHEMA_KEY && value == SCHEMA))
            .filter_map(|(_, attributes)| attributes.iter().find(|(key, _)| key == PURPOSE_KEY).map(|(_, value)| value.clone())).collect()
    }
    fn ask(&mut self, work: Pending) -> Answer {
        let path = format!("/org/freedesktop/secrets/prompt/u{}", self.pending.len() + self.prompts.len() + 1);
        self.pending.insert(path.clone(), work);
        Answer::Prompt(path)
    }
    fn apply(&mut self, work: Pending) {
        match work {
            Pending::Unlock(collection) => {
                if !self.stay_locked { self.collections.insert(collection.clone(), false); }
                if let Some(purpose) = self.appears_on_unlock.take() { self.add(&collection, "raced", Fake::ours(purpose)); }
                if let Some(default) = self.default_on_unlock.take() { self.default = Some(default.into()); }
            }
            Pending::Delete(item) => if !self.keep_deleted { self.items.remove(&item); },
        }
    }
}

impl Vault for Fake {
    fn default_collection(&mut self) -> Result<Option<String>, Fault> { Ok(self.default.clone()) }
    fn locked(&mut self, collection: &str) -> Result<bool, Fault> { self.collections.get(collection).copied().ok_or(Fault::Missing) }
    fn search(&mut self, attributes: &[(&str, &str)]) -> Result<Found, Fault> {
        self.calls.push("search");
        let mut found = Found::default();
        for (id, (_, pairs)) in &self.items {
            if !attributes.iter().all(|(key, value)| pairs.iter().any(|(k, v)| k == key && v == value)) { continue; }
            if self.collections[&id.collection] { found.locked.push(id.clone()) } else { found.unlocked.push(id.clone()) }
        }
        Ok(found)
    }
    fn describe(&mut self, item: &ItemId) -> Details {
        let Some((label, attributes)) = self.items.get(item) else { return Details::default() };
        let value = |key: &str| attributes.iter().find(|(k, _)| k == key).map(|(_, v)| v.clone());
        Details { label: Some(label.clone()), schema: value(SCHEMA_KEY), purpose: value(PURPOSE_KEY), created: Some(1_766_000_000) }
    }
    fn unlock(&mut self, collection: &str) -> Result<Answer, Fault> {
        self.calls.push("unlock");
        // Like gnome-keyring: a locked collection always asks for its password.
        Ok(self.ask(Pending::Unlock(collection.into())))
    }
    fn lock(&mut self, collection: &str) -> Result<Answer, Fault> {
        self.calls.push("lock");
        if self.lock_prompts { return Ok(Answer::Prompt("/org/freedesktop/secrets/prompt/lock".into())); }
        self.collections.insert(collection.into(), true);
        Ok(Answer::Done)
    }
    fn can_write(&mut self) -> bool { self.tool }
    /// Like `secret-tool store`: the default collection, and an item with the
    /// same attributes there is replaced without asking.
    fn write(&mut self, label: &str, attributes: &[(&str, &str)], secret: &Secret) -> ToolEnd {
        self.calls.push("write");
        self.received.push(secret.bytes().to_vec());
        let Some(collection) = self.default.clone() else { return ToolEnd::Failed };
        if self.collections[&collection] { return ToolEnd::Locked; }
        if let Some(end) = self.write_end { return end; }
        // The service's own confirmation, which the tool waits on; this helper never sees it.
        if self.write_prompts {
            match if self.answers.is_empty() { PromptEnd::Completed } else { self.answers.remove(0) } {
                PromptEnd::Completed => (),
                PromptEnd::Dismissed => return ToolEnd::Dismissed,
                PromptEnd::Failed => return ToolEnd::Unfinished,
            }
        }
        let attributes: Vec<(String, String)> = attributes.iter().map(|(key, value)| (key.to_string(), value.to_string())).collect();
        self.items.retain(|id, (_, existing)| !(id.collection == collection && *existing == attributes));
        self.add(&collection, label, attributes);
        if self.lose_reply { ToolEnd::Unfinished } else { ToolEnd::Done }
    }
    fn delete(&mut self, item: &ItemId) -> Result<Answer, Fault> {
        self.calls.push("delete");
        if !self.items.contains_key(item) { return Err(Fault::Missing); }
        if self.collections[&item.collection] { return Err(Fault::Locked); }
        if let Some(fault) = self.delete_fault { return Err(fault); }
        if self.write_prompts { return Ok(self.ask(Pending::Delete(item.clone()))); }
        self.apply(Pending::Delete(item.clone()));
        Ok(Answer::Done)
    }
    fn prompt(&mut self, prompt: &str) -> PromptEnd {
        self.prompts.push(prompt.into());
        let Some(work) = self.pending.remove(prompt) else { return PromptEnd::Failed };
        let end = if self.answers.is_empty() { PromptEnd::Completed } else { self.answers.remove(0) };
        if end == PromptEnd::Completed { self.apply(work); }
        end
    }
    fn dismiss(&mut self, prompt: &str) { self.dismissed.push(prompt.into()); }
    fn same_service(&mut self) -> bool { !self.replaced }
}

/// Every reply, refusal value included, as the shell would receive it.
fn printed(reply: &Reply<Value>) -> String {
    match reply {
        Ok(value) => json!({"ok": true, "value": value}).to_string(),
        Err(refusal) => format!("{} {} {:?} {:?}", refusal.code, refusal.message,
                                refusal.value.as_ref().map(Value::to_string), refusal),
    }
}

fn code(reply: &Reply<Value>) -> &'static str { reply.as_ref().map(|_| "ok").unwrap_or_else(|refusal| refusal.code) }

#[test]
fn purposes_and_labels_are_plain_names() {
    for good in ["rdp", "rdp-credentials", "a", "vpn2", &"a".repeat(64)] { assert!(valid_purpose(good), "{good}"); }
    for bad in ["", "-rdp", "rdp-", "rdp--x", "Rdp", "2fa", "rdp_x", "rdp x", "로그인", &"a".repeat(65), "--replace"] {
        assert!(!valid_purpose(bad), "{bad}");
    }
    for good in ["원격 데스크톱", "RDP (office)", &"가".repeat(128)] { assert!(valid_label(good), "{good}"); }
    for bad in ["", " lead", "trail ", "--replace", "-x", "a\nb", "a\u{202e}b", "\u{200b}", &"가".repeat(129)] {
        assert!(!valid_label(bad), "{bad:?}");
    }
}

#[test]
fn item_ids_are_two_path_segments_under_the_collections() {
    assert_eq!(ItemId::from_path("/org/freedesktop/secrets/collection/login/12"), Some(id("login/12")));
    assert_eq!(id("login/12").path(), "/org/freedesktop/secrets/collection/login/12");
    for bad in ["/org/freedesktop/secrets/collection/login", "/org/freedesktop/secrets/collection/login/12/3",
                "/org/freedesktop/secrets/aliases/default/1", "/org/freedesktop/secrets/collection//1", "login/12"] {
        assert_eq!(ItemId::from_path(bad), None, "{bad}");
    }
    for bad in ["", "login", "login/", "/12", "../login/1", "login/1/2", "login/a-b", "로그인/1"] { assert_eq!(ItemId::parse(bad), None, "{bad}"); }
    assert_eq!(found(&["/org/freedesktop/secrets/collection/login/1"], &[]).unwrap().unlocked, vec![id("login/1")]);
    assert_eq!(found(&["/org/freedesktop/secrets/collection/login/1"], &["/org/example/1"]), Err(Fault::Unanswered));
}

#[test]
fn the_secret_comes_whole_from_stdin_or_not_at_all() {
    assert_eq!(secret("hunter2\n").bytes(), b"hunter2");
    assert_eq!(secret("hunter2").bytes(), b"hunter2");
    // Only one final newline is framing; inner lines are part of the value.
    assert_eq!(secret("a\nb\n\n").bytes(), b"a\nb\n");
    assert_eq!(secret(&"x".repeat(SECRET_MAX)).bytes().len(), SECRET_MAX);
    assert_eq!(secret(&format!("{}\n", "x".repeat(SECRET_MAX))).bytes().len(), SECRET_MAX);
    for bad in [&b""[..], &b"\n"[..], &b"a\0b"[..], &b"\xff\xfe"[..], &[b'x'; SECRET_MAX + 1][..], &[b'x'; SECRET_MAX + 2][..]] {
        assert!(read_secret(&mut &bad[..]).is_none(), "{} bytes", bad.len());
    }
    struct Broken;
    impl Read for Broken { fn read(&mut self, _: &mut [u8]) -> io::Result<usize> { Err(io::ErrorKind::TimedOut.into()) } }
    assert!(read_secret(&mut Broken).is_none());
    assert_eq!(format!("{:?}", secret(MARKER)), "Secret(<redacted>)");
}

#[test]
fn service_errors_keep_their_meaning() {
    assert_eq!(fault("org.freedesktop.Secret.Error.IsLocked"), Fault::Locked);
    assert_eq!(fault("org.freedesktop.Secret.Error.NoSuchObject"), Fault::Missing);
    assert_eq!(fault("org.freedesktop.DBus.Error.AccessDenied"), Fault::Refused);
    for other in ["org.freedesktop.DBus.Error.NoReply", "org.freedesktop.DBus.Error.Failed", ""] { assert_eq!(fault(other), Fault::Unanswered); }
    assert_eq!(answer("/"), Answer::Done);
    assert_eq!(answer("/org/freedesktop/secrets/prompt/u1"), Answer::Prompt("/org/freedesktop/secrets/prompt/u1".into()));
}

#[test]
fn only_marshmallow_items_are_listed_and_others_are_not_even_counted() {
    let mut vault = Fake::new();
    vault.foreign();
    vault.add("login", "Browser", vec![("application".into(), "browser".into())]);
    let rdp = vault.add("login", "원격 데스크톱", Fake::ours("rdp"));
    vault.add("session", "VPN", Fake::ours("vpn"));
    vault.collections.insert("session".into(), true);
    let all = list(&mut vault, None).unwrap();
    assert_eq!(all, json!({"state": "available", "truncated": false, "items": [
        {"id": rdp.text(), "purpose": "rdp", "label": "원격 데스크톱", "created": 1_766_000_000, "locked": false},
        {"id": "session/4", "purpose": "vpn", "label": "VPN", "created": 1_766_000_000, "locked": true}]}));
    assert!(!all.to_string().contains("Mail") && !all.to_string().contains("Browser"));
    let one = list(&mut vault, Some("rdp")).unwrap();
    assert_eq!(one["items"].as_array().unwrap().len(), 1);
    assert_eq!(list(&mut vault, Some("mail")).unwrap()["items"], json!([]));
    assert_eq!(absent(), json!({"state": "absent", "items": [], "truncated": false}));
    // A search that answers with another schema's item is not believed.
    struct Lying(Fake);
    impl Vault for Lying {
        fn default_collection(&mut self) -> Result<Option<String>, Fault> { self.0.default_collection() }
        fn locked(&mut self, collection: &str) -> Result<bool, Fault> { self.0.locked(collection) }
        fn search(&mut self, _: &[(&str, &str)]) -> Result<Found, Fault> { self.0.search(&[]) }
        fn describe(&mut self, item: &ItemId) -> Details { self.0.describe(item) }
        fn unlock(&mut self, collection: &str) -> Result<Answer, Fault> { self.0.unlock(collection) }
        fn lock(&mut self, collection: &str) -> Result<Answer, Fault> { self.0.lock(collection) }
        fn can_write(&mut self) -> bool { self.0.can_write() }
        fn write(&mut self, l: &str, a: &[(&str, &str)], s: &Secret) -> ToolEnd { self.0.write(l, a, s) }
        fn delete(&mut self, item: &ItemId) -> Result<Answer, Fault> { self.0.delete(item) }
        fn prompt(&mut self, prompt: &str) -> PromptEnd { self.0.prompt(prompt) }
        fn dismiss(&mut self, prompt: &str) { self.0.dismiss(prompt) }
        fn same_service(&mut self) -> bool { self.0.same_service() }
    }
    let mut lying = Lying(Fake::new());
    lying.0.foreign();
    assert_eq!(list(&mut lying, None).unwrap()["items"], json!([]));
}

#[test]
fn listings_are_bounded() {
    let mut vault = Fake::new();
    for _ in 0..MAX_ITEMS + 3 { vault.add("login", "x", Fake::ours("many")); }
    let value = list(&mut vault, None).unwrap();
    assert_eq!((value["items"].as_array().unwrap().len(), &value["truncated"]), (MAX_ITEMS, &json!(true)));
}

#[test]
fn a_store_is_confirmed_by_finding_the_new_item_again() {
    let mut vault = Fake::new();
    let reply = store(&mut vault, "rdp", "원격 데스크톱", secret(MARKER), false);
    let value = reply.as_ref().unwrap();
    assert_eq!(value, &json!({"stored": {"id": "login/1", "purpose": "rdp", "label": "원격 데스크톱", "locked": false},
                              "replaced": false, "unlocked": false, "relocked": false}));
    assert_eq!(vault.received, vec![MARKER.as_bytes().to_vec()]);
    assert_eq!(vault.items[&id("login/1")].1, Fake::ours("rdp"));
    assert!(vault.prompts.is_empty());
}

#[test]
fn an_existing_purpose_is_replaced_only_when_asked() {
    let mut vault = Fake::new();
    let old = vault.add("login", "old", Fake::ours("rdp"));
    let refused = store(&mut vault, "rdp", "new", secret("v2"), false);
    assert_eq!(code(&refused), "keyring-exists");
    assert_eq!(refused.unwrap_err().value.unwrap()["items"][0]["id"], old.text());
    assert!(!vault.calls.contains(&"write") && vault.items.contains_key(&old));
    let replaced = store(&mut vault, "rdp", "new", secret("v2"), true).unwrap();
    assert_eq!(replaced["replaced"], true);
    assert_eq!(vault.purposes(), ["rdp"]);
    assert_eq!(vault.items.values().next().unwrap().0, "new");
    // Never a guess among several, or in another collection.
    vault.add("session", "other", Fake::ours("rdp"));
    assert_eq!(code(&store(&mut vault, "rdp", "x", secret("v3"), true)), "keyring-ambiguous");
    let mut elsewhere = Fake::new();
    elsewhere.add("session", "other", Fake::ours("rdp"));
    assert_eq!(code(&store(&mut elsewhere, "rdp", "x", secret("v3"), true)), "keyring-ambiguous");
    assert!(!elsewhere.calls.contains(&"write"));
}

#[test]
fn another_apps_item_with_the_same_words_is_not_in_the_way() {
    let mut vault = Fake::new();
    vault.foreign();
    assert_eq!(code(&store(&mut vault, "rdp", "RDP", secret("v"), false)), "ok");
    assert_eq!(vault.items.len(), 2);
}

#[test]
fn missing_service_states_are_told_apart() {
    let mut vault = Fake::new();
    vault.default = None;
    assert_eq!(code(&store(&mut vault, "rdp", "RDP", secret("v"), false)), "keyring-no-default");
    let mut vault = Fake::new();
    vault.write_end = Some(ToolEnd::Refused);
    assert_eq!(code(&store(&mut vault, "rdp", "RDP", secret("v"), false)), "keyring-store-refused");
    vault.write_end = Some(ToolEnd::Failed);
    assert_eq!(code(&store(&mut vault, "rdp", "RDP", secret("v"), false)), "keyring-store-failed");
    vault.write_end = Some(ToolEnd::Unfinished);
    assert_eq!(code(&store(&mut vault, "rdp", "RDP", secret("v"), false)), "keyring-store-unconfirmed");
    vault.write_end = Some(ToolEnd::Done);
    assert_eq!(code(&store(&mut vault, "rdp", "RDP", secret("v"), false)), "keyring-store-unconfirmed", "exit 0 but nothing found");
    assert!(vault.items.is_empty());
    let mut vault = Fake::new();
    vault.write_prompts = true;
    vault.answers = vec![PromptEnd::Dismissed];
    assert_eq!(code(&store(&mut vault, "rdp", "RDP", secret("v"), false)), "keyring-store-dismissed");
    assert!(vault.items.is_empty());
    let mut vault = Fake::new();
    vault.replaced = true;
    assert_eq!(code(&store(&mut vault, "rdp", "RDP", secret("v"), false)), "keyring-store-unconfirmed");
    // A prompt that never answered wrote nothing; a lost reply after a write still finds the item.
    let mut vault = Fake::new();
    vault.write_prompts = true;
    vault.answers = vec![PromptEnd::Failed];
    assert_eq!(code(&store(&mut vault, "rdp", "RDP", secret("v"), false)), "keyring-store-unconfirmed");
    let mut vault = Fake::new();
    vault.lose_reply = true;
    assert_eq!(code(&store(&mut vault, "rdp", "RDP", secret("v"), false)), "ok");
    // With a replace the old item would also be found, so a lost reply proves nothing.
    vault.lose_reply = true;
    assert_eq!(code(&store(&mut vault, "rdp", "RDP", secret("v2"), true)), "keyring-store-unconfirmed");
}

/// `keyring-lock` locks the collection; the next store or delete must go
/// through the service's own unlock prompt, and a dismissed prompt changes nothing.
#[test]
fn after_a_lock_every_write_asks_the_user_again() {
    let mut vault = Fake::new();
    let kept = vault.add("login", "kept", Fake::ours("vpn"));
    assert_eq!(vault.lock("login"), Ok(Answer::Done));

    vault.answers = vec![PromptEnd::Dismissed];
    let dismissed = store(&mut vault, "rdp", "RDP", secret(MARKER), false);
    assert_eq!(code(&dismissed), "keyring-unlock-dismissed");
    assert_eq!(vault.prompts.len(), 1);
    assert!(!vault.calls.contains(&"write") && vault.received.is_empty(), "nothing was sent to the service");
    assert!(vault.collections["login"] && vault.purposes() == ["vpn"]);

    vault.answers = vec![PromptEnd::Dismissed];
    assert_eq!(code(&delete(&mut vault, &Target::Item(kept.clone()))), "keyring-unlock-dismissed");
    assert_eq!(vault.prompts.len(), 2);
    assert!(!vault.calls.contains(&"delete") && vault.items.contains_key(&kept));

    let stored = store(&mut vault, "rdp", "RDP", secret(MARKER), false).unwrap();
    assert_eq!(vault.prompts.len(), 3);
    assert_eq!((&stored["unlocked"], &stored["relocked"], &stored["stored"]["locked"]), (&json!(true), &json!(true), &json!(true)));
    assert!(vault.collections["login"], "the lock the user chose is put back");

    let deleted = delete(&mut vault, &Target::Purpose("vpn")).unwrap();
    assert_eq!(vault.prompts.len(), 4);
    assert_eq!(deleted, json!({"deleted": {"id": kept.text(), "purpose": "vpn", "label": "kept", "created": 1_766_000_000},
                               "unlocked": true, "relocked": true}));
    assert!(vault.collections["login"] && !vault.items.contains_key(&kept));

    // An unlock that cannot be shown or confirmed is not a success either.
    vault.answers = vec![PromptEnd::Failed];
    assert_eq!(code(&store(&mut vault, "other", "x", secret("v"), false)), "keyring-unlock-unconfirmed");
}

#[test]
fn a_lock_that_wants_its_own_prompt_is_withdrawn_and_reported() {
    let mut vault = Fake::new();
    vault.collections.insert("login".into(), true);
    vault.lock_prompts = true;
    let stored = store(&mut vault, "rdp", "RDP", secret("v"), false).unwrap();
    assert_eq!((&stored["unlocked"], &stored["relocked"]), (&json!(true), &json!(false)));
    assert_eq!(vault.dismissed, ["/org/freedesktop/secrets/prompt/lock"]);
}

#[test]
fn only_marshmallow_items_are_deleted_and_the_result_is_read_back() {
    let mut vault = Fake::new();
    let foreign = vault.foreign();
    // Another application's item reads exactly like one that does not exist.
    for target in [foreign.clone(), id("login/99")] {
        assert_eq!(code(&delete(&mut vault, &Target::Item(target))), "keyring-item-missing");
    }
    assert!(!vault.calls.contains(&"delete") && vault.items.contains_key(&foreign));
    assert_eq!(code(&delete(&mut vault, &Target::Purpose("rdp"))), "keyring-item-missing");

    let one = vault.add("login", "one", Fake::ours("rdp"));
    let two = vault.add("session", "two", Fake::ours("rdp"));
    let ambiguous = delete(&mut vault, &Target::Purpose("rdp"));
    assert_eq!(code(&ambiguous), "keyring-ambiguous");
    assert_eq!(ambiguous.unwrap_err().value.unwrap()["items"].as_array().unwrap().len(), 2);

    vault.keep_deleted = true;
    assert_eq!(code(&delete(&mut vault, &Target::Item(one.clone()))), "keyring-delete-failed");
    vault.keep_deleted = false;
    vault.write_prompts = true;
    vault.answers = vec![PromptEnd::Dismissed];
    assert_eq!(code(&delete(&mut vault, &Target::Item(one.clone()))), "keyring-delete-dismissed");
    vault.write_prompts = false;
    vault.delete_fault = Some(Fault::Refused);
    assert_eq!(code(&delete(&mut vault, &Target::Item(one.clone()))), "keyring-delete-refused");
    vault.delete_fault = None;
    vault.replaced = true;
    assert_eq!(code(&delete(&mut vault, &Target::Item(two.clone()))), "keyring-delete-unconfirmed");
    vault.replaced = false;
    assert_eq!(delete(&mut vault, &Target::Item(one.clone())).unwrap()["deleted"]["id"], one.text());
    assert!(vault.items.contains_key(&foreign) && !vault.items.contains_key(&one));
}

/// The secret reaches the service and nothing else: no reply, refusal,
/// listing or debug text carries it, whatever the outcome.
#[test]
fn the_secret_never_leaves_through_a_reply() {
    let mut replies = Vec::new();
    let mut fresh = Fake::new();
    replies.push(store(&mut fresh, "rdp", "RDP", secret(MARKER), false));
    replies.push(store(&mut fresh, "rdp", "RDP", secret(MARKER), false));
    replies.push(store(&mut fresh, "rdp", "RDP", secret(MARKER), true));
    replies.push(list(&mut fresh, None));
    replies.push(delete(&mut fresh, &Target::Purpose("rdp")));
    let mut locked = Fake::new();
    locked.collections.insert("login".into(), true);
    locked.answers = vec![PromptEnd::Dismissed];
    replies.push(store(&mut locked, "rdp", "RDP", secret(MARKER), false));
    for end in [ToolEnd::Locked, ToolEnd::Refused, ToolEnd::Failed, ToolEnd::Unfinished, ToolEnd::Dismissed] {
        let mut failing = Fake::new();
        failing.write_end = Some(end);
        replies.push(store(&mut failing, "rdp", "RDP", secret(MARKER), false));
    }
    let mut prompting = Fake::new();
    prompting.write_prompts = true;
    prompting.answers = vec![PromptEnd::Dismissed];
    replies.push(store(&mut prompting, "rdp", "RDP", secret(MARKER), false));
    let mut none = Fake::new();
    none.default = None;
    replies.push(store(&mut none, "rdp", "RDP", secret(MARKER), false));
    assert!(fresh.received.iter().all(|sent| sent == MARKER.as_bytes()) && !fresh.received.is_empty());
    let codes: BTreeSet<&str> = replies.iter().map(code).collect();
    assert!(codes.len() >= 7, "{codes:?}");
    for reply in &replies {
        let text = printed(reply);
        assert!(!text.contains(MARKER) && !text.contains("leak-marker"), "{text}");
    }
}

/// Nothing in these helpers prints: the reply on stdout is the only output,
/// and the secret only ever comes from stdin. The one program run is the
/// store tool, and the one environment read is the bus names passed to it.
/// No secret is ever sent over the bus from here.
#[test]
fn the_helpers_never_print_and_run_only_the_store_tool() {
    let bus = include_str!("keyring.rs");
    for (name, source) in [("keyring.rs", bus), ("keyring_items.rs", include_str!("keyring_items.rs"))] {
        for word in ["println!", "eprintln!", "print!(", "eprint!(", "dbg!", "args_os", "env::vars", "env::set_var", "Command::new(\"",
                     "OpenSession", "CreateItem", "GetSecret", "SetSecret", "\"plain\"", "/bin/sh", ".arg(secret", ".env(\""] {
            assert!(!source.contains(word), "{name} uses {word}");
        }
    }
    let items = include_str!("keyring_items.rs");
    for word in ["Command::new", "env::var", "std::env", "process::"] { assert!(!items.contains(word), "keyring_items.rs uses {word}"); }
    assert_eq!(bus.matches("Command::new(").count(), 1);
    assert_eq!(bus.matches("Command::new(&plan.program)").count(), 1);
    assert_eq!(bus.matches("env::var").count(), 1);
    assert_eq!(bus.matches("items::tool_plan(&program, label, attributes, |name| std::env::var_os(name))").count(), 1);
    assert_eq!(bus.matches(".env_clear()").count(), 1);
}

#[test]
fn without_the_store_tool_nothing_is_asked_or_sent() {
    let mut vault = Fake::new();
    vault.tool = false;
    vault.collections.insert("login".into(), true);
    assert_eq!(code(&store(&mut vault, "rdp", "RDP", secret(MARKER), false)), "keyring-store-tool-missing");
    assert!(vault.calls.is_empty() && vault.prompts.is_empty() && vault.received.is_empty());
    assert!(vault.collections["login"] && vault.items.is_empty());
}

/// The tool replaces an item with the same attributes without asking, so the
/// last look comes after the unlock prompt, right before the tool runs.
#[test]
fn what_changed_during_the_unlock_prompt_is_seen_before_the_tool_runs() {
    let mut vault = Fake::new();
    vault.collections.insert("login".into(), true);
    vault.appears_on_unlock = Some("rdp");
    let raced = store(&mut vault, "rdp", "RDP", secret(MARKER), false);
    assert_eq!(code(&raced), "keyring-exists");
    assert_eq!(raced.unwrap_err().value.unwrap()["items"][0]["label"], "raced");
    assert!(!vault.calls.contains(&"write") && vault.received.is_empty());
    assert!(vault.collections["login"], "the lock this request lifted is put back");
    assert_eq!(vault.items.values().next().unwrap().0, "raced");

    // With --replace that one item may be replaced, and the reply says so.
    let mut vault = Fake::new();
    vault.collections.insert("login".into(), true);
    vault.appears_on_unlock = Some("rdp");
    let replaced = store(&mut vault, "rdp", "RDP", secret("v"), true).unwrap();
    assert_eq!((&replaced["replaced"], &replaced["relocked"]), (&json!(true), &json!(true)));
    assert_eq!((vault.purposes(), vault.items.values().next().unwrap().0.as_str()), (vec!["rdp".to_owned()], "RDP"));

    let mut vault = Fake::new();
    vault.collections.insert("login".into(), true);
    vault.default_on_unlock = Some("session");
    assert_eq!(code(&store(&mut vault, "rdp", "RDP", secret("v"), false)), "keyring-unconfirmed");
    assert!(!vault.calls.contains(&"write") && vault.collections["login"]);

    let mut vault = Fake::new();
    vault.collections.insert("login".into(), true);
    vault.stay_locked = true;
    assert_eq!(code(&store(&mut vault, "rdp", "RDP", secret("v"), false)), "keyring-locked");
    assert_eq!(vault.prompts.len(), 1);
    assert!(!vault.calls.contains(&"write") && vault.received.is_empty());
}

#[test]
fn the_store_tool_is_found_only_in_fixed_directories() {
    assert_eq!(TOOL_DIRS, ["/usr/bin", "/bin"]);
    let asked = std::cell::RefCell::new(Vec::new());
    let found = find_tool(&TOOL_DIRS, |path| { asked.borrow_mut().push(path.to_owned()); path.starts_with("/bin") });
    assert_eq!(found.as_deref(), Some(Path::new("/bin/secret-tool")));
    assert_eq!(asked.into_inner(), [PathBuf::from("/usr/bin/secret-tool"), PathBuf::from("/bin/secret-tool")]);
    assert_eq!(find_tool(&TOOL_DIRS, |_| false), None);
}

/// The secret is never an argument or an environment value: the plan is made
/// without it, and only the bus names are taken from this process.
#[test]
fn the_store_command_is_fixed_and_carries_no_secret() {
    let asked = std::cell::RefCell::new(Vec::new());
    let plan = tool_plan(Path::new("/usr/bin/secret-tool"), "원격 데스크톱 = RDP", &attributes(Some("rdp")), |name| {
        asked.borrow_mut().push(name.to_owned());
        match name {
            "DBUS_SESSION_BUS_ADDRESS" => Some("unix:path=/run/user/1000/bus".into()),
            "XDG_RUNTIME_DIR" => Some(OsString::new()),
            _ => Some(MARKER.into()),
        }
    });
    assert_eq!(asked.into_inner(), TOOL_ENV);
    assert_eq!(plan, ToolPlan {
        program: "/usr/bin/secret-tool".into(),
        args: ["store", "--label=원격 데스크톱 = RDP", "xdg:schema", "org.marshmallow.Secret", "purpose", "rdp"].map(String::from).to_vec(),
        env: vec![("LC_ALL", "C".into()), ("PATH", "/usr/bin:/bin".into()), ("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus".into())],
    });
    let shown = format!("{plan:?}");
    assert!(!shown.contains(MARKER) && !shown.contains("leak-marker"), "{shown}");
}

#[test]
fn the_tool_ending_is_read_from_its_exit_code_and_last_words() {
    let value = secret(MARKER);
    let end = |code: i32, text: &str| tool_end(Some((code, text.as_bytes())), &value);
    assert_eq!(tool_end(None, &value), ToolEnd::Unfinished);
    assert_eq!(end(0, "anything"), ToolEnd::Done);
    assert_eq!(end(1, "secret-tool: Cannot create an item in a locked collection\n"), ToolEnd::Locked);
    assert_eq!(end(1, "secret-tool: Prompt was dismissed"), ToolEnd::Dismissed);
    assert_eq!(end(1, "secret-tool: Operation was cancelled"), ToolEnd::Dismissed);
    assert_eq!(end(1, "secret-tool: org.freedesktop.DBus.Error.AccessDenied: Access denied"), ToolEnd::Refused);
    assert_eq!(end(1, "secret-tool: The name org.freedesktop.secrets was not provided by any .service files"), ToolEnd::Failed);
    assert_eq!(end(139, ""), ToolEnd::Failed);
    // Only the end of a long output counts.
    assert_eq!(end(1, format!("locked {}", "x".repeat(TOOL_TAIL)).as_str()), ToolEnd::Failed);
    // Output that repeats the secret is never read, whatever else it says.
    assert_eq!(end(1, format!("locked: {MARKER}").as_str()), ToolEnd::Failed);
}
