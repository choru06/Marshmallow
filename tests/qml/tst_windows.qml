// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell.Io
import "shell" as Shell

// The window switcher with a keyboard and a mouse: the current window is
// marked, the keyboard starts on the window to switch back to, arrows walk
// the grid, Delete / Ctrl+W and a middle click close, touch keeps its button.
Item {
    id: root
    width: 640
    height: 440
    Shell.Config { id: theme }
    QtObject {
        id: windowState
        property var theme: root.themeObject
        property var windows: []
        property string activeAppId: ""
        property string focusReturnKey: ""
        property var shortcuts: ["Overview", "Grid View", "Edit Tiles"]
        property bool standaloneMode: false
        property var standaloneWindowCapabilities: []
        property var standaloneWorkspaces: []
        property var standaloneScreens: []
        property var targetScreen: null
        property bool standaloneWindowBusy: false
        property bool workspaceUndoAvailable: false
        property string workspaceUndoLabel: ""
        property string workspaceUndoWindow: ""
        property int standaloneWindowSessionEpoch: 0
        property var standaloneWorkspacePreset: null
        property var taskMonitor: null
        property bool acceptWorkspaceMove: true
        property bool pairingVerified: false
        property bool pairingRequested: false
        property string windowMessage: ""
        property string actionMessage: ""
        property var calls: []
        function runAction(action, argument) {
            calls = calls.concat([{action: action, argument: argument}]);
            return action !== "move-workspace" || acceptWorkspaceMove;
        }
    }
    readonly property var themeObject: theme
    // Stands in for the sheet: an Esc the page leaves alone closes it.
    property int sheetCloses: 0
    Keys.onEscapePressed: sheetCloses += 1
    Component { id: spyFactory; SignalSpy {} }
    Component { id: windowsComponent; Shell.Windows { anchors.fill: parent; stateModel: windowState } }

    TestCase {
        name: "WindowSwitcher"
        when: windowShown
        property var page: null
        function windowRow(id, appId) { return {id: id, title: "열린 창 " + id, icon: "", appId: appId || "app." + id}; }
        function open(rows, activeAppId) {
            windowState.windows = rows;
            windowState.activeAppId = activeAppId || "";
            page = createTemporaryObject(windowsComponent, root);
            verify(page !== null);
            waitForRendering(page);
            wait(0);
        }
        function init() {
            failOnWarning(/.?/);
            TestFileStore.reset();
            root.width = 640;
            root.height = 440;
            theme.applyOptions(theme.normalized({animationsEnabled: false}));
            windowState.calls = [];
            windowState.focusReturnKey = "";
            windowState.shortcuts=["Overview","Grid View","Edit Tiles"];
            windowState.standaloneMode = false;
            windowState.standaloneWindowCapabilities = [];
            windowState.standaloneWorkspaces = [];
            windowState.standaloneScreens = [];
            windowState.standaloneWindowSessionEpoch = 0;
            windowState.targetScreen = null;
            windowState.standaloneWindowBusy = false;
            windowState.workspaceUndoAvailable = false;
            windowState.workspaceUndoLabel = "";
            windowState.workspaceUndoWindow = "";
            windowState.standaloneWorkspacePreset = null;
            windowState.taskMonitor = null;
            windowState.acceptWorkspaceMove = true;
            root.sheetCloses = 0;
        }
        function cleanup() {
            if (page) page.destroy();
            page = null;
            wait(0);
        }
        function part(name) {
            const found = findChild(page, name);
            verify(found !== null, name);
            return found;
        }
        function focused(name) {
            const found = findChild(page, name);
            return found !== null && found.activeFocus;
        }
        function lastCall() { return windowState.calls[windowState.calls.length - 1]; }

        function test_current_window_is_marked_and_focus_starts_on_the_next_one() {
            open([windowRow("a", "org.mozilla.firefox"), windowRow("b", "kate"), windowRow("c", "dolphin")], "org.mozilla.firefox");
            compare(part("windowCard-a").current, true, "the desktop id matches the window's short app id");
            compare(part("windowCurrent-a").visible, true);
            compare(part("windowCurrent-a").text, "현재 창");
            compare(part("windowCurrent-a").color, theme.secondary, "a quiet label, not an accent");
            compare(part("windowCard-b").current, false);
            compare(part("windowCurrent-b").visible, false);
            tryVerify(() => part("windowActivate-b").activeFocus, 1000, "Enter switches back, like Alt+Tab");
            keyClick(Qt.Key_Return);
            compare(lastCall().action, "activate");
            compare(lastCall().argument, "b");
        }
        function test_same_app_windows_have_one_current_card_and_switch_to_sibling() {
            windowState.standaloneMode = true;
            windowState.standaloneWindowCapabilities = ["window-list", "window-focus"];
            const a = windowRow("a", "firefox");
            const b = windowRow("b", "firefox");
            a.active = true;
            b.active = false;
            b.minimized = true;
            open([a, b], "firefox");
            compare(part("windowCard-a").current, true);
            compare(part("windowCard-b").current, false);
            compare(part("windowStatus-b").text, "최소화됨");
            verify(part("windowStatus-b").visible);
            verify(part("windowActivate-b").Accessible.description.includes("최소화됨"));
            tryVerify(() => focused("windowActivate-b"));
            keyClick(Qt.Key_Return);
            compare(lastCall().argument, "b");
            windowState.windows = [Object.assign({}, a, {active:false}), Object.assign({}, b, {active:true,minimized:false})];
            tryCompare(part("windowCard-b"), "current", true);
            compare(part("windowCard-a").current, false);
            compare(part("windowStatus-b").visible, false);
        }
        function test_ambiguous_plasma_app_does_not_mark_filtered_sibling_current() {
            const a = windowRow("a", "firefox");
            const b = windowRow("b", "firefox");
            a.title = "문서 첫 번째";
            b.title = "문서 두 번째";
            open([a,b], "firefox");
            compare(part("windowCard-a").current, false);
            compare(part("windowCard-b").current, false);
            page.filterText = "두 번째";
            tryCompare(part("windowGrid"), "count", 1);
            compare(part("windowCard-b").current, false);
        }
        function test_workspace_undo_remains_available_when_filtered_list_empty() {
            root.height = 700;
            windowState.standaloneMode = true;
            windowState.standaloneWindowCapabilities = ["window-list","workspace-list","window-move-workspace-ref"];
            windowState.standaloneWorkspaces = [
                {id:"niri:1",index:1,name:"원래",output:"DP-1",active:true,focused:true},
                {id:"niri:2",index:2,name:"대상",output:"DP-1",active:false,focused:false}];
            const row = windowRow("a","editor"); row.workspaceRef = "niri:2";
            open([row],"");
            page.selectWorkspaceFilter("niri:1");
            tryCompare(part("windowGrid"),"count",0);
            const undo = part("windowWorkspaceUndo");
            verify(!undo.visible);
            windowState.workspaceUndoLabel = "원래";
            windowState.workspaceUndoWindow = "편집기";
            windowState.workspaceUndoAvailable = true;
            tryCompare(undo,"visible",true);
            verify(undo.width >= 48 && undo.height >= 48);
            verify(undo.Accessible.name.includes("편집기"));
            windowState.standaloneWindowBusy = true;
            verify(!undo.enabled);
            windowState.standaloneWindowBusy = false;
            undo.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(lastCall().action,"undo-workspace-move");
            windowState.workspaceUndoAvailable = false;
            tryCompare(undo,"visible",false);
            windowState.standaloneMode = false;
            windowState.workspaceUndoAvailable = true;
            verify(!undo.visible);
        }
        function test_display_move_uses_explicit_current_destination_and_invalidates_changed_selection() {
            root.height=760;
            windowState.standaloneMode=true;
            windowState.standaloneWindowSessionEpoch=7;
            windowState.standaloneWindowCapabilities=["window-list","workspace-list","window-move-workspace-ref"];
            windowState.standaloneScreens=[{name:"DP-1"},{name:"HDMI-A-1"}];
            const spaces=[{id:"niri:1",name:"Work",index:1,active:true,focused:true,output:"DP-1"},
                {id:"niri:2",name:"Reference",index:2,active:true,focused:false,output:"HDMI-A-1"},
                {id:"niri:3",name:"Other",index:3,active:false,focused:false,output:"HDMI-A-1"}];
            windowState.standaloneWorkspaces=spaces;
            open([Object.assign(windowRow("niri:50","blender"),{workspaceRef:"niri:1",output:"DP-1"})],"");
            tryCompare(part("windowOutputMoveRow"),"visible",true);
            const combo=part("windowOutputDestination"), button=part("windowOutputMove");
            verify(combo.height>=48 && button.height>=48);
            verify(!button.enabled);
            combo.activated(0);
            tryCompare(button,"enabled",true);
            windowState.standaloneWorkspaces=spaces.map(ws=>ws.output==="HDMI-A-1"?Object.assign({},ws,{active:!ws.active}):ws);
            tryCompare(button,"enabled",false);
            compare(windowState.calls.length,0);
            combo.activated(0);
            tryCompare(button,"enabled",true);
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(lastCall().action,"move-output");
            compare(lastCall().argument.workspaceRef,"niri:3");
            compare(lastCall().argument.output,"HDMI-A-1");
            combo.activated(0);
            windowState.standaloneScreens=[{name:"DP-1"}];
            tryCompare(part("windowOutputMoveRow"),"visible",false);
            verify(!page.moveSelectedOutput());
            compare(windowState.calls.length,1);
        }
        function test_workspace_preset_is_capability_gated_and_keyboard_accessible() {
            windowState.standaloneMode=true;
            windowState.standaloneWorkspacePreset = {supported:true,canSave:true,canRestore:false,busy:false,
                selectedSlot:0,savedCount:0,summary:{saved:0,changed:0},canForget:false,
                slotChoices:[{id:0,label:"배치 1 · 비어 있음"},{id:1,label:"배치 2 · 비어 있음"},{id:2,label:"배치 3 · 비어 있음"}],
                selectSlot:index=>{windowState.runAction("preset-select",index);},
                message:"",save:()=>{windowState.runAction("preset-save","");}};
            root.height=640;
            open([windowRow("a")],"");
            const save=part("workspacePresetSave");
            verify(part("windowWorkspacePreset").visible);
            verify(save.width>=48 && save.height>=48);
            verify(!part("workspacePresetRestore").enabled);
            verify(!part("workspacePresetForget").enabled);
            const choice=part("workspacePresetChoice");
            verify(choice.visible && choice.enabled && choice.width>=48 && choice.height>=48);
            choice.activated(1);
            compare(lastCall().action,"preset-select");
            compare(lastCall().argument,1);
            save.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(lastCall().action,"preset-save");
            windowState.standaloneMode=false;
            tryCompare(part("windowWorkspacePreset"),"visible",false);
        }
        function test_workspace_preset_name_editor_commits_and_cancels() {
            windowState.standaloneMode=true;
            const checkpoint={entries:[{id:"a"}]};
            const model={supported:true,canSave:true,canRestore:true,busy:false,
                selectedSlot:0,savedCount:1,summary:{saved:1,changed:0},canForget:true,
                canRename:true,preset:checkpoint,presetName:"3D 작업",
                slotChoices:[{id:0,label:"배치 1 · 3D 작업 · 창 1개"},{id:1,label:"배치 2 · 비어 있음"},{id:2,label:"배치 3 · 비어 있음"}],
                validName:name=>name.length<=32,
                rename:(index,expected,name)=>{
                    if (index!==0 || expected!==checkpoint) return false;
                    windowState.runAction("preset-rename",name);
                    return true;
                },message:""};
            windowState.standaloneWorkspacePreset=model;
            root.height=640;
            open([windowRow("a")],"");
            const rename=part("workspacePresetRename");
            const field=part("workspacePresetName");
            verify(rename.visible && rename.enabled);
            rename.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryCompare(field,"activeFocus",true);
            compare(field.text,"3D 작업");
            field.text="개발";
            keyClick(Qt.Key_Escape);
            tryCompare(field,"visible",false);
            compare(windowState.calls.length,0);
            rename.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryCompare(field,"activeFocus",true);
            compare(field.text,"3D 작업");
            field.text="개발";
            keyClick(Qt.Key_Return);
            tryCompare(field,"visible",false);
            compare(lastCall().action,"preset-rename");
            compare(lastCall().argument,"개발");

            rename.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryCompare(field,"activeFocus",true);
            windowState.standaloneWorkspacePreset=Object.assign({},model,{selectedSlot:1,preset:{entries:[{id:"b"}]}});
            tryCompare(field,"visible",false);
            compare(windowState.calls.length,1);
        }
        function test_workspace_actions_follow_native_capabilities() {
            root.height=640;
            open([windowRow("a")],"");
            compare(part("windowWorkspaceActions").visible,false);
            windowState.shortcuts=["Overview","Switch to Next Desktop"];
            tryCompare(part("windowWorkspaceActions"),"visible",true);
            const prev=part("windowWorkspacePrevious"),next=part("windowWorkspaceNext");
            compare(prev.enabled,false);
            compare(next.enabled,true);
            verify(next.width>=48 && next.height>=48);
            next.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(lastCall().action,"shortcut");
            compare(lastCall().argument,"Switch to Next Desktop");
            windowState.shortcuts=["Switch to Previous Desktop"];
            tryCompare(prev,"enabled",true);
            compare(next.enabled,false);
            prev.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(lastCall().argument,"Switch to Previous Desktop");
        }
        function test_read_only_backend_never_dispatches_window_actions() {
            windowState.standaloneMode = true;
            windowState.standaloneWindowCapabilities = ["window-list"];
            open([windowRow("a", "browser"), windowRow("b", "editor")], "");
            verify(part("windowReadOnlyHint").visible);
            verify(!part("windowClose-a").visible);
            const first = part("windowActivate-a");
            mouseClick(first);
            first.forceActiveFocus();
            keyClick(Qt.Key_Return);
            keyClick(Qt.Key_Delete);
            mouseClick(first, first.width / 2, first.height / 2, Qt.MiddleButton);
            keyClick(Qt.Key_Right);
            tryVerify(() => part("windowActivate-b").activeFocus);
            keyClick(Qt.Key_Return);
            compare(windowState.calls.length, 0, "read-only navigation never invokes a window action");
        }
        function test_standalone_layout_selects_without_activating_and_gates_close() {
            root.height = 650;
            windowState.standaloneMode = true;
            windowState.standaloneWindowCapabilities = ["window-focus", "window-close", "window-snap-left", "window-snap-right"];
            const a = windowRow("a");
            const b = windowRow("b");
            a.closeable = false;
            b.closeable = true;
            open([a, b], "");
            tryVerify(() => focused("windowActivate-a"));
            verify(part("windowLayoutBar").visible);
            verify(!part("windowClose-a").enabled);
            verify(part("windowClose-b").enabled);
            keyClick(Qt.Key_Delete);
            compare(windowState.calls.length, 0);
            const next = part("windowLayoutNext");
            mouseClick(next, next.width / 2, next.height / 2);
            compare(windowState.calls.length, 0, "selecting a layout target does not activate it");
            compare(page.selectedWindow.id, "b");
            const left = part("windowLayout-snap-left");
            mouseClick(left, left.width / 2, left.height / 2);
            compare(lastCall().action, "snap-left");
            compare(lastCall().argument, "b");
            windowState.standaloneWindowCapabilities = ["window-focus"];
            tryCompare(part("windowLayoutBar"), "visible", false);
        }
        function test_minimize_restore_selected_window_and_reject_stale_press() {
            root.width = 320;
            root.height = 650;
            windowState.standaloneMode = true;
            windowState.standaloneWindowCapabilities = ["window-list","window-minimize"];
            const a = Object.assign(windowRow("a"), {minimized:false,minimizable:true});
            const b = Object.assign(windowRow("b"), {minimized:false,minimizable:true});
            open([a,b], "");
            tryCompare(page, "readOnlyList", false);
            verify(part("windowLayoutBar").visible);
            verify(page.focusCard(1, Qt.TabFocusReason));
            tryVerify(() => page.selectedWindow && page.selectedWindow.id === "b");
            const minimize = part("windowLayout-minimize");
            verify(minimize.width >= 48 && minimize.height >= 48);
            const stale = page.captureLayoutTarget("minimize");
            verify(stale !== null);
            verify(page.focusCard(0, Qt.TabFocusReason));
            tryVerify(() => page.selectedWindow && page.selectedWindow.id === "a");
            verify(!page.dispatchLayoutTarget(stale));
            compare(windowState.calls.length,0);
            verify(page.focusCard(1, Qt.TabFocusReason));
            tryVerify(() => page.selectedWindow && page.selectedWindow.id === "b");
            windowState.taskMonitor = ({observedEpoch:1});
            const previousEpoch = page.captureLayoutTarget("minimize");
            windowState.taskMonitor = ({observedEpoch:2});
            verify(!page.dispatchLayoutTarget(previousEpoch));
            windowState.standaloneWindowBusy = true;
            tryCompare(part("windowLayout-minimize"), "enabled", false);
            verify(!page.dispatchLayoutTarget(stale));
            windowState.standaloneWindowBusy = false;
            const button = part("windowLayout-minimize");
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(windowState.calls.length,1);
            compare(lastCall().action,"minimize");
            compare(lastCall().argument,"b");
            windowState.windows = [a,Object.assign({},b,{minimized:true})];
            tryVerify(() => findChild(page,"windowLayout-restore") !== null);
            verify(!page.dispatchLayoutTarget(page.captureLayoutTarget("minimize")));
            compare(windowState.calls.length,1);
            const restore = part("windowLayout-restore");
            mouseClick(restore);
            compare(windowState.calls.length,2);
            compare(lastCall().action,"restore");
            compare(lastCall().argument,"b");
            windowState.standaloneWindowCapabilities = ["window-list"];
            tryCompare(page,"readOnlyList",true);
            tryCompare(part("windowLayoutBar"),"visible",false);
        }
        function test_window_state_preview_waits_for_observed_flags() {
            root.width = 320;
            root.height = 650;
            windowState.standaloneMode = true;
            windowState.standaloneWindowCapabilities = ["window-list","window-minimize","window-maximize","window-fullscreen"];
            const a = Object.assign(windowRow("a"), {minimized:false,maximized:false,fullscreen:false});
            const b = windowRow("b");
            open([a,b], "");
            verify(page.focusCard(0, Qt.TabFocusReason));
            tryVerify(() => page.selectedWindow && page.selectedWindow.id === "a");
            const preview = part("windowStatePreview");
            const label = part("windowStatePreviewLabel");
            const shape = part("windowStatePreviewShape");
            compare(preview.kind, "visible");
            compare(label.text, "창이 열려 있습니다");
            verify(preview.visible);
            mouseClick(part("windowLayout-minimize"));
            compare(lastCall().action, "minimize");
            compare(preview.kind, "visible", "request alone cannot change the preview");
            windowState.windows = [Object.assign({}, a, {minimized:true}),b];
            tryCompare(preview, "kind", "minimized");
            compare(label.text, "최소화됨");
            fuzzyCompare(shape.height, shape.parent.height * 0.16, 0.01);
            windowState.windows = [Object.assign({}, a, {maximized:true}),b];
            tryCompare(preview, "kind", "maximized");
            compare(label.text, "최대화됨");
            windowState.windows = [Object.assign({}, a, {maximized:true,fullscreen:true}),b];
            tryCompare(preview, "kind", "fullscreen");
            compare(label.text, "전체화면");
            compare(shape.width, shape.parent.width);
            verify(page.focusCard(1, Qt.TabFocusReason));
            tryVerify(() => page.selectedWindow && page.selectedWindow.id === "b");
            compare(preview.kind, "");
            compare(preview.visible, false);
            compare(label.visible, false);
        }
        function test_window_state_preview_interruptions_keep_shape_contained() {
            root.height = 650;
            windowState.standaloneMode = true;
            windowState.standaloneWindowCapabilities = ["window-list","window-minimize","window-maximize"];
            const a = Object.assign(windowRow("a"), {minimized:false,maximized:false});
            open([a], "");
            verify(page.focusCard(0, Qt.TabFocusReason));
            theme.applyOptions(theme.normalized({animationsEnabled:true, speed:0.5,
                motionOverrides:{sheetFactor:2}}));
            const preview = part("windowStatePreview");
            const anim = part("windowStatePreviewMotion");
            const shape = part("windowStatePreviewShape");
            windowState.windows = [Object.assign({},a,{maximized:true})];
            tryCompare(anim, "running", true);
            wait(30);
            windowState.windows = [Object.assign({},a,{minimized:true})];
            for (let i = 0; i < 8; ++i) {
                verify(shape.x >= 0 && shape.y >= 0);
                verify(shape.x + shape.width <= shape.parent.width + 0.01);
                verify(shape.y + shape.height <= shape.parent.height + 0.01);
                wait(16);
            }
            theme.applyOptions(theme.normalized({animationsEnabled:true,reducedMotion:true}));
            tryCompare(anim, "running", false);
            fuzzyCompare(preview.paintHeight, 0.16, 0.001);
            windowState.windows = [a];
            tryCompare(preview, "kind", "visible");
            compare(anim.running, false);
            fuzzyCompare(preview.paintHeight, 0.66, 0.001);
        }
        function test_monitor_filter_keeps_unknown_windows_in_all_and_resets_on_disconnect() {
            root.width = 320;
            root.height = 650;
            windowState.standaloneMode = true;
            windowState.standaloneWindowCapabilities = ["window-list","window-focus"];
            const left = {name:"DP-1",x:0,y:0,width:1920,height:1080};
            const right = {name:"HDMI-A-1",x:1920,y:0,width:1920,height:1080};
            windowState.targetScreen = left;
            windowState.standaloneScreens = [left,right];
            const a=windowRow("a","browser"); a.output=left.name; a.active=true;
            const b=windowRow("b","editor"); b.output=right.name;
            const c=windowRow("c","browser"); c.output=null;
            open([a,b,c],"browser");
            verify(part("windowOutputStrip").visible);
            verify(part("windowOutputFilter").height>=48);
            compare(part("windowCurrent-a").text,"현재 창 · DP-1");
            compare(part("windowStatus-b").text,"HDMI-A-1");
            verify(part("windowActivate-b").Accessible.description.includes("HDMI-A-1"));
            page.selectOutputFilter(right.name);
            tryCompare(part("windowGrid"),"count",1);
            compare(part("windowCard-b").current,false);
            compare(windowState.calls.length,0);
            page.filterText="browser";
            tryCompare(part("windowGrid"),"count",0);
            page.filterText="";
            tryCompare(part("windowGrid"),"count",1);
            windowState.windows=[a,c];
            tryCompare(part("windowGrid"),"count",0);
            compare(part("windowEmptyMessage").text,"이 화면에 열린 창이 없습니다.");
            windowState.standaloneScreens=[left];
            tryCompare(page,"outputFilter","");
            tryCompare(part("windowGrid"),"count",2);
            verify(!part("windowOutputStrip").visible);
            compare(windowState.calls.length,0);
        }
        function test_workspace_filter_is_independent_of_switching_and_search() {
            windowState.standaloneMode=true;
            windowState.standaloneWindowCapabilities=["window-list","workspace-list","workspace-focus"];
            const rows=[{id:"hyprland:1",index:1,name:"one",output:"DP-1",active:true,focused:true},
                {id:"hyprland:2",index:2,name:"two",output:"DP-1",active:false,focused:false}];
            windowState.standaloneWorkspaces=rows;
            const a=windowRow("a","browser"); a.workspaceRef=rows[0].id;
            const b=windowRow("b","editor"); b.workspaceRef=rows[1].id;
            const c=windowRow("c","browser");
            open([a,b,c],"");
            compare(part("windowGrid").count,3);
            page.selectWorkspaceFilter(rows[1].id);
            tryCompare(part("windowGrid"),"count",1);
            compare(windowState.calls.length,0);
            page.filterText="browser";
            tryCompare(part("windowGrid"),"count",0);
            page.filterText="";
            tryCompare(part("windowGrid"),"count",1);
            windowState.standaloneWorkspaces=[rows[0]];
            tryCompare(page,"workspaceFilter","");
            tryCompare(part("windowGrid"),"count",3);
            compare(windowState.calls.length,0);
        }
        function test_app_state_filters_compose_and_keep_unknown_distinct() {
            root.width = 320;
            root.height = 900;
            windowState.standaloneMode = true;
            windowState.standaloneWindowCapabilities = ["window-list","window-focus","workspace-list","workspace-focus"];
            const ws=[{id:"niri:1",index:1,name:"one",output:"DP-1",active:true,focused:true},
                {id:"niri:2",index:2,name:"two",output:"DP-1",active:false,focused:false}];
            windowState.standaloneWorkspaces=ws;
            const a=windowRow("a","blender"); a.minimized=true; a.workspaceRef=ws[0].id;
            const b=windowRow("b","blender"); b.minimized=false; b.workspaceRef=ws[0].id;
            const c=windowRow("c","browser"); c.workspaceRef=ws[0].id;
            const d=windowRow("d","blender"); d.minimized=true; d.workspaceRef=ws[1].id;
            open([a,b,c,d],"");
            const strip=part("windowExtraFilters");
            verify(!strip.visible);
            page.openFilter();
            tryCompare(strip,"visible",true);
            tryCompare(strip,"columns",1);
            const app=part("windowAppFilter"), state=part("windowStateFilter");
            tryVerify(() => app.width>=48 && app.height>=48 && state.width>=48 && state.height>=48);
            app.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(page,"windowAppFilter","blender");
            tryCompare(part("windowGrid"),"count",3);
            state.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(page,"windowStateFilter","minimized");
            tryCompare(part("windowGrid"),"count",2);
            page.selectWorkspaceFilter(ws[0].id);
            tryCompare(part("windowGrid"),"count",1);
            compare(part("windowCard-a").windowId,"a");
            page.filterText="no match";
            tryCompare(part("windowGrid"),"count",0);
            page.filterText="";
            tryCompare(part("windowGrid"),"count",1);
            page.selectWindowStateFilter("not-minimized");
            tryCompare(part("windowGrid"),"count",1);
            tryVerify(() => findChild(page, "windowCard-b") !== null);
            compare(part("windowCard-b").windowId,"b");
            page.selectWindowAppFilter("");
            page.selectWindowStateFilter("unknown");
            tryCompare(part("windowGrid"),"count",1);
            tryVerify(() => findChild(page, "windowCard-c") !== null);
            compare(part("windowCard-c").windowId,"c");
            page.selectWindowAppFilter("blender");
            windowState.windows=[c];
            tryCompare(part("windowGrid"),"count",0);
            compare(page.windowAppFilter,"blender");
            compare(app.currentValue,"blender");
            verify(page.appFilterOptions.some(option=>option.id==="blender" && option.label.includes("0")));
            root.width=640;
            tryCompare(strip,"columns",2);
            part("windowFilterField").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Escape);
            tryCompare(page,"windowAppFilter","");
            tryCompare(page,"windowStateFilter","");
            tryCompare(strip,"visible",false);
            compare(page.workspaceFilter,ws[0].id);
            tryCompare(part("windowGrid"),"count",1);
            compare(windowState.calls.length,0,"filtering must never dispatch a window action");
            compare(root.sheetCloses,0);
        }
        function test_unknown_only_backend_does_not_offer_minimized_filter() {
            windowState.standaloneMode=true;
            windowState.standaloneWindowCapabilities=["window-list"];
            open([windowRow("a","one"),windowRow("b","two")],"");
            page.openFilter();
            tryCompare(part("windowExtraFilters"),"visible",true);
            verify(part("windowAppFilter").visible);
            verify(!part("windowStateFilter").visible);
            page.selectWindowStateFilter("minimized");
            compare(page.windowStateFilter,"");
            compare(part("windowGrid").count,2);
            compare(windowState.calls.length,0);
        }
        function test_existing_workspace_move_keeps_opaque_destination_and_revalidates() {
            root.height=650;
            windowState.standaloneMode=true;
            windowState.standaloneWindowCapabilities=["window-list","workspace-list","workspace-focus","window-move-workspace-ref"];
            const a=windowRow("a"); a.workspaceRef="niri:1";
            const b=windowRow("b"); b.workspaceRef="niri:2";
            const rows=[{id:"niri:1",index:1,name:"one",output:"DP-1",active:true,focused:true},
                {id:"niri:18446744073709551615",index:2,name:"two",output:"DP-1",active:false,focused:false}];
            windowState.standaloneWorkspaces=rows;
            open([a,b],"");
            tryVerify(()=>focused("windowActivate-a"));
            verify(part("windowWorkspaceDestinationRow").visible);
            compare(page.workspaceDestinations.length,1);
            const move=part("windowWorkspaceMoveExisting");
            verify(!move.enabled);
            page.chosenWorkspaceRef=rows[1].id;
            verify(move.enabled);
            mouseClick(move);
            compare(lastCall().action,"move-workspace-ref");
            compare(lastCall().argument.id,"a");
            compare(lastCall().argument.workspaceRef,rows[1].id);
            compare(page.chosenWorkspaceRef,"");
            page.chosenWorkspaceRef=rows[1].id;
            windowState.standaloneWorkspaces=[rows[0]];
            tryCompare(page,"chosenWorkspaceRef","");
            compare(windowState.calls.length,1);
        }
        function test_workspace_strip_is_available_without_windows_and_gates_focus() {
            windowState.standaloneMode = true;
            windowState.standaloneWindowCapabilities = ["workspace-list","workspace-focus","window-list"];
            windowState.standaloneWorkspaces = [
                {id:"niri:18446744073709551615",index:1,name:"work",output:"DP-1",active:true,focused:true},
                {id:"niri:2",index:2,name:"",output:"DP-1",active:false,focused:false}];
            open([], "");
            verify(part("windowWorkspaceStrip").visible);
            verify(!part("workspaceFocus-niri:18446744073709551615").enabled);
            const other = part("workspaceFocus-niri:2");
            verify(other.enabled);
            mouseClick(other);
            compare(lastCall().action,"focus-workspace");
            compare(lastCall().argument,"niri:2");
            windowState.standaloneWindowBusy = true;
            verify(!other.enabled);
            page.focusWorkspace("niri:2");
            compare(windowState.calls.length,1);
            windowState.standaloneWindowCapabilities = ["window-list"];
            tryCompare(part("windowWorkspaceStrip"),"visible",false);
        }
        function test_workspace_move_press_cannot_retarget_to_another_destination() {
            root.height=760;
            windowState.standaloneMode=true;
            windowState.standaloneWindowSessionEpoch=7;
            windowState.standaloneWindowCapabilities=["window-list","workspace-list","window-move-workspace-ref"];
            const spaces=[{id:"niri:1",index:1,name:"one",output:"DP-1",active:true,focused:true},
                {id:"niri:2",index:2,name:"two",output:"DP-1",active:false,focused:false},
                {id:"niri:3",index:3,name:"three",output:"DP-1",active:false,focused:false}];
            windowState.standaloneWorkspaces=spaces;
            open([Object.assign(windowRow("niri:50","blender"),{workspaceRef:"niri:1",output:"DP-1"})],"");
            const move=part("windowWorkspaceMoveExisting");
            page.chosenWorkspaceRef="niri:2";
            tryCompare(move,"enabled",true);
            mousePress(move);
            verify(move.pressedIntent!==null);
            page.chosenWorkspaceRef="niri:3";
            tryCompare(move,"pressedIntent",null);
            page.chosenWorkspaceRef="niri:2";
            mouseRelease(move);
            compare(windowState.calls.length,0);
            mouseClick(move);
            compare(lastCall().argument.workspaceRef,"niri:2");
            page.chosenWorkspaceRef="niri:3";
            mousePress(move);
            windowState.standaloneWindowSessionEpoch=8;
            tryCompare(move,"pressedIntent",null);
            mouseRelease(move);
            compare(windowState.calls.length,1);
        }
        function test_numbered_workspace_move_is_capability_gated() {
            root.height = 650;
            windowState.standaloneMode = true;
            windowState.standaloneWindowCapabilities = ["window-focus", "window-move-workspace"];
            const a = windowRow("a"); a.workspace = 2;
            const b = windowRow("b"); b.workspace = 4;
            open([a,b], "");
            tryVerify(() => focused("windowActivate-a"));
            const field = part("windowWorkspaceField");
            const move = part("windowWorkspaceMove");
            verify(part("windowWorkspaceRow").visible);
            field.text = "2"; verify(!move.enabled);
            field.text = "0"; verify(!move.enabled);
            field.text = "3"; verify(move.enabled);
            windowState.standaloneWindowBusy = true;
            verify(!move.enabled);
            page.moveSelectedWorkspace();
            compare(windowState.calls.length,0);
            windowState.standaloneWindowBusy = false;
            windowState.acceptWorkspaceMove = false;
            mouseClick(move);
            compare(field.text,"3");
            windowState.acceptWorkspaceMove = true;
            mouseClick(move);
            compare(lastCall().action, "move-workspace");
            compare(lastCall().argument.id, "a");
            compare(lastCall().argument.workspace, 3);
            compare(field.text, "");
            field.text = "5";
            mouseClick(part("windowLayoutNext"));
            compare(page.selectedWindow.id,"b");
            compare(field.text,"");
            compare(windowState.calls.length,2);
            windowState.standaloneWindowCapabilities = ["window-focus"];
            tryCompare(part("windowWorkspaceRow"),"visible",false);
        }
        function test_empty_state_mascot_never_covers_its_message() {
            windowState.windowMessage = "열린 창이 없습니다.";
            for (const height of [440, 300, 240, 210, 190]) {
                root.height = height;
                open([]);
                const mascot = part("windowEmptyMascot");
                const message = part("windowEmptyMessage");
                verify(message.visible);
                if (mascot.visible) {
                    const bottom = mascot.mapToItem(page, 0, mascot.height).y;
                    const top = message.mapToItem(page, 0, 0).y;
                    verify(bottom <= top, "mascot ends above the message at " + height + ": " + bottom + " > " + top);
                }
                const area = message.parent;
                verify(message.y >= 0 && message.y + message.height <= area.height + 1, "message stays inside at " + height);
                page.destroy();
                page = null;
                wait(0);
            }
            windowState.windowMessage = "";
        }
        function test_a_row_can_say_it_is_active() {
            const rows = [windowRow("a"), windowRow("b")];
            rows[1].active = true;
            open(rows, "");
            compare(part("windowCard-b").current, true);
            compare(part("windowCard-a").current, false);
            tryVerify(() => part("windowActivate-a").activeFocus);
        }
        function test_without_an_active_window_the_first_card_has_the_keyboard() {
            open([windowRow("a"), windowRow("b")], "");
            tryVerify(() => part("windowActivate-a").activeFocus);
            compare(part("windowActivate-a").visualFocus, false, "no focus ring until the keyboard is used");
        }
        function test_arrows_walk_the_grid() {
            open([windowRow("a"), windowRow("b"), windowRow("c"), windowRow("d"), windowRow("e")], "");
            const grid = part("windowGrid");
            compare(grid.columns, 2);
            tryVerify(() => part("windowActivate-a").activeFocus);
            keyClick(Qt.Key_Right);
            verify(part("windowActivate-b").activeFocus);
            verify(part("windowActivate-b").visualFocus, "keyboard moves show the focus ring");
            keyClick(Qt.Key_Down);
            verify(part("windowActivate-d").activeFocus);
            keyClick(Qt.Key_Left);
            verify(part("windowActivate-c").activeFocus);
            keyClick(Qt.Key_Down);
            verify(part("windowActivate-e").activeFocus);
            keyClick(Qt.Key_Down);
            verify(part("windowActivate-e").activeFocus, "the last row stays put");
            keyClick(Qt.Key_Up);
            keyClick(Qt.Key_Up);
            verify(part("windowActivate-a").activeFocus);
            keyClick(Qt.Key_Up);
            verify(part("windowActivate-a").activeFocus, "the first row stays put");
            compare(windowState.calls.length, 0, "moving never activates or closes");
            root.width = 400;
            waitForRendering(page);
            compare(grid.columns, 1);
            keyClick(Qt.Key_Down);
            verify(part("windowActivate-b").activeFocus, "one column: Down is the next window");
        }
        function test_window_rotation_uses_one_move_and_keeps_the_selected_card() {
            const a=windowRow("a"), b=windowRow("b"), c=windowRow("c"), d=windowRow("d");
            open([a,b,c,d],"");
            const grid=part("windowGrid");
            const row=part("windowActivate-b");
            const card=part("windowCard-b");
            verify(page.focusCard(1, Qt.TabFocusReason));
            verify(row.activeFocus);
            compare(page.selectedWindow.id,"b");
            const moves=createTemporaryObject(spyFactory,root,{target:grid.model,signalName:"rowsMoved"});
            verify(moves !== null && moves.valid);
            windowState.windows=[b,c,d,a];
            tryCompare(grid,"count",4);
            compare(moves.count,1,"one displaced window needs one model move");
            compare(grid.model.get(0).windowId,"b");
            compare(grid.model.get(3).windowId,"a");
            compare(part("windowCard-b"),card);
            compare(part("windowActivate-b"),row);
            compare(page.selectedWindow.id,"b");
            tryVerify(() => row.activeFocus);
            windowState.windows=[Object.assign({},b,{title:"새 제목"}),c,d,a];
            compare(moves.count,1,"caption-only change never moves rows");
            compare(card.caption,"새 제목");
            verify(row.activeFocus);
            keyClick(Qt.Key_Return);
            compare(lastCall().argument,"b");
        }
        function test_delete_and_ctrl_w_close_the_focused_window_and_focus_moves_on() {
            open([windowRow("a"), windowRow("b"), windowRow("c")], "");
            tryVerify(() => part("windowActivate-a").activeFocus);
            keyClick(Qt.Key_Right);
            keyClick(Qt.Key_Delete);
            compare(lastCall().action, "close");
            compare(lastCall().argument, "b");
            // The bridge reports the window gone: the next one takes the keyboard.
            windowState.windows = [windowRow("a"), windowRow("c")];
            tryVerify(() => focused("windowActivate-c"));
            verify(part("windowActivate-c").visualFocus);
            keyClick(Qt.Key_W, Qt.ControlModifier);
            compare(lastCall().action, "close");
            compare(lastCall().argument, "c");
            windowState.windows = [windowRow("a")];
            tryVerify(() => focused("windowActivate-a"), 1000, "the last window takes the place of the last card");
            keyClick(Qt.Key_W);
            compare(windowState.calls.length, 2, "a plain W is not a shortcut");
        }
        function test_middle_click_closes_and_touch_keeps_its_button() {
            open([windowRow("a"), windowRow("b")], "");
            const row = part("windowActivate-b");
            mouseClick(row, 70, 35, Qt.MiddleButton);
            compare(windowState.calls.length, 1);
            compare(lastCall().action, "close");
            compare(lastCall().argument, "b");
            mouseClick(row, 70, 35);
            compare(lastCall().action, "activate", "a left click still switches");
            const close = part("windowClose-a");
            verify(close.width >= 48 && close.height >= 48, "touch close target");
            const finger = touchEvent(close);
            finger.press(0, close, close.width / 2, close.height / 2).commit();
            finger.release(0, close, close.width / 2, close.height / 2).commit();
            compare(lastCall().action, "close");
            compare(lastCall().argument, "a");
        }
        function test_late_window_list_still_gets_the_keyboard_once() {
            open([], "");
            windowState.windows = [windowRow("a"), windowRow("b")];
            tryVerify(() => focused("windowActivate-a"));
            keyClick(Qt.Key_Right);
            windowState.windows = [windowRow("z"), windowRow("a"), windowRow("b")];
            wait(0);
            verify(part("windowActivate-b").activeFocus, "a refresh never takes the keyboard back");
        }
        function namedRows() {
            return [{id: "a", title: "받은 편지함 — Firefox", icon: "", appId: "org.mozilla.firefox"},
                    {id: "b", title: "카카오톡", icon: "", appId: "kakaotalk"},
                    {id: "c", title: "notes.md — Kate", icon: "", appId: "org.kde.kate"}];
        }
        function test_typing_reveals_a_filter_that_narrows_the_cards() {
            open(namedRows(), "");
            const filter = part("windowFilter");
            compare(filter.visible, false, "no search box while idle");
            compare(part("windowGrid").count, 3);
            tryVerify(() => part("windowActivate-a").activeFocus);
            keyClick("k");
            keyClick("a");
            keyClick("t");
            tryCompare(filter, "visible", true);
            compare(part("windowFilterField").text, "kat");
            verify(part("windowFilterField").activeFocus, "the field takes the keyboard for the input method");
            compare(part("windowGrid").count, 1);
            verify(findChild(page, "windowCard-c") !== null);
            compare(part("windowFilterCount").text, "1개");
            verify(part("windowEnterRing").visible, "the card Enter opens is marked");
            keyClick(Qt.Key_Return);
            compare(lastCall().action, "activate");
            compare(lastCall().argument, "c");
        }
        function test_hangul_initials_and_keys_typed_in_the_wrong_mode_match() {
            open(namedRows(), "");
            tryVerify(() => part("windowActivate-a").activeFocus);
            keyClick("z");
            compare(part("windowFilterField").text, "z");
            part("windowFilterField").text = "zkzk";
            compare(part("windowGrid").count, 1, "Latin keys typed for 카카");
            verify(findChild(page, "windowCard-b") !== null);
            part("windowFilterField").text = "ㅋㅋ";
            compare(part("windowGrid").count, 1, "초성");
            part("windowFilterField").text = "카카오";
            compare(part("windowGrid").count, 1);
            part("windowFilterField").text = "편지";
            compare(part("windowGrid").count, 1);
            verify(findChild(page, "windowCard-a") !== null);
            part("windowFilterField").text = "없는 창";
            compare(part("windowGrid").count, 0);
        }
        function test_multiple_window_terms_and_omitted_korean_spacing() {
            windowState.standaloneMode = true;
            windowState.standaloneWindowCapabilities = ["window-list", "window-focus"];
            root.width = 340;
            root.height = 640;
            open([
                {id: "a", title: "받은 편지함", appId: "org.mozilla.firefox", icon: "browser"},
                {id: "b", title: "편지 초안", appId: "org.kde.kate", icon: "editor"},
                {id: "c", title: "기록", appId: "org.mozilla.firefox", icon: "browser"},
                {id: "d", title: "카카오톡", appId: "kakaotalk", icon: ""}
            ], "");
            page.openFilter();
            const field = part("windowFilterField");
            const grid = part("windowGrid");
            tryVerify(() => field.activeFocus);
            for (const pair of [["firefox 편지", "a"], ["편지 firefox", "a"],
                ["ＦＩＲＥＦＯＸ　편지", "a"], ["firefox  ㅍㅈㅎ", "a"],
                ["받은편지함", "a"], ["zkzk kakaotalk", "d"],
                ["browser 기록", "c"], ["편지 kate", "b"]]) {
                field.text = pair[0];
                tryCompare(grid, "count", 1);
                tryVerify(() => grid.currentItem && grid.currentItem.windowId === pair[1]);
                tryCompare(part("windowFilterCount"), "text", "1개");
            }
            compare(windowState.calls.length, 0, "searching never activates a window");
            field.text = "firefox 없는";
            tryCompare(grid, "count", 0);
            keyClick(Qt.Key_Return);
            compare(windowState.calls.length, 0, "Enter with no results does nothing");
            field.text = "firefox 편지";
            tryCompare(grid, "count", 1);
            keyClick(Qt.Key_Return);
            compare(lastCall().action, "activate");
            compare(lastCall().argument, "a");
            keyClick(Qt.Key_Escape);
            tryCompare(grid, "count", 4);
            compare(root.sheetCloses, 0);
        }
        function test_backspace_and_escape_clear_the_filter_before_closing() {
            open(namedRows(), "");
            tryVerify(() => part("windowActivate-a").activeFocus);
            keyClick("k");
            keyClick("a");
            compare(part("windowGrid").count, 2, "Kate and kakaotalk");
            keyClick(Qt.Key_Backspace);
            compare(part("windowFilterField").text, "k");
            keyClick(Qt.Key_Down);
            verify(part("windowGrid").currentItem.hasKeyboard, "Down moves from the filter to the cards");
            keyClick(Qt.Key_Backspace);
            compare(page.filterText, "", "Backspace on a card still edits the filter");
            compare(part("windowGrid").count, 3);
            keyClick("x");
            compare(page.filterText, "x");
            keyClick(Qt.Key_Escape);
            compare(page.filterText, "", "the first Esc clears the filter");
            compare(root.sheetCloses, 0);
            tryCompare(part("windowFilter"), "visible", false);
            tryVerify(() => part("windowGrid").currentItem && part("windowGrid").currentItem.hasKeyboard);
            keyClick(Qt.Key_Escape);
            compare(root.sheetCloses, 1, "with no filter, Esc closes the sheet");
            compare(windowState.calls.length, 0, "filtering never activates or closes a window");
        }
        function test_touch_can_open_and_clear_the_filter_without_a_keyboard() {
            open(namedRows(), "");
            const toggle = part("windowFilterToggle");
            verify(toggle.visible && toggle.width >= 48 && toggle.height >= 48, "a visible 48px search button");
            compare(part("windowFilter").visible, false);
            mouseClick(toggle);
            tryCompare(part("windowFilter"), "visible", true);
            verify(part("windowFilterField").activeFocus, "the field takes the keyboard for the on-screen keyboard");
            compare(part("windowFilterClear").visible, false, "nothing to clear yet");
            part("windowFilterField").text = "카카오";
            compare(part("windowGrid").count, 1);
            const clear = part("windowFilterClear");
            tryCompare(clear, "visible", true);
            verify(clear.width >= 48 && clear.height >= 48, "a 48px clear button");
            waitForRendering(page);
            const at = clear.mapToItem(toggle, 0, 0);
            verify(at.x + clear.width <= 0, "the clear button sits apart from the search button");
            mouseClick(clear);
            compare(page.filterText, "");
            compare(part("windowGrid").count, 3);
            verify(part("windowFilter").visible, "the pill stays for the next word");
            verify(part("windowFilterField").activeFocus);
            keyClick(Qt.Key_Escape);
            tryCompare(part("windowFilter"), "visible", false);
            compare(root.sheetCloses, 0, "the first Esc closes the filter only");
            mouseClick(toggle);
            tryCompare(part("windowFilter"), "visible", true);
            part("windowFilterField").text = "kate";
            mouseClick(toggle);
            compare(page.filterText, "", "the search button closes and clears the filter");
            tryCompare(part("windowFilter"), "visible", false);
            compare(part("windowGrid").count, 3);
            compare(windowState.calls.length, 0);
        }
        function test_escape_leaves_pairing_before_closing_the_sheet() {
            windowState.pairingVerified = true;
            open([windowRow("a"), windowRow("b")], "");
            page.choosingPair = true;
            part("windowPairBack").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Escape);
            compare(page.choosingPair, false, "Esc returns to the open windows");
            compare(root.sheetCloses, 0, "and keeps the sheet");
            tryVerify(() => part("windowPairEntry").activeFocus, 1000, "on the button that started it");
            keyClick(Qt.Key_Escape);
            compare(root.sheetCloses, 1);
            windowState.pairingVerified = false;
        }
        function test_filter_pill_pops_in_and_snaps_without_motion() {
            theme.applyOptions(theme.normalized({animationsEnabled: true}));
            open(namedRows(), "");
            const filter = part("windowFilter");
            page.openFilter();
            tryCompare(filter, "reveal", 1, 2000);
            compare(filter.popping, true);
            page.clearFilter();
            tryCompare(filter, "visible", false, 2000);
            theme.applyOptions(theme.normalized({animationsEnabled: false}));
            page.openFilter();
            compare(filter.reveal, 1, "no animation to wait for");
            compare(filter.popping, false);
            page.clearFilter();
            compare(filter.visible, false);
        }
        function test_plain_words_replace_developer_terms() {
            windowState.standaloneMode = true;
            windowState.standaloneWindowCapabilities = ["window-list"];
            open([windowRow("a")], "");
            compare(part("windowReadOnlyHint").text, "이 화면에서는 창을 보기만 할 수 있습니다.");
            compare(part("windowFilterToggle").label, "창 찾기");
            compare(part("windowFilterField").Accessible.name, "창 찾기");
            windowState.standaloneMode = false;
            windowState.standaloneWindowCapabilities = [];
        }
    }
}
