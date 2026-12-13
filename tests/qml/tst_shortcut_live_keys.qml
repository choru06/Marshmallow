// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

// The shortcut guide's live keys. The compositor's `msg` client is the Process
// stand-in here, so no compositor is asked; the tests print what it would
// print. How a reply is read and laid over the catalog is checked in
// tests/test_shortcut_binds.js.
Item {
    id: root
    width: 480
    height: 640

    QtObject {
        id: palette
        property color card: "#fff0f0"
        property color paper: "#fff8f8"
        property color tint: "#f5d1d8"
        property color pressed: "#eec4cc"
        property color hover: "#fbe9ec"
        property color berry: "#934358"
        property color secondary: "#7b5d66"
        property color ink: "#493239"
        property color stroke: "#cba4af"
        property bool isDark: false
        property bool motionEnabled: false
        property bool animationsEnabled: false
        property bool reducedMotion: true
        property bool fades: false
        property real motionStrength: 0
        property real travel: 0
        property int radius: 16
        property int surfaceRoundness: 16
        property string fontFamily: "sans"
        property var typeScale: ({caption: 13, control: 15, body: 16})
        property string material: "milk"
        property string decoration: "none"
        property string pressResponse: "classic"
        property var surfaceMaterials: ({})
        property var effectLayers: []
        property int effectStrength: 0
        property int glossStrength: 0
        property int textureStrength: 0
        property int decorationStrength: 0
        function fontAxes(weight) { return {}; }
        function duration(ms) { return 0; }
    }
    QtObject {
        id: model
        readonly property var theme: palette
        property bool standaloneMode: true
        property bool profileShortcuts: true
        property var profileKeymap: ({})
        property string profileBackend: "marshmallow"
        property bool taskManagerShortcut: false
        property bool magnifierAvailable: false
    }
    Component {
        id: sourceComponent
        Shell.ShortcutLiveKeys {
            backend: "marshmallow"
            program: "fixture-compositor"
        }
    }
    Component {
        id: guideComponent
        Shell.ShortcutGuide {
            width: 440
            height: 420
            stateModel: model
        }
    }

    TestCase {
        id: test
        name: "ShortcutLiveKeys"
        when: windowShown

        function init() {
            model.standaloneMode = true;
            model.profileShortcuts = true;
            model.profileBackend = "marshmallow";
        }
        // A client's exit is noticed on the next turn; let it finish first.
        function cleanup() { wait(0); }

        function part(owner, name) {
            const item = findChild(owner, name);
            verify(item, name);
            return item;
        }
        // Ends a wait now instead of sleeping through it.
        function fire(owner, name) {
            const timer = part(owner, name);
            timer.stop();
            timer.triggered();
        }
        function shell(keys, call) { return {keys: keys, action: "spawn", shell: call, "default": false}; }
        function builtIn(keys, action) { return {keys: keys, action: action, "default": true}; }
        // What a generated login profile binds, with the changes a test asks for.
        function rows(changes) {
            const list = [
                builtIn("Super+Q", "close"), builtIn("Super+Up", "toggle-maximize"), builtIn("Super+Left", "snap-left"),
                shell("Super+A", "toggleApps"), shell("Super+W", "toggleWindows"),
                shell("Alt+Tab", "switcher next"), shell("Super+Tab", "switcher next"),
                shell("Alt+Shift+Tab", "switcher previous"), shell("Super+Shift+Tab", "switcher previous"),
                shell("Super+C", "toggleControls"), shell("Super+N", "toggleNotifications"),
                shell("Super+I", "toggleIsland"), shell("Super+D", "toggleDock"),
                shell("Super+Shift+S", "capture region"), shell("Print", "capture full"),
                shell("Super+L", "lockScreen"), shell("Super+E", "openFileManager"), shell("Super+V", "openClipboard")
            ];
            const dropped = changes && changes.without || [];
            return list.filter(row => !dropped.includes(row.keys)).concat(changes && changes.add || []);
        }
        function reply(list) { return JSON.stringify({ok: true, binds: list, super_tap: null}) + "\n"; }
        // The client printed `text` and ended.
        function answer(client, text, code) {
            client.stdout.text = text;
            client.stdout.streamFinished();
            client.running = false;
            client.exited(code === undefined ? 0 : code, 0);
        }
        function makeSource(properties) {
            const source = createTemporaryObject(sourceComponent, root, properties || {wanted: true});
            verify(source);
            return source;
        }
        function makeGuide() {
            const guide = createTemporaryObject(guideComponent, root);
            verify(guide);
            wait(20);
            return guide;
        }
        function row(guide, group, id) { return findChild(guide, "shortcut_" + group + "_" + id); }

        function test_only_the_marshmallow_compositor_is_asked_and_only_while_wanted() {
            failOnWarning(/.?/);
            const idle = makeSource({wanted: false});
            const quiet = part(idle, "shortcutLiveClient");
            verify(!quiet.running);
            compare(idle.phase, "idle");
            compare(idle.live, null);
            idle.wanted = true;
            verify(quiet.running);
            compare(quiet.command, ["fixture-compositor", "msg", "binds"]);
            compare(idle.phase, "asking");
            verify(!quiet.stdinEnabled, "nothing is written to the client");
            compare(quiet.writes.length, 0);

            for (const backend of ["", "niri", "hyprland", "kwin", "Marshmallow"]) {
                const other = makeSource({wanted: true, backend: backend});
                verify(!other.supported, backend);
                verify(!part(other, "shortcutLiveClient").running, backend);
                compare(other.phase, "idle");
            }
            const unnamed = makeSource({wanted: true, program: ""});
            verify(!part(unnamed, "shortcutLiveClient").running, "no program, no client");
            compare(unnamed.phase, "unavailable");
        }

        function test_a_reply_becomes_the_live_keys_in_either_signal_order() {
            failOnWarning(/.?/);
            const first = makeSource();
            answer(part(first, "shortcutLiveClient"), reply(rows()));
            compare(first.phase, "known");
            compare(first.live.rows.length, rows().length);
            compare(first.live.rows[0].caps, ["Super", "Q"]);
            verify(!part(first, "shortcutLiveDeadline").running);

            // The exit is reported before the output has been delivered.
            const second = makeSource();
            const client = part(second, "shortcutLiveClient");
            client.running = false;
            client.exited(0, 0);
            compare(second.phase, "asking");
            verify(part(second, "shortcutLiveDrain").running, "the output is waited for");
            client.stdout.text = reply(rows());
            client.stdout.streamFinished();
            compare(second.phase, "known");
            compare(second.live.rows.length, rows().length);
            verify(!part(second, "shortcutLiveDrain").running);
        }

        function test_no_usable_answer_leaves_no_live_keys() {
            failOnWarning(/.?/);
            // An older compositor refuses the request: its client prints nothing and fails.
            const older = makeSource();
            answer(part(older, "shortcutLiveClient"), "", 1);
            compare(older.phase, "unavailable");
            compare(older.live, null);

            for (const text of ['{"ok":false,"error":"unknown request"}\n', "not json\n", '{"ok":true}\n', ""]) {
                const source = makeSource();
                answer(part(source, "shortcutLiveClient"), text);
                compare(source.phase, "unavailable", text);
                compare(source.live, null);
            }
            // A good reply from a client that then failed is not trusted either.
            const failed = makeSource();
            answer(part(failed, "shortcutLiveClient"), reply(rows()), 2);
            compare(failed.phase, "unavailable");
            compare(failed.live, null);
            const crashed = makeSource();
            const client = part(crashed, "shortcutLiveClient");
            client.stdout.text = reply(rows());
            client.stdout.streamFinished();
            client.running = false;
            client.exited(0, 1);
            compare(crashed.phase, "unavailable");

            // It ended without printing anything at all.
            const silent = makeSource();
            const mute = part(silent, "shortcutLiveClient");
            mute.running = false;
            mute.exited(0, 0);
            compare(silent.phase, "asking");
            fire(silent, "shortcutLiveDrain");
            compare(silent.phase, "unavailable");
            compare(silent.live, null);
        }

        function test_a_compositor_that_does_not_answer_is_given_up_on() {
            failOnWarning(/.?/);
            const source = makeSource();
            const client = part(source, "shortcutLiveClient");
            verify(part(source, "shortcutLiveDeadline").running);
            compare(part(source, "shortcutLiveDeadline").interval, source.timeoutMs);
            fire(source, "shortcutLiveDeadline");
            verify(!client.running, "the client is stopped");
            compare(source.phase, "unavailable");
            compare(source.live, null);
            // What it prints after that is not used.
            client.stdout.text = reply(rows());
            client.stdout.streamFinished();
            client.exited(0, 0);
            compare(source.phase, "unavailable");
            compare(source.live, null);
        }

        function test_it_asks_again_each_time_the_guide_returns_and_keeps_the_last_answer_meanwhile() {
            failOnWarning(/.?/);
            const source = makeSource();
            const client = part(source, "shortcutLiveClient");
            answer(client, reply(rows()));
            compare(source.live.rows.length, rows().length);
            source.wanted = false;
            compare(source.phase, "idle");
            verify(source.live !== null, "the answer is kept while the guide is away");
            verify(!client.running);

            source.wanted = true;
            verify(client.running, "asked again");
            compare(source.phase, "asking");
            compare(source.live.rows.length, rows().length, "the list does not jump while asking");
            answer(client, reply(rows({without: ["Super+D"]})));
            compare(source.phase, "known");
            compare(source.live.rows.length, rows().length - 1);

            // A reading that fails replaces a good one: old keys are not shown as current.
            source.wanted = false;
            source.wanted = true;
            answer(client, "", 1);
            compare(source.phase, "unavailable");
            compare(source.live, null);
        }

        function test_an_answer_nobody_waited_for_is_dropped_and_asked_for_again() {
            failOnWarning(/.?/);
            const source = makeSource();
            const client = part(source, "shortcutLiveClient");
            source.wanted = false;
            verify(!client.running, "the client is stopped when the guide goes away");
            compare(source.phase, "idle");
            source.wanted = true;
            compare(source.phase, "asking");
            verify(!client.running, "the old client is let go first");
            // The old client ends; what it printed belongs to nobody.
            client.stdout.text = reply(rows({without: ["Super+A"]}));
            client.stdout.streamFinished();
            client.exited(0, 0);
            compare(source.live, null);
            tryCompare(client, "running", true);
            compare(source.phase, "asking");
            answer(client, reply(rows()));
            compare(source.phase, "known");
            compare(source.live.rows.length, rows().length);

            // Leaving for good: the late answer changes nothing.
            const gone = makeSource();
            const late = part(gone, "shortcutLiveClient");
            gone.wanted = false;
            late.stdout.text = reply(rows());
            late.stdout.streamFinished();
            late.exited(0, 0);
            wait(0);
            compare(gone.phase, "idle");
            compare(gone.live, null);
            verify(!late.running);
        }

        function test_another_compositors_session_forgets_the_keys() {
            failOnWarning(/.?/);
            const source = makeSource();
            answer(part(source, "shortcutLiveClient"), reply(rows()));
            compare(source.phase, "known");
            source.backend = "niri";
            compare(source.phase, "idle");
            compare(source.live, null);
        }

        function test_the_guide_shows_the_keys_that_really_work() {
            const guide = makeGuide();
            const client = part(guide, "shortcutLiveClient");
            verify(client.running, "the guide asks when it is shown");
            compare(client.command, ["marshmallow-compositor", "msg", "binds"]);
            const status = part(guide, "shortcutLiveStatus");
            // Until the answer arrives the built-in list stands, without a remark.
            compare(row(guide, "global", "apps").Accessible.name, "앱 보관함 열기, Super 또는 Super + A 키");
            verify(!status.visible);
            compare(findChild(guide, "shortcutGroup_window"), null);

            answer(client, reply(rows({without: ["Super+A"], add: [shell("Super+Ctrl+K", "toggleApps")]})));
            tryVerify(() => row(guide, "global", "apps").Accessible.name === "앱 보관함 열기, Super + Ctrl + K 키");
            wait(50);
            compare(guide.issueCount, 0);
            verify(status.visible);
            compare(status.text, "지금 실제로 동작하는 키예요.");
            // The compositor's own window keys are listed after the global ones.
            verify(findChild(guide, "shortcutGroup_window") !== null);
            compare(part(guide, "shortcutGroupTitle_window").text, "창 관리");
            compare(row(guide, "window", "close").Accessible.name, "창 닫기, Super + Q 키");
            compare(row(guide, "window", "snap-left").Accessible.name, "창을 왼쪽 절반에 붙이기, Super + 왼쪽 화살표 키");
            compare(row(guide, "window", "minimize"), null, "an action without a key is not listed there");
            // A row without a note keeps its shape.
            const apps = row(guide, "global", "apps");
            compare(apps.noteSpace, 0);
            verify(!findChild(apps, "shortcutNote").visible);
            verify(apps.height >= 48);
            verify(row(guide, "sheet", "back") !== null, "the shell's own keys stay");
        }

        function test_missing_and_overridden_keys_are_said_on_their_rows() {
            const guide = makeGuide();
            answer(part(guide, "shortcutLiveClient"), reply(rows({without: ["Super+D"], add: [
                {keys: "Super+D", action: "spawn", "default": false}, builtIn("Escape", "close")]})));
            tryVerify(() => row(guide, "global", "dock").Accessible.name.includes("지정된 키가 없어요"));
            wait(50);
            const dock = row(guide, "global", "dock");
            compare(dock.Accessible.name, "앱 바 열기, 지정된 키가 없어요. Super + D 키는 지금 ‘다른 프로그램 실행’에 쓰여요.");
            const note = findChild(dock, "shortcutNote");
            verify(note.visible);
            compare(note.text, "지정된 키가 없어요. Super + D 키는 지금 ‘다른 프로그램 실행’에 쓰여요.");
            compare(findChild(dock, "shortcutKeys").width, 0, "no key cap is drawn for it");
            // The note sits under the action, inside the row.
            verify(dock.noteSpace > 0);
            verify(dock.height >= 48 + dock.noteSpace);
            verify(note.y >= 10 && note.y + note.height <= dock.height - 9);
            verify(note.x >= 16 && note.x + note.width <= dock.width - 15);
            verify(dock.activeFocusOnTab, "a screen reader can still reach the row");

            const back = row(guide, "sheet", "back");
            compare(back.Accessible.name,
                "한 단계 뒤로 가거나 닫기, Escape 키. Escape 키는 전역 단축키 ‘창 닫기’에 먼저 쓰여서 여기서는 동작하지 않을 수 있어요.");
            const warning = findChild(back, "shortcutNote");
            verify(warning.visible);
            verify(warning.text.startsWith("Esc 키는 전역 단축키 ‘창 닫기’에"));
            verify(findChild(back, "shortcutKeys").width > 0, "the panel's own key is still shown");
            const caps = findChild(back, "shortcutKeys");
            verify(caps.y + caps.height <= warning.y + 1, "the keys stay above the note");

            const status = part(guide, "shortcutLiveStatus");
            verify(guide.issueCount >= 2);
            compare(status.text, "지금 실제로 동작하는 키예요. 키가 없거나 겹치는 동작이 " + guide.issueCount + "개 있어요.");
            // An action without a key is still found by its name.
            const field = part(guide, "shortcutSearch");
            field.text = "앱 바 열기";
            tryVerify(() => row(guide, "global", "dock") !== null && row(guide, "global", "apps") === null);
            verify(!status.visible, "the search result takes the remark's place");
            field.text = "";
        }

        function test_an_unreadable_compositor_leaves_the_built_in_list_and_says_so() {
            const guide = makeGuide();
            answer(part(guide, "shortcutLiveClient"), "", 1);
            const status = part(guide, "shortcutLiveStatus");
            tryCompare(status, "visible", true);
            compare(status.text, "지금 쓰는 키를 읽지 못해서 기본 단축키를 보여 줘요.");
            compare(guide.liveKeys, null);
            compare(row(guide, "global", "apps").Accessible.name, "앱 보관함 열기, Super 또는 Super + A 키");
            compare(findChild(guide, "shortcutGroup_window"), null);
            compare(guide.issueCount, 0);
        }

        function test_other_sessions_never_start_the_client() {
            model.profileBackend = "niri";
            const other = makeGuide();
            verify(!part(other, "shortcutLiveClient").running);
            verify(!part(other, "shortcutLiveStatus").visible);
            model.profileBackend = "marshmallow";
            model.standaloneMode = false;
            const plasma = makeGuide();
            verify(!part(plasma, "shortcutLiveClient").running, "outside the standalone session nothing is asked");
            verify(!part(plasma, "shortcutLiveStatus").visible);
        }
    }
}
