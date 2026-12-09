// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 900
    height: 900
    EverydayTheme { id: sampleTheme }
    Component { id: paletteComponent; Shell.DesktopPaletteTool { theme: sampleTheme; width: 400; height: 620 } }
    TestCase {
        name: "DesktopPaletteTool"
        when: windowShown
        property var widget: null
        function create(component, options) {
            widget = createTemporaryObject(component, root, options || {});
            verify(widget !== null);
            waitForRendering(widget);
        }
        function child(name) {
            const item = findChild(widget, name);
            verify(item !== null, "Missing " + name);
            return item;
        }
        SignalSpy { id: routeSpy; signalName: "routeRequested" }
        function test_keyboard_opens_local_route_while_live_sources_unavailable() {
            create(paletteComponent,{active:true,category:"tool",query:"색상"});
            routeSpy.clear(); routeSpy.target=widget;
            const field=child("desktopPaletteField");
            field.forceActiveFocus();
            keyClick(Qt.Key_Return);
            tryCompare(routeSpy,"count",1);
            compare(routeSpy.signalArguments[0][0].tab,"color");
        }
        function test_held_open_action_does_not_follow_a_new_selected_row() {
            create(paletteComponent,{active:true,category:"tool"});
            routeSpy.target=widget; routeSpy.clear();
            const open=child("desktopPaletteOpenSelection");
            const first=widget.selectedKey;
            open.forceActiveFocus(Qt.TabFocusReason);
            keyPress(Qt.Key_Space);
            verify(open.armed);
            widget.move(1);
            verify(widget.selectedKey!==first);
            widget.select(first);
            keyRelease(Qt.Key_Space);
            compare(routeSpy.count,0);
            keyClick(Qt.Key_Return);
            compare(routeSpy.count,1);
        }
        function test_window_acceptance_rejects_old_query() {
            create(paletteComponent);
            const spec={query:"blender",scope:0,filter:"all",page:0};
            const reply={ok:true,epoch:"0123456789abcdef",active:1,query:"blender",scope:0,filter:"all",page:0,total:1,
                windows:[{id:"1111111111111111",workspace:3,title:"Blender",app:"blender",hidden:false,group:"",groupSize:0,groupVisible:false}]};
            widget.query="blender";
            verify(widget.acceptWindows(reply,spec));
            compare(widget.selected.kind,"window");
            widget.pendingKey=widget.selectedKey; widget.pendingOperation="window";
            verify(!widget.acceptWindows(reply,Object.assign({},spec,{query:"krita"})));
            compare(widget.windowReply,null);
            compare(widget.pendingKey,"");
        }
        function test_escape_cancels_window_confirmation() {
            create(paletteComponent,{active:true,category:"window",query:"blender"});
            const bridge=child("desktopPaletteWindowBridge");
            tryCompare(bridge,"running",true);
            const worker=findChild(bridge,"bridgeWorker");
            verify(!!worker);
            worker.stdout.text=JSON.stringify({ok:true,epoch:"0123456789abcdef",active:1,query:"blender",scope:0,filter:"all",page:0,total:1,
                windows:[{id:"1111111111111111",workspace:3,title:"Blender",app:"blender",hidden:false,group:"",groupSize:0,groupVisible:false}]});
            worker.stdout.streamFinished(); worker.running=false; worker.exited(0,0);
            tryCompare(bridge,"running",false);
            const field=child("desktopPaletteField");
            field.forceActiveFocus();
            keyClick(Qt.Key_Return);
            tryCompare(widget,"pendingOperation","window");
            tryCompare(field,"activeFocus",false);
            keyClick(Qt.Key_Escape);
            tryCompare(widget,"pendingOperation","");
            tryCompare(field,"activeFocus",true);
        }
        function test_palette_offline_routes_and_selection() {
            create(paletteComponent);
            widget.query="색상";
            widget.category="tool";
            compare(widget.rows.length,1);
            compare(widget.selectedKey,"tool:color");
            widget.move(1);
            compare(widget.selectedKey,"tool:color");
            widget.query="workspace 3";
            widget.category="workspace";
            compare(widget.selected.workspace,3);
            verify(!widget.acceptProfiles({ok:false,error:"invalid-response"}));
            compare(widget.selected.workspace,3);
        }
        function test_unicode_query_reaches_request_unchanged_data() {
            return [{tag:"feff",query:" \ufeff "}, {tag:"astral-limit",query:"😀".repeat(128)}];
        }
        function test_unicode_query_reaches_request_unchanged(row) {
            create(paletteComponent);
            const field=child("desktopPaletteField");
            field.insert(0,row.query);
            compare(field.text,row.query);
            // insert() exercises TextInput's UTF-16 editing limit and textEdited.
            compare(widget.query,row.query);
            widget.active=true;
            const bridge=child("desktopPaletteWindowBridge");
            tryCompare(bridge,"running",true);
            const worker=findChild(bridge,"bridgeWorker");
            verify(!!worker);
            compare(worker.command[3],row.query);
            compare(widget.requestSpec.query,row.query);
        }
        function test_theme_and_orientation_data() {
            return [{tag:"portrait",width:300,height:620}, {tag:"landscape",width:620,height:300}];
        }
        function test_theme_and_orientation(row) {
            sampleTheme.isDark=true;
            sampleTheme.motionEnabled=true;
            sampleTheme.reducedMotion=false;
            sampleTheme.fades=true;
            sampleTheme.travel=12;
            create(paletteComponent,{width:row.width,height:row.height});
            verify(waitForPolish(widget.Window.window));
            verify(Number.isFinite(widget.scroller.contentHeight));
            verify(widget.scroller.contentWidth<=widget.width);
            function check(item) {
                if (!item.visible) return;
                if (item.Accessible.role===Accessible.Button) {
                    verify(item.width>=48);
                    verify(item.height>=48);
                    const p=item.mapToItem(widget,0,0);
                    verify(p.x>=-1&&p.x+item.width<=widget.width+1);
                }
                for (const child of item.children) check(child);
            }
            check(widget);
            sampleTheme.reducedMotion=true;
            sampleTheme.motionEnabled=false;
            verify(waitForPolish(widget.Window.window));
            verify(Number.isFinite(widget.scroller.contentHeight));
        }
    }
}
