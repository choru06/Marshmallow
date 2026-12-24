// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

// The guide's card about typing Korean. The daemon's helper is the Process
// stand-in here, so no daemon, bus or fcitx5 is asked; the tests print what
// `--helper hangul-input` would print. How a reply is read and worded is
// checked in tests/test_hangul_input_logic.js, the helper itself in
// companion-shell/standalone/rust/src/hangul_input_tests.rs.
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
        property bool tipsSeen: false
        function fontAxes(weight) { return {}; }
        function setOption(key, value) { palette[key] = value; }
        function duration(ms) { return 0; }
    }
    QtObject {
        id: model
        readonly property var theme: palette
        property bool standaloneMode: true
        property bool profileShortcuts: true
        property var profileKeymap: ({})
        function openPage(destination) {}
        function closeSheet() { return true; }
    }
    Component {
        id: noticeComponent
        Shell.HangulInputNotice {
            width: 400
            // Not the bare id: an Item has a `palette` of its own.
            theme: model.theme
            daemon: "/fixture/marshmallow-daemon"
        }
    }
    Component {
        id: guideComponent
        Shell.Tips {
            width: 440
            height: 600
            stateModel: model
        }
    }

    TestCase {
        id: test
        name: "HangulInputNotice"
        when: windowShown

        function init() {
            model.standaloneMode = true;
            palette.typeScale = ({caption: 13, control: 15, body: 16});
        }
        // A helper's exit is noticed on the next turn; let it finish first.
        function cleanup() { wait(0); }

        function part(owner, name) {
            const item = findChild(owner, name);
            verify(item, name);
            return item;
        }
        function report(state, extra) {
            const base = {schema: 1, state: state, framework: "running", installed: true, configured: null, available: null,
                          canAdd: false, group: null, ids: null, toggleKeys: null};
            return Object.assign(base, extra || {});
        }
        function missing(extra) {
            return report("engine-missing", Object.assign({configured: false, available: true, canAdd: true,
                                                           group: "기본", ids: ["keyboard-us", "mozc"]}, extra || {}));
        }
        function ready(extra) {
            return report("ready", Object.assign({configured: true, available: true, group: "기본",
                                                  ids: ["keyboard-us", "mozc", "hangul"]}, extra || {}));
        }
        function stopped() { return report("framework-missing", {framework: "not-running"}); }
        function absent() { return report("framework-missing", {framework: "not-running", installed: false}); }
        // The words after `--helper hangul-input` of the request that is waiting.
        function asked(card) {
            const worker = part(card, "bridgeWorker");
            verify(worker.running, "a request is waiting");
            compare(worker.command.slice(0, 3), ["/fixture/marshmallow-daemon", "--helper", "hangul-input"]);
            return worker.command.slice(3);
        }
        // The helper printed `value` and ended.
        function answer(card, value) {
            const worker = part(card, "bridgeWorker");
            verify(worker.running, "a request is waiting");
            const before = card.known;
            worker.stdout.text = JSON.stringify(value);
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(value.ok ? 0 : 1, 0);
            tryVerify(() => card.known !== before, 2000, "the reply was taken");
        }
        function shownCard(reply) {
            const card = createTemporaryObject(noticeComponent, root, {wanted: true});
            verify(card);
            compare(asked(card), ["status"]);
            answer(card, {ok: true, value: reply});
            return card;
        }
        function press(card) {
            const button = part(card, "hangulInputAction");
            verify(button.visible && button.enabled, "the action can be pressed");
            mouseClick(button);
        }

        function test_without_the_daemon_nothing_is_asked_or_shown() {
            const card = createTemporaryObject(noticeComponent, root, {daemon: "", wanted: true});
            verify(card);
            verify(!card.supported);
            verify(!part(card, "bridgeWorker").running, "nothing to ask");
            verify(!card.visible);
            verify(!card.ask("status") && !card.ask("add"));
            verify(!part(card, "bridgeWorker").running);
        }

        function test_the_guide_looks_once_it_is_shown_and_says_nothing_until_it_knows() {
            const card = createTemporaryObject(noticeComponent, root, {});
            verify(card);
            verify(!part(card, "bridgeWorker").running, "a guide that is not on screen does not look");
            card.wanted = true;
            compare(asked(card), ["status"]);
            verify(!card.visible, "no card while nothing is known");
            answer(card, {ok: true, value: missing()});
            verify(card.visible);
            compare(part(card, "hangulInputTitle").text, "한글 입력이 아직 없어요");
            compare(part(card, "hangulInputTitle").Accessible.role, Accessible.Heading);
            verify(part(card, "hangulInputBody").text.indexOf("맨 뒤에 한글을 추가") >= 0);
            verify(!part(card, "hangulInputNote").visible);
            const button = part(card, "hangulInputAction");
            verify(button.visible && button.enabled);
            compare(button.text, "한글 입력 추가");
            compare(button.Accessible.name, "한글 입력 추가");
            verify(button.width >= 48 && button.height >= 48, "a touch target");
            verify(card.height >= button.height, "the card has room for what it shows");
        }

        function test_a_session_that_cannot_be_read_shows_no_card() {
            const unknown = shownCard(report("unknown", {framework: "unknown"}));
            verify(!unknown.visible);
            const card = createTemporaryObject(noticeComponent, root, {wanted: true});
            // The helper could not start, or printed something else.
            const worker = part(card, "bridgeWorker");
            const before = card.known;
            worker.stdout.text = "not json";
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(2, 0);
            tryVerify(() => card.known !== before);
            verify(!card.visible);
            verify(!worker.running, "it does not keep asking");
        }

        function test_adding_then_taking_it_back_is_one_tap_each() {
            const card = shownCard(missing({toggleKeys: ["Control+space"]}));
            const button = part(card, "hangulInputAction");
            press(card);
            const add = asked(card);
            compare(add[0], "add");
            compare(JSON.parse(add[1]), {group: "기본", ids: ["keyboard-us", "mozc"]});
            compare(add.length, 2);
            verify(!button.enabled, "one request at a time");
            compare(button.Accessible.description, "확인하는 중이에요.");
            answer(card, {ok: true, value: {added: true, undo: {group: "기본", ids: ["keyboard-us", "mozc"]},
                                            status: ready({toggleKeys: ["Control+space"]})}});
            compare(part(card, "hangulInputTitle").text, "한글 입력을 추가했어요");
            compare(part(card, "hangulInputBody").text, "이제 한글을 입력할 수 있어요. 한영 전환은 Ctrl+Space 키예요.");
            compare(button.text, "되돌리기");
            compare(button.Accessible.name, "한글 입력 추가 되돌리기");
            verify(button.enabled);
            press(card);
            const restore = asked(card);
            compare(restore[0], "restore");
            compare(JSON.parse(restore[1]), {group: "기본", ids: ["keyboard-us", "mozc"]});
            answer(card, {ok: true, value: {restored: true, status: missing()}});
            compare(part(card, "hangulInputTitle").text, "한글 입력이 아직 없어요");
            verify(part(card, "hangulInputBody").text.indexOf("원래 목록으로 되돌렸어요.") === 0);
            compare(button.text, "한글 입력 추가");
            verify(!part(card, "bridgeWorker").running, "nothing else is asked");
        }

        function test_a_refusal_is_said_and_the_card_stays_true() {
            const card = shownCard(missing());
            const note = part(card, "hangulInputNote");
            press(card);
            // The list changed since it was shown: the refusal carries the list as it is now.
            answer(card, {ok: false, error: "hangul-changed", message: "보이지 않는 문장",
                          value: {status: missing({ids: ["keyboard-us"]})}});
            verify(note.visible);
            compare(note.text, "그 사이 입력기 목록이 바뀌어서 그대로 두었어요.");
            compare(note.Accessible.role, Accessible.AlertMessage);
            verify(!part(card, "bridgeWorker").running, "the refusal already said what is true");
            press(card);
            compare(JSON.parse(asked(card)[1]), {group: "기본", ids: ["keyboard-us"]}, "the next tap describes the list as it is now");
            // fcitx5 stopped meanwhile: the refusal says nothing about the state, so the card looks again by itself.
            answer(card, {ok: false, error: "hangul-framework", message: "보이지 않는 문장"});
            compare(asked(card), ["status"]);
            answer(card, {ok: true, value: absent()});
            compare(part(card, "hangulInputTitle").text, "한글 입력기가 설치되어 있지 않아요");
            verify(!note.visible);
            const button = part(card, "hangulInputAction");
            compare(button.text, "다시 확인");
            compare(button.Accessible.name, "한글 입력 다시 확인");
            press(card);
            compare(asked(card), ["status"]);
            answer(card, {ok: false, error: "hangul-bus", message: "보이지 않는 문장"});
            compare(part(card, "hangulInputTitle").text, "한글 입력기가 설치되어 있지 않아요", "what was known stays");
            compare(note.text, "지금은 확인하지 못했어요. 잠시 뒤 다시 확인해 주세요.");
            press(card);
            answer(card, {ok: true, value: ready()});
            compare(part(card, "hangulInputTitle").text, "한글 입력이 준비되어 있어요");
            verify(!note.visible && !button.visible, "nothing left to do");
        }

        function test_an_installed_input_method_that_is_off_is_switched_on_with_one_tap() {
            const card = shownCard(stopped());
            const title = part(card, "hangulInputTitle");
            const note = part(card, "hangulInputNote");
            const button = part(card, "hangulInputAction");
            compare(title.text, "입력기가 실행되고 있지 않아요");
            compare(part(card, "hangulInputBody").text, "Fcitx5가 꺼져 있어서 한글을 입력할 수 없어요. 여기서 바로 켤 수 있어요.");
            compare(button.text, "Fcitx5 켜기");
            compare(button.Accessible.name, "한글 입력기 Fcitx5 켜기");
            verify(button.accent, "the one thing to do");
            verify(!note.visible);
            press(card);
            compare(asked(card), ["start"], "nothing else is named: there is no list yet");
            verify(!button.enabled, "one request at a time");
            compare(button.disabledReason, "켜는 중이에요.");
            // It came up with a list that has no hangul yet.
            answer(card, {ok: true, value: {started: true, status: missing()}});
            verify(!part(card, "bridgeWorker").running, "the reply already said what is true");
            compare(title.text, "한글 입력이 아직 없어요");
            verify(note.visible);
            verify(note.text.startsWith("Fcitx5를 켰어요."), note.text);
            verify(note.text.includes("이미 열려 있던 앱은 다시 열어야"), note.text);
            compare(button.text, "한글 입력 추가");
            // The next step is the tap that was already there.
            press(card);
            compare(asked(card)[0], "add");
            answer(card, {ok: true, value: {added: true, undo: {group: "기본", ids: ["keyboard-us", "mozc"]}, status: ready()}});
            compare(title.text, "한글 입력을 추가했어요");
            verify(!note.visible, "the news of the start is over");
        }

        function test_a_start_that_fails_or_cannot_be_confirmed_leaves_the_card_true() {
            const card = shownCard(stopped());
            const title = part(card, "hangulInputTitle");
            const note = part(card, "hangulInputNote");
            const button = part(card, "hangulInputAction");
            press(card);
            compare(asked(card), ["start"]);
            // fcitx5 did not come up: the refusal carries what is true, and the same tap stays.
            answer(card, {ok: false, error: "hangul-start", message: "보이지 않는 문장", value: {status: stopped()}});
            verify(!part(card, "bridgeWorker").running);
            compare(title.text, "입력기가 실행되고 있지 않아요");
            compare(note.text, "Fcitx5를 켜지 못했어요. 로그아웃했다가 다시 로그인해 보세요.");
            compare(note.Accessible.role, Accessible.AlertMessage);
            compare(button.text, "Fcitx5 켜기");
            press(card);
            compare(asked(card), ["start"]);
            // No answer in time: nothing is claimed, and the card looks by itself.
            answer(card, {ok: false, error: "hangul-unconfirmed", message: "보이지 않는 문장"});
            compare(asked(card), ["status"]);
            answer(card, {ok: true, value: ready()});
            compare(title.text, "한글 입력이 준비되어 있어요");
            verify(!note.visible && !button.visible);
        }

        function test_a_start_whose_list_is_not_readable_yet_is_looked_at_once_more() {
            const card = shownCard(stopped());
            const note = part(card, "hangulInputNote");
            press(card);
            answer(card, {ok: true, value: {started: true, status: report("unknown")}});
            compare(asked(card), ["status"], "one more look, by itself");
            answer(card, {ok: true, value: ready({toggleKeys: ["Hangul"]})});
            compare(part(card, "hangulInputTitle").text, "한글 입력이 준비되어 있어요");
            verify(note.visible && note.text.startsWith("Fcitx5를 켰어요."), note.text);
            verify(!part(card, "bridgeWorker").running);
        }

        function test_a_start_is_only_asked_for_what_the_card_offers() {
            // Not installed, another input method, or already running: there is nothing to switch on.
            for (const value of [absent(), report("other-framework", {framework: "not-running"}), missing(), ready()]) {
                const card = shownCard(value);
                verify(!card.ask("start"), value.state);
                verify(!part(card, "bridgeWorker").running, value.state);
            }
        }

        function test_each_showing_looks_again_and_keeps_what_it_knew_meanwhile() {
            const card = shownCard(ready({toggleKeys: ["Hangul"]}));
            compare(part(card, "hangulInputBody").text, "한글을 입력할 수 있어요. 한영 전환은 한/영 키예요. " + "한/영 키를 눌러도 바뀌지 않으면 설정의 키보드 접근성에서 ‘오른쪽 Alt를 한/영 키로 쓰기’를 켜 보세요.");
            verify(!part(card, "hangulInputAction").visible);
            card.wanted = false;
            verify(!part(card, "bridgeWorker").running);
            verify(card.visible, "the card is not forgotten while the guide is away");
            card.wanted = true;
            compare(asked(card), ["status"]);
            compare(part(card, "hangulInputTitle").text, "한글 입력이 준비되어 있어요", "shown while it looks");
            // The engine was removed in fcitx5's own settings meanwhile.
            answer(card, {ok: true, value: missing()});
            compare(part(card, "hangulInputTitle").text, "한글 입력이 아직 없어요");
            card.wanted = false;
            card.wanted = true;
            answer(card, {ok: false, error: "hangul-unread", message: "보이지 않는 문장"});
            compare(part(card, "hangulInputTitle").text, "한글 입력이 아직 없어요", "a look nobody asked for fails quietly");
            verify(!part(card, "hangulInputNote").visible);
        }

        function test_large_text_wraps_inside_a_narrow_card() {
            palette.typeScale = ({caption: 20, control: 24, body: 26});
            const card = createTemporaryObject(noticeComponent, root, {width: 280, wanted: true});
            answer(card, {ok: true, value: report("framework-missing", {framework: "not-running", installed: false})});
            const title = part(card, "hangulInputTitle");
            const body = part(card, "hangulInputBody");
            const button = part(card, "hangulInputAction");
            tryVerify(() => body.width > 0 && body.lineCount > 1, 1000, "a long sentence wraps");
            for (const item of [title, body, button]) {
                const left = item.mapToItem(card, 0, 0).x;
                const right = item.mapToItem(card, item.width, 0).x;
                verify(left >= 16 - 0.5 && right <= card.width - 16 + 0.5, "inside the card's margins");
            }
            verify(title.contentWidth <= title.width + 0.5 && body.contentWidth <= body.width + 0.5);
            tryVerify(() => button.mapToItem(card, 0, button.height).y <= card.height - 16 + 0.5, 1000,
                      "the action is inside the card");
            verify(button.height >= 48);
        }

        function test_the_guide_shows_the_card_under_the_first_steps_only_when_there_is_something_to_say() {
            const guide = createTemporaryObject(guideComponent, root, {});
            verify(guide);
            const card = part(guide, "hangulInputNotice");
            const actions = part(guide, "beginnerGuideActions");
            const search = part(guide, "guideTipSearch");
            const scroll = part(guide, "beginnerGuideScroll");
            wait(30);
            verify(!card.visible, "no daemon in this session: the guide is as it was");
            verify(!part(card, "bridgeWorker").running);
            const without = search.mapToItem(scroll.contentItem, 0, 0).y;
            // The standalone session names its daemon.
            card.daemon = "/fixture/marshmallow-daemon";
            compare(asked(card), ["status"]);
            answer(card, {ok: true, value: missing()});
            tryVerify(() => card.visible && card.height > 0);
            wait(30);
            const top = card.mapToItem(scroll.contentItem, 0, 0).y;
            const stepsBottom = actions.mapToItem(scroll.contentItem, 0, actions.height).y;
            verify(top >= stepsBottom, "under the four first steps");
            const pushed = search.mapToItem(scroll.contentItem, 0, 0).y;
            verify(pushed >= top + card.height, "above the tips");
            verify(pushed > without, "the tips make room for it");
            compare(card.width, actions.width, "as wide as the guide's other cards");
            // Only the standalone session is asked about: leaving it asks nothing, coming back looks again.
            model.standaloneMode = false;
            wait(0);
            verify(!part(card, "bridgeWorker").running);
            model.standaloneMode = true;
            compare(asked(card), ["status"]);
            answer(card, {ok: true, value: ready()});
            compare(part(card, "hangulInputTitle").text, "한글 입력이 준비되어 있어요");
        }
    }
}
