// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 900
    height: 900
    EverydayTheme { id: sampleTheme }
    Component { id: navigatorComponent; Shell.DesktopNavigatorTool { theme: sampleTheme; width: 400; height: 620 } }
    TestCase {
        name: "DesktopNavigatorTool"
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
        function test_active_construction_is_safe() {
            create(navigatorComponent, {active:true});
            verify(widget.active);
        }
        function finish(bridge, reply) {
            const worker=findChild(bridge,"bridgeWorker");
            verify(!!worker);
            const ticket=bridge.serial;
            worker.stdout.text=JSON.stringify(reply);
            worker.stdout.streamFinished();
            worker.running=false;
            worker.exited(0,0);
            tryVerify(()=>!bridge.running||bridge.serial>ticket);
        }
        function test_late_catalog_reply_reissues_latest_query() {
            create(navigatorComponent,{active:true,kind:"workspaces"});
            const bridge=child("navigatorBridge");
            tryCompare(bridge,"running",true);
            widget.query="krita";
            const reply={ok:true,epoch:"0123456789abcdef",active:1,query:"",kind:"workspaces",page:0,total:1,
                entries:[{kind:"workspace",key:"3",title:"작업 공간 3",detail:"",workspace:3,count:0,hidden:0,target:""}]};
            finish(bridge,reply);
            compare(widget.result,null);
            tryCompare(bridge,"running",true);
            compare(findChild(bridge,"bridgeWorker").command[3],"krita");
            reply.query="krita";
            finish(bridge,reply);
            compare(widget.result.query,"krita");
            widget.visible=false;
            compare(widget.result,null);
        }
        function test_escape_cancels_confirmation_and_restores_query_focus() {
            create(navigatorComponent,{active:true,kind:"workspaces"});
            const bridge=child("navigatorBridge");
            tryCompare(bridge,"running",true);
            const spec={query:"",kind:"workspaces",page:0};
            finish(bridge,{ok:true,epoch:"0123456789abcdef",active:1,query:"",kind:"workspaces",page:0,total:1,
                entries:[{kind:"workspace",key:"3",title:"작업 공간 3",detail:"",workspace:3,count:0,hidden:0,target:""}]});
            const field=child("navigatorField");
            field.forceActiveFocus();
            keyClick(Qt.Key_Return);
            tryVerify(()=>!!widget.pending);
            tryCompare(field,"activeFocus",false);
            keyClick(Qt.Key_Escape);
            tryCompare(widget,"pending",null);
            tryCompare(field,"activeFocus",true);
        }
        SignalSpy { id: toolSpy; signalName: "toolRequested" }
        function test_held_open_action_does_not_follow_a_new_selected_row() {
            create(navigatorComponent,{active:true,kind:"tools"});
            toolSpy.target=widget; toolSpy.clear();
            const open=child("navigatorOpenSelection");
            widget.selectedIndex=0;
            verify(open.enabled);
            open.forceActiveFocus(Qt.TabFocusReason);
            keyPress(Qt.Key_Space);
            verify(open.armed);
            const first=widget.selected.key;
            widget.selectedIndex=1;
            verify(widget.selected.key!==first);
            widget.selectedIndex=0;
            keyRelease(Qt.Key_Space);
            compare(toolSpy.count,0);
            keyClick(Qt.Key_Return);
            compare(toolSpy.count,1);
            compare(toolSpy.signalArguments[0][0],first);
        }
        function test_reset_observer_cannot_redirect_open_action() {
            create(navigatorComponent,{active:true,kind:"tools"});
            toolSpy.target=widget; toolSpy.clear();
            const open=child("navigatorOpenSelection");
            widget.selectedIndex=0;
            const first=widget.selected.key;
            open.forceActiveFocus(Qt.TabFocusReason);
            keyPress(Qt.Key_Space);
            verify(open.armed);
            let changed=false;
            const replace=()=>{
                if (changed || open.armed) return;
                changed=true;
                widget.selectedIndex=1;
                widget.selectedIndex=0;
            };
            open.armedChanged.connect(replace);
            try { keyRelease(Qt.Key_Space); }
            finally { open.armedChanged.disconnect(replace); }
            verify(changed);
            compare(toolSpy.count,0);
            keyClick(Qt.Key_Return);
            compare(toolSpy.count,1);
            compare(toolSpy.signalArguments[0][0],first);
        }
        function test_local_tools_keep_keyboard_selection() {
            create(navigatorComponent);
            widget.kind="tools";
            widget.query="색상";
            compare(widget.rows.length,1);
            const field=child("navigatorField");
            field.forceActiveFocus();
            keyClick(Qt.Key_Down);
            compare(widget.selected.key,"color");
            keyClick(Qt.Key_Up);
            compare(widget.selected.key,"color");
        }
        function test_navigator_rejects_stale_catalog_and_clears_pending() {
            create(navigatorComponent);
            const spec={query:"",kind:"workspaces",page:0};
            const reply={ok:true,epoch:"0123456789abcdef",active:1,query:"",kind:"workspaces",page:0,total:1,
                entries:[{kind:"workspace",key:"3",title:"작업 공간 3",detail:"",workspace:3,count:0,hidden:0,target:""}]};
            verify(widget.acceptReply(reply,spec));
            compare(widget.selectedIndex,0);
            widget.pending={row:reply.entries[0]};
            verify(!widget.acceptReply(reply,Object.assign({},spec,{query:"old"})));
            compare(widget.result,null);
            compare(widget.pending,null);
        }
        function test_unicode_query_reaches_request_unchanged_data() {
            return [{tag:"feff",query:" \ufeff "}, {tag:"astral-limit",query:"😀".repeat(128)}];
        }
        function test_unicode_query_reaches_request_unchanged(row) {
            create(navigatorComponent);
            const field=child("navigatorField");
            field.insert(0,row.query);
            compare(field.text,row.query);
            // insert() exercises TextInput's UTF-16 editing limit and textEdited.
            compare(widget.query,row.query);
            widget.active=true;
            const bridge=child("navigatorBridge");
            tryCompare(bridge,"running",true);
            const worker=findChild(bridge,"bridgeWorker");
            verify(!!worker);
            compare(worker.command[3],row.query);
            compare(widget.sentSpec.query,row.query);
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
            create(navigatorComponent,{width:row.width,height:row.height});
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
