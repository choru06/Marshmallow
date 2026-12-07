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
    Component {
        id: deferredLab
        Shell.AppLabState { theme: config; nativeEnabled: false; preloadApps: false; transport: helper }
    }
    Component {
        id: nativeDeferredLab
        Shell.AppLabState { theme: config; preloadApps: false }
    }
    Component {
        id: labPage
        Shell.AppLab { theme: config; width: 780 }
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
            failOnWarning(/.*/);
            config.applyOptions(config.normalized({animationsEnabled: false}));
            lab.inFlight = null;
            lab.apps = [];
            lab.selectedId = "";
            lab.detail = null;
            lab.previews = [];
            lab.previewSignature = "";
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
            page.customizedOnly = false;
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
        function test_native_worker_created_only_on_first_request() {
            const state = createTemporaryObject(nativeDeferredLab, root);
            verify(state !== null);
            wait(0);
            compare(state.transport, null);
            verify(!state.transportRequested);
            verify(state.ensureInitialList());
            verify(state.transport !== null);
            const helper = state.transport.process;
            verify(helper !== null);
            compare(JSON.parse(helper.command[3]).op, "list");
            helper.stdout.text = '{"ok":true,"apps":[]}';
            helper.stdout.streamFinished();
            helper.running = false;
            helper.exited(0, 0);
            verify(!state.busy);
            verify(!state.ensureInitialList());
            verify(state.refresh());
            compare(state.transport.process, helper);
            helper.stdout.text = '{"ok":true,"apps":[]}';
            helper.stdout.streamFinished();
            helper.running = false;
            helper.exited(0, 0);
            verify(!state.busy);
        }
        function test_first_page_requests_deferred_catalog() {
            const state = createTemporaryObject(deferredLab, root);
            verify(state !== null);
            helper.requests = [];
            verify(!state.listRequested);
            const first = createTemporaryObject(labPage, root, {lab: state});
            verify(first !== null);
            compare(helper.requests.length, 1);
            compare(helper.request.op, "list");
            const second = createTemporaryObject(labPage, root, {lab: state});
            verify(second !== null);
            compare(helper.requests.length, 1);
            helper.reply({ok: true, apps: []});
            verify(!state.busy);
            const reopened = createTemporaryObject(labPage, root, {lab: state});
            verify(reopened !== null);
            compare(helper.requests.length, 1);
        }

        function test_details_and_editor_use_shared_motion_without_changing_selection() {
            config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: false,
                motionDistance: 12, motionStrength: 1, fades: true}));
            const toggle = findChild(page, "appLabIntroDetailsToggle");
            const slot = findChild(page, "appLabIntroDetailsReveal");
            toggle.click();
            tryVerify(() => slot.visible && slot.progress > 0);
            toggle.click();
            verify(!slot.enabled);
            toggle.click();
            tryCompare(slot, "progress", 1, 3000);
            verify(lab.selectedId === "");
            const pose = findChild(page, "appLabEditorTransition");
            verify(lab.selectApp("example.paint"));
            helper.reply(detail());
            tryVerify(() => pose.running);
            verify(findChild(page, "appLabEditor").visible);
            config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: true}));
            tryCompare(pose, "running", false);
            compare(pose.poseY, 0);
            compare(pose.poseScale, 1);
            compare(lab.selectedId, "example.paint");
        }
        function test_list_gets_room_until_an_app_is_chosen_and_shows_kinds_not_ids() {
            const entries = [];
            for (let index = 0; index < 10; index++) entries.push(app("example.paint" + (index || "")));
            lab.apps = entries;
            wait(20);
            const frame = findChild(page, "appLabListFrame");
            compare(frame.implicitHeight, 8 * 64 + 8, "eight apps are visible before choosing");
            const row = findChild(page, "appLabApp_example.paint1");
            const texts = [];
            (function collect(item) {
                if (typeof item.text === "string" && item.visible) texts.push(item.text);
                for (const child of item.children) collect(child);
            })(row.contentItem);
            verify(texts.indexOf("한글 앱") >= 0, "the kind of app is shown");
            verify(texts.indexOf("example.paint1") < 0, "the desktop id is not shown");
            choose();
            compare(frame.implicitHeight, 4 * 64 + 8, "the list makes room for the editor once an app is chosen");
        }
        function test_apps_without_an_original_icon_keep_the_row_aligned() {
            const plain = app("example.paint");
            const bare = app("example.files");
            bare.icon = "";
            bare.iconName = "";
            lab.apps = [plain, bare];
            wait(20);
            const withIcon = findChild(findChild(page, "appLabApp_example.paint"), "appLabAppIcon");
            const without = findChild(findChild(page, "appLabApp_example.files"), "appLabAppIcon");
            verify(withIcon.visible && without.visible, "every row keeps its icon slot");
            compare(without.x, withIcon.x);
            compare(without.width, withIcon.width);
            verify(findChild(without, "appLabAppIconFallback").visible, "a generic icon stands in");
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
        function test_customized_filter_search_and_saved_status() {
            const icon = app("example.paint");
            icon.iconOverride = true;
            const styled = app("example.files");
            styled.profile = profile();
            const plain = app("example.plain");
            plain.name = "기본 앱";
            lab.apps = [icon, styled, plain];
            compare(page.customizedCount, 2);
            const filter = activate("appLabCustomizedOnly");
            verify(filter.Accessible.checked);
            compare(page.matches.map(item => item.id), ["example.paint", "example.files"]);
            const search = findChild(page, "appLabSearch");
            search.text = "ＥＸＡＭＰＬＥ 한글";
            compare(page.matches.length, 2);
            search.text = "files 한글";
            compare(page.matches.map(item => item.id), ["example.files"]);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(helper.request.appId, "example.files");
            helper.reply(detail(profile(), false));
            wait(20);
            verify(lab.hasProfile);
            lab.changeProfile("radius", 24);
            compare(page.customizedCount, 2, "an unsaved draft does not change the applied count");
            verify(lab.resetProfile());
            helper.reply({ok: false, message: "원복 실패"});
            compare(page.customizedCount, 2);
            verify(lab.resetProfile());
            helper.reply(detail(null, false));
            compare(page.customizedCount, 1);
            compare(page.matches.length, 0);
            verify(findChild(page, "appLabSelectedOutsideFilter").visible);
            compare(lab.selectedId, "example.files");
            verify(!lab.hasProfile);
            activate("appLabCustomizedOnly");
            compare(page.matches.map(item => item.id), ["example.files"]);
            verify(!findChild(page, "appLabSelectedOutsideFilter").visible);
        }
        function test_customized_filter_empty_and_icon_only_reset() {
            const filter = activate("appLabCustomizedOnly");
            compare(page.matches.length, 0);
            verify(findChild(page, "appLabEmpty").text.includes("아직 꾸민 앱이 없습니다"));
            activate("appLabCustomizedOnly");
            choose();
            lab.changeProfile("radius", 24);
            compare(page.customizedCount, 0, "draft is not a committed override");
            lab.previewIcons();
            helper.reply({ok: true, app: app(), previews: previews(false)});
            verify(lab.applyIcon("badge"));
            helper.reply(detail(null, true));
            compare(page.customizedCount, 1);
            activate("appLabCustomizedOnly");
            compare(page.matches.map(item => item.id), ["example.paint"]);
            verify(lab.resetIcon());
            helper.reply(detail(null, false));
            compare(page.customizedCount, 0);
            compare(page.matches.length, 0);
            compare(lab.selectedId, "example.paint");
            verify(lab.profileDirty, "the icon reset did not discard the unsaved profile");
            activate("appLabCustomizedOnly");
            verify(!filter.Accessible.checked);
            compare(page.matches.length, 2);
        }
        function test_preview_selection_uses_the_opaque_token_and_can_restore() {
            choose();
            activate("appLabPreview");
            compare(helper.request.op, "preview-icons");
            compare(helper.request.profile.radius, config.radius);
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
            compare(lab.profileDraft.radius, config.radius);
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
        function test_roundest_shell_theme_still_allows_icon_generation() {
            config.applyOptions(config.normalized({animationsEnabled: false, surfaceRoundness: 40}));
            choose();
            compare(lab.profileDraft.radius, 40);
            verify(lab.profileColorsValid, "all supported shell radii remain valid in the app lab");
            verify(lab.previewIcons());
            compare(helper.request.profile.radius, 40);
        }
        function test_full_custom_theme_seeds_the_active_accent_for_a_new_app() {
            config.applyOptions(config.normalized({animationsEnabled: false, accentMode: "palette",
                customColorsEnabled: true, customAccent: "#6A459A", customTint: "#DECBEA"}));
            choose();
            compare(lab.profileDraft.accent, "#6a459a", "the full-theme accent is also a custom accent");
            verify(lab.previewIcons());
            compare(helper.request.profile.accent, "#6a459a");
        }
        function test_changed_color_cannot_apply_an_old_preview_token() {
            choose();
            verify(lab.previewIcons());
            helper.reply({ok: true, app: app(), previews: previews(false)});
            lab.changeProfile("accent", "#1188AA");
            const count = helper.requests.length;
            verify(!lab.applyIcon("badge"), "the old picture must not be applied as the new colour");
            compare(helper.requests.length, count);
            verify(!findChild(page, "appLabApplyIcon").enabled);
            verify(findChild(page, "appLabStalePreview").visible);
            verify(lab.previewIcons());
            helper.reply({ok: false, message: "미리보기를 만들지 못했습니다."});
            compare(lab.previews.length, 3, "failed regeneration preserves the old pictures");
            verify(lab.previewsStale);
            verify(!lab.canApplyIcon);
            verify(lab.previewIcons());
            helper.reply({ok: true, app: app(), previews: previews(false)});
            verify(!lab.previewsStale);
            verify(lab.canApplyIcon);
        }
        function test_foreign_app_response_does_not_replace_committed_state() {
            choose();
            lab.changeProfile("flavour", "Mint");
            verify(lab.saveProfile());
            helper.reply({ok: true, app: app("example.files"), profile: profile(), iconOverride: true});
            verify(lab.isError);
            compare(lab.hasProfile, false);
            compare(lab.hasIconOverride, false);
            compare(lab.profileDraft.flavour, "Mint");
            compare(changed.count, 0);
        }
        function test_preview_signature_uses_rendered_colors_not_engine_or_hex_casing() {
            choose();
            lab.changeProfile("accent", " #AABBCC ");
            lab.changeProfile("appearance", "light");
            verify(lab.previewIcons());
            helper.reply({ok: true, app: app(), previews: previews(false)});
            lab.changeProfile("engine", "gtk3");
            lab.changeProfile("accent", "#aabbcc");
            // A current (schema 5) snapshot: unversioned data with appearanceMode is
            // migrated as a pre-material profile and would also change the radius.
            config.applyOptions(config.normalized({schemaVersion: 5, appearanceMode: "dark", animationsEnabled: false}));
            verify(config.isDark);
            verify(!lab.previewsStale, "fixed light appearance does not depend on the shell brightness");
            verify(lab.canApplyIcon);
            lab.changeProfile("radius", 40);
            verify(lab.previewsStale);
            lab.changeProfile("radius", config.radius);
            verify(!lab.previewsStale, "returning to the exact preview inputs restores its applicability");
        }
        function test_shell_brightness_change_during_generation_keeps_the_captured_signature() {
            choose();
            verify(lab.previewIcons());
            compare(helper.request.dark, false);
            config.applyOptions(config.normalized({appearanceMode: "dark", animationsEnabled: false}));
            helper.reply({ok: true, app: app(), previews: previews(false)});
            verify(lab.previewsStale, "the completed picture used the old follow-mode brightness");
            verify(!lab.canApplyIcon);
            verify(lab.previewIcons());
            compare(helper.request.dark, true);
            helper.reply({ok: true, app: app(), previews: previews(false)});
            verify(lab.canApplyIcon);
        }
        function test_malformed_saved_profile_does_not_replace_a_known_good_commit() {
            choose();
            lab.changeProfile("flavour", "Mint");
            verify(lab.saveProfile());
            const saved = helper.request.profile;
            helper.reply(detail(saved, true));
            compare(changed.count, 1);
            lab.changeProfile("flavour", "Cream");
            verify(lab.saveProfile());
            helper.reply(detail(Object.assign({}, saved, {radius: "bad"}), false));
            verify(lab.isError);
            compare(lab.savedProfile.flavour, "Mint");
            compare(lab.hasIconOverride, true);
            compare(lab.profileDraft.flavour, "Cream");
            compare(changed.count, 1);
            verify(lab.saveProfile(), "the invalid response does not leave the lab busy");
            helper.reply(detail(helper.request.profile, true));
            compare(lab.savedProfile.flavour, "Cream");
        }
        function test_malformed_preview_variants_and_remote_urls_are_rejected() {
            choose();
            verify(lab.previewIcons());
            helper.reply({ok: true, app: app(), previews: previews(false)});
            const old = lab.previews;
            const duplicate = previews(false);
            duplicate[1].style = "badge";
            const remote = previews(false);
            remote[0].url = "https://example.invalid/icon.svg";
            const emptyToken = previews(false);
            emptyToken[0].token = "";
            for (const invalid of [duplicate, remote, emptyToken]) {
                verify(lab.previewIcons());
                helper.reply({ok: true, app: app(), previews: invalid});
                verify(lab.isError);
                compare(lab.previews, old);
                verify(!lab.busy);
            }
        }
        function test_malformed_catalog_preserves_the_existing_selection() {
            choose();
            verify(lab.refresh());
            helper.reply({ok: true, apps: [app(), app()]});
            verify(lab.isError);
            compare(lab.apps.length, 2);
            compare(lab.selectedId, "example.paint");
            verify(lab.detail !== null);
        }
        function test_refresh_cannot_reschedule_a_detail_for_a_newer_selection() {
            choose();
            verify(lab.refresh());
            helper.reply({ok: true, apps: [app(), app("example.files")]});
            verify(lab.selectApp("example.files"));
            helper.reply(detail());
            const count = helper.requests.length;
            wait(0);
            compare(helper.requests.length, count, "the old refresh callback does not reload the newly selected app");
            compare(lab.selectedId, "example.files");
        }
        function test_search_arrows_reveal_and_select_a_late_app_in_a_small_viewport() {
            scroll.width = 300;
            scroll.height = 240;
            const entries = [];
            for (let index = 0; index < 10; index++) entries.push(app("example.paint" + index));
            lab.apps = entries;
            const search = findChild(page, "appLabSearch");
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            wait(20);
            for (let index = 0; index < 8; index++) { keyClick(Qt.Key_Down); wait(20); }
            const list = findChild(page, "appLabList");
            compare(list.currentIndex, 8);
            const row = findChild(page, "appLabApp_example.paint8");
            verify(row !== null && row.activeFocus);
            const position = row.mapToItem(scroll, 0, 0);
            verify(position.y >= 0 && position.y + row.height <= scroll.height + 1, "both scroll containers reveal the focused app");
            keyClick(Qt.Key_Return);
            compare(helper.request.op, "detail");
            compare(helper.request.appId, "example.paint8");
            helper.reply(detail());
            compare(lab.selectedId, "example.paint8");
            verify(!helper.requests.some(request => request.op === "launch"));
        }
        function test_narrow_controls_and_keyboard_reach_the_last_action() {
            choose();
            scroll.width = 300;
            scroll.height = 240;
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
