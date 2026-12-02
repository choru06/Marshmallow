// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

Item {
    id: root
    width: 820
    height: 900
    Shell.Config { id: config }
    QtObject {
        id: helper
        property int token: -1
        property var request: null
        property var requests: []
        property bool accept: true
        signal completed(int token, var result)
        function run(value, payload) {
            if (!accept) return false;
            token = value;
            request = payload;
            requests = requests.concat([payload]);
            return true;
        }
        function reply(result) { completed(token, result); }
    }
    Shell.AppLabState { id: lab; theme: config; nativeEnabled: false; transport: helper }
    Shell.FocusScrollView {
        id: scroll
        width: 780
        height: 860
        Shell.AppLab { id: page; width: scroll.availableWidth; theme: config; lab: lab }
    }
    SignalSpy { id: changed; target: lab; signalName: "configurationChanged" }
    TestCase {
        name: "ApplicationLab"
        when: windowShown
        function app(id) {
            return {id: id || "example.paint", name: id === "example.files" ? "파일 관리" : "드로잉 앱",
                genericName: "한글 앱", icon: Qt.resolvedUrl("../../companion-shell/icons/apps.svg").toString(),
                allowedEngines: ["original", "qt", "gtk3"], recommendedEngine: "qt", reason: "새 실행에 테마를 사용합니다.",
                profile: null, iconOverride: false};
        }
        function profile() { return {engine: "qt", flavour: "Strawberry", appearance: "follow", accent: "", radius: 16}; }
        function detail(saved, icon) {
            const item = app(lab.selectedId);
            item.profile = saved || null;
            item.iconOverride = !!icon;
            return {ok: true, app: item, profile: saved || null, iconOverride: !!icon};
        }
        function previews(unavailable) {
            const icon = Qt.resolvedUrl("../../companion-shell/icons/apps.svg").toString();
            return [
                {style: "badge", label: "배지", url: icon, token: "test-badge", available: true, reason: ""},
                {style: "engraved", label: "각인", url: unavailable ? "" : icon, token: unavailable ? "" : "test-engraved", available: !unavailable, reason: unavailable ? "원본을 변환할 수 없습니다." : ""},
                {style: "monogram", label: "이니셜", url: icon, token: "test-monogram", available: true, reason: ""}
            ];
        }
        function init() {
            config.applyOptions(config.normalized({animationsEnabled: false}));
            lab.inFlight = null;
            lab.apps = [];
            lab.selectedId = "";
            lab.detail = null;
            lab.previews = [];
            lab.iconStyle = "";
            lab.savedProfile = null;
            lab.iconOverride = false;
            lab.profileDraft = profile();
            lab.drafts = {};
            lab.message = "";
            lab.isError = false;
            helper.accept = true;
            helper.requests = [];
            changed.clear();
            scroll.width = 780;
            scroll.height = 860;
            findChild(page, "appLabSearch").text = "";
            lab.refresh();
            helper.reply({ok: true, apps: [app("example.paint"), app("example.files")]});
            wait(30);
        }
        function choose() {
            verify(lab.selectApp("example.paint"));
            compare(helper.request.op, "detail");
            helper.reply(detail());
            wait(30);
        }
        function test_app_ids_do_not_inherit_unrelated_drafts() {
            lab.apps = [app("constructor")];
            verify(lab.selectApp("constructor"));
            const saved = {engine: "gtk3", flavour: "Mint", appearance: "dark", accent: "#123456", radius: 20};
            helper.reply(detail(saved, false));
            compare(lab.profileDraft.flavour, "Mint");
            compare(lab.profileDraft.engine, "gtk3");
            compare(lab.profileDirty, false);
        }
        function activate(name) {
            const button = findChild(page, name);
            verify(button !== null && button.enabled, name + " available");
            button.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            keyClick(Qt.Key_Space);
            return button;
        }
        function test_search_enter_selects_an_app_without_launching() {
            const search = findChild(page, "appLabSearch");
            search.text = "드로잉";
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(helper.request.op, "detail");
            compare(helper.request.appId, "example.paint");
            helper.reply(detail());
            verify(lab.profileSupported);
            compare(lab.profileDraft.engine, "qt");
            verify(!helper.requests.some(request => request.op === "launch"));
        }
        function test_preview_selection_uses_the_opaque_token_and_can_restore() {
            choose();
            activate("appLabPreview");
            compare(helper.request.op, "preview-icons");
            compare(helper.request.profile.radius, 16);
            compare(helper.request.dark, false);
            helper.reply({ok: true, app: app(), previews: previews(false)});
            activate("appLabIcon_monogram");
            activate("appLabApplyIcon");
            compare(helper.request.op, "apply-icon");
            compare(helper.request.token, "test-monogram");
            verify(!Object.prototype.hasOwnProperty.call(helper.request, "url"));
            helper.reply({ok: false, message: "아이콘을 저장하지 못했습니다."});
            compare(lab.hasIconOverride, false);
            compare(lab.previews.length, 3);
            compare(changed.count, 0);
            activate("appLabApplyIcon");
            helper.reply(detail(null, true));
            compare(lab.hasIconOverride, true);
            compare(changed.count, 1);
            activate("appLabResetIcon");
            helper.reply({ok: false, message: "원복하지 못했습니다."});
            compare(lab.hasIconOverride, true);
            activate("appLabResetIcon");
            helper.reply(detail(null, false));
            compare(lab.hasIconOverride, false);
            compare(changed.count, 2);
        }
        function test_failed_profile_save_retains_the_draft_and_launch_is_explicit() {
            choose();
            lab.changeProfile("flavour", "Mint");
            lab.changeProfile("appearance", "dark");
            activate("appLabSaveProfile");
            compare(helper.request.op, "save-profile");
            compare(helper.request.profile.flavour, "Mint");
            helper.reply({ok: false, message: "설정을 저장하지 못했습니다."});
            compare(lab.profileDraft.flavour, "Mint");
            compare(lab.hasProfile, false);
            verify(lab.profileDirty);
            compare(changed.count, 0);
            activate("appLabLaunchProfile");
            compare(helper.request.op, "launch");
            compare(helper.request.profile.appearance, "dark");
            helper.reply(detail());
            compare(lab.hasProfile, false, "one explicit launch does not save");
            compare(lab.profileDraft.flavour, "Mint");
            activate("appLabSaveProfile");
            const submitted = helper.request.profile;
            helper.reply(detail(submitted));
            compare(lab.hasProfile, true);
            compare(lab.profileDirty, false);
            compare(changed.count, 1);
            activate("appLabResetProfile");
            helper.reply(detail());
            compare(lab.hasProfile, false);
            compare(changed.count, 2);
        }
        function test_bad_accent_and_unsupported_preview_cannot_be_applied() {
            choose();
            const input = findChild(page, "appLabAccent");
            input.forceActiveFocus(Qt.TabFocusReason);
            input.text = "#12345678";
            input.textEdited();
            verify(!lab.profileColorsValid);
            verify(!findChild(page, "appLabSaveProfile").enabled);
            verify(!findChild(page, "appLabPreview").enabled);
            input.text = " #AABBCC ";
            input.textEdited();
            verify(lab.profileValid);
            activate("appLabPreview");
            compare(helper.request.profile.accent, "#aabbcc");
            helper.reply({ok: true, app: app(), previews: previews(true)});
            const blocked = findChild(page, "appLabIcon_engraved");
            verify(!blocked.enabled);
            verify(!lab.applyIcon("engraved"));
        }
        function test_switching_apps_preserves_drafts_but_clears_old_previews() {
            choose();
            lab.changeProfile("radius", 24);
            lab.previewIcons();
            helper.reply({ok: true, app: app(), previews: previews(false)});
            verify(lab.selectApp("example.files"));
            compare(lab.previews.length, 0);
            helper.reply(detail());
            compare(lab.profileDraft.radius, 16);
            verify(lab.selectApp("example.paint"));
            helper.reply(detail());
            compare(lab.profileDraft.radius, 24);
        }
        function test_requests_are_serialized_and_stale_results_are_ignored() {
            choose();
            lab.previewIcons();
            const token = helper.token;
            verify(!lab.selectApp("example.files"));
            verify(!lab.saveProfile());
            helper.completed(token - 1, {ok: true, previews: previews(false)});
            verify(lab.busy);
            compare(lab.previews.length, 0);
            helper.completed(token, {ok: false, message: "생성하지 못했습니다."});
            verify(!lab.busy);
            compare(lab.selectedId, "example.paint");
            helper.accept = false;
            verify(!lab.previewIcons());
            verify(!lab.busy);
            verify(lab.isError);
        }
        function test_backend_uppercase_accent_is_the_same_saved_profile() {
            choose();
            lab.changeProfile("accent", " #ABCDEF ");
            verify(lab.saveProfile());
            compare(helper.request.profile.accent, "#abcdef");
            const saved = Object.assign({}, helper.request.profile, {accent: "#ABCDEF"});
            helper.reply(detail(saved));
            compare(lab.savedProfile.accent, "#abcdef");
            compare(lab.profileDraft.accent, "#abcdef");
            compare(lab.profileDirty, false);
            verify(!findChild(page, "appLabSaveProfile").enabled);
        }
        function test_narrow_controls_and_keyboard_reach_the_last_action() {
            choose();
            scroll.width = 300;
            scroll.height = 320;
            lab.previewIcons();
            helper.reply({ok: true, app: app(), previews: previews(false)});
            wait(50);
            for (const name of ["appLabSearch", "appLabRefresh", "appLabPreview", "appLabIcon_badge", "appLabIcon_monogram", "appLabAccent", "appLabSaveProfile", "appLabLaunchProfile"]) {
                const item = findChild(page, name);
                const point = item.mapToItem(page, 0, 0);
                verify(item.width >= 48 && item.height >= 48, name + " is a touch target");
                verify(point.x >= 0 && point.x + item.width <= page.width + 1, name + " fits in 300px");
            }
            const launch = findChild(page, "appLabLaunchProfile");
            launch.forceActiveFocus(Qt.TabFocusReason);
            wait(30);
            const point = launch.mapToItem(scroll, 0, 0);
            verify(point.y >= 0 && point.y + launch.height <= scroll.height, "last action is fully visible");
        }
    }
}
