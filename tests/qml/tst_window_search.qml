// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 900
    height: 900
    EverydayTheme { id: sampleTheme }
    Component { id: windowSearchComponent; Shell.WindowSearchTool { theme: sampleTheme; width: 400; height: 620 } }
    TestCase {
        name: "WindowSearchTool"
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
        function test_legacy_query_handoff_and_intent_validation() {
            create(windowSearchComponent);
            widget.scope=3; widget.filter="minimized";
            verify(widget.openQuery("blender"));
            compare(widget.query,"blender");
            compare(widget.scope,0);
            compare(widget.filter,"all");
            widget.entryIntent={serial:1,query:"krita"};
            widget.active=true;
            compare(widget.query,"krita");
            widget.entryIntent={serial:2,query:42};
            compare(widget.query,"krita");
            compare(widget.consumedIntent,1);
        }
        function test_open_query_preserves_codepoints_and_rejects_controls() {
            create(windowSearchComponent);
            const longQuery="😀".repeat(129);
            verify(widget.openQuery(longQuery));
            compare(Array.from(widget.query).length,128);
            compare(child("windowSearchField").text,widget.query);
            verify(!widget.openQuery("bad\nquery"));
            compare(Array.from(widget.query).length,128);
        }
        function test_escape_cancels_window_confirmation() {
            create(windowSearchComponent,{active:true});
            const bridge=child("windowSearchBridge");
            tryCompare(bridge,"running",true);
            const worker=findChild(bridge,"bridgeWorker");
            verify(!!worker);
            worker.stdout.text=JSON.stringify({ok:true,epoch:"0123456789abcdef",active:1,query:"",scope:0,filter:"all",page:0,total:1,
                windows:[{id:"1111111111111111",workspace:3,title:"Blender",app:"blender",hidden:false,group:"",groupSize:0,groupVisible:false}]});
            worker.stdout.streamFinished(); worker.running=false; worker.exited(0,0);
            tryCompare(bridge,"running",false);
            const field=child("windowSearchField");
            field.forceActiveFocus();
            keyClick(Qt.Key_Return);
            tryCompare(widget,"pendingOperation","window");
            tryCompare(field,"activeFocus",false);
            keyClick(Qt.Key_Escape);
            tryCompare(widget,"pendingOperation","");
            tryCompare(field,"activeFocus",true);
        }
        function test_window_search_rejects_old_reply_and_clears_pending() {
            create(windowSearchComponent);
            const spec={query:"blender",scope:0,filter:"all",page:0};
            const reply={ok:true,epoch:"0123456789abcdef",active:1,query:"blender",scope:0,filter:"all",page:0,total:1,
                windows:[{id:"1111111111111111",workspace:3,title:"Blender",app:"blender",hidden:false,group:"",groupSize:0,groupVisible:false}]};
            verify(widget.acceptReply(reply,spec));
            compare(widget.selectedIndex,0);
            widget.navigate(1);
            compare(widget.selectedIndex,0);
            widget.pendingOperation="move-window";
            compare(child("windowSearchConfirm").enabled,false);
            widget.destination=2;
            compare(child("windowSearchConfirm").enabled,true);
            verify(!widget.acceptReply(reply,Object.assign({},spec,{query:"krita"})));
            compare(widget.result,null);
            compare(widget.pendingOperation,"");
        }
        function test_held_confirmation_cannot_be_redirected_to_another_workspace() {
            create(windowSearchComponent,{active:true});
            const bridge=child("windowSearchBridge");
            tryCompare(bridge,"running",true);
            const worker=findChild(bridge,"bridgeWorker");
            worker.stdout.text=JSON.stringify({ok:true,epoch:"0123456789abcdef",active:1,query:"",scope:0,filter:"all",page:0,total:1,
                windows:[{id:"1111111111111111",workspace:3,title:"Blender",app:"blender",hidden:false,group:"",groupSize:0,groupVisible:false}]});
            worker.stdout.streamFinished(); worker.running=false; worker.exited(0,0);
            tryCompare(bridge,"running",false);
            widget.choose("move-window");
            tryCompare(child("windowSearchDestination"),"activeFocus",true);
            widget.destination=2;
            const confirm=child("windowSearchConfirm");
            tryCompare(confirm,"enabled",true);
            confirm.forceActiveFocus();
            tryVerify(()=>confirm.activeFocus);
            const serial=bridge.serial;
            // Space exercises the actual Button pressed/released path
            // without depending on scrolling or a particular viewport.
            keyPress(Qt.Key_Space);
            tryCompare(confirm,"pressed",true);
            widget.destination=4;
            widget.destination=2;
            keyRelease(Qt.Key_Space);
            compare(bridge.serial,serial);
            compare(widget.pendingOperation,"move-window");
            confirm.forceActiveFocus();
            keyClick(Qt.Key_Space);
            tryCompare(bridge,"serial",serial+1);
            compare(worker.command[6],"2");
        }
        function test_confirmation_reset_observer_cannot_redirect_destination() {
            create(windowSearchComponent,{active:true});
            const bridge=child("windowSearchBridge");
            tryCompare(bridge,"running",true);
            const worker=findChild(bridge,"bridgeWorker");
            worker.stdout.text=JSON.stringify({ok:true,epoch:"0123456789abcdef",active:1,query:"",scope:0,filter:"all",page:0,total:1,
                windows:[{id:"1111111111111111",workspace:3,title:"Blender",app:"blender",hidden:false,group:"",groupSize:0,groupVisible:false}]});
            worker.stdout.streamFinished(); worker.running=false; worker.exited(0,0);
            tryCompare(bridge,"running",false);
            widget.choose("move-window");
            tryCompare(child("windowSearchDestination"),"activeFocus",true);
            widget.destination=2;
            const confirm=child("windowSearchConfirm");
            tryCompare(confirm,"enabled",true);
            confirm.forceActiveFocus();
            const serial=bridge.serial;
            keyPress(Qt.Key_Space);
            verify(confirm.armed);
            let changed=false;
            const replace=()=>{
                if (changed || confirm.armed) return;
                changed=true;
                widget.destination=4;
                widget.destination=2;
            };
            confirm.armedChanged.connect(replace);
            try { keyRelease(Qt.Key_Space); }
            finally { confirm.armedChanged.disconnect(replace); }
            verify(changed);
            compare(bridge.serial,serial);
            keyClick(Qt.Key_Space);
            tryCompare(bridge,"serial",serial+1);
            compare(worker.command[6],"2");
        }
        function test_unicode_query_reaches_request_unchanged_data() {
            return [{tag:"feff",query:" \ufeff "}, {tag:"astral-limit",query:"😀".repeat(128)}];
        }
        function test_unicode_query_reaches_request_unchanged(row) {
            create(windowSearchComponent);
            const field=child("windowSearchField");
            field.insert(0,row.query);
            compare(field.text,row.query);
            // insert() exercises TextInput's UTF-16 editing limit and textEdited.
            compare(widget.query,row.query);
            widget.active=true;
            const bridge=child("windowSearchBridge");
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
            create(windowSearchComponent,{width:row.width,height:row.height});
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
