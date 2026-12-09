// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 900
    height: 900
    EverydayTheme { id: sampleTheme }
    Component { id: overviewComponent; Shell.WorkspaceOverviewTool { theme: sampleTheme; width: 400; height: 620 } }
    TestCase {
        name: "WorkspaceOverviewTool"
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
        function test_invalid_workspace_intent_is_ignored() {
            create(overviewComponent);
            widget.entryIntent={serial:1,workspace:10};
            compare(widget.consumeIntent(),0);
            compare(widget.consumedIntent,0);
        }
        function test_entry_during_request_reloads_requested_workspace() {
            create(overviewComponent,{active:true});
            const bridge=child("overviewBridge");
            const worker=findChild(bridge,"bridgeWorker");
            verify(!!worker);
            const serial=bridge.serial;
            widget.entryIntent={serial:1,workspace:3};
            worker.stdout.text=JSON.stringify({ok:false,error:"busy"});
            worker.stdout.streamFinished(); worker.running=false; worker.exited(0,0);
            tryCompare(bridge,"serial",serial+1);
            compare(worker.command[3],"3");
            compare(widget.snapshot,null);
        }
        function test_drag_scroll_stops_after_cancel() {
            create(overviewComponent,{active:true,height:300});
            const bridge=child("overviewBridge");
            const worker=findChild(bridge,"bridgeWorker");
            verify(!!worker);
            const spaces=Array.from({length:9},(_,i)=>({number:i+1,windows:i===2?1:0,hidden:0,groups:0}));
            worker.stdout.text=JSON.stringify({ok:true,epoch:"0123456789abcdef",active:3,selected:3,total:1,page:0,
                canRelocate:true,workspaces:spaces,profiles:[],windows:[{id:"1111111111111111",title:"한글 창",app:"paint",
                    hidden:false,group:"",groupVisible:false,bounds:[0,0,10000,10000]}]});
            worker.stdout.streamFinished(); worker.running=false; worker.exited(0,0);
            tryCompare(bridge,"running",false);
            verify(!!widget.snapshot);
            verify(waitForPolish(widget.Window.window));
            widget.scroller.contentY=0;
            const p=widget.scroller.mapToItem(widget,20,widget.scroller.height-1);
            widget.startDrag("window","1111111111111111",Qt.point(p.x,p.y-20));
            widget.updateDrag(p);
            tryVerify(()=>widget.scroller.contentY>0);
            verify(!widget.followFocus);
            widget.clearDrag();
            const before=widget.scroller.contentY;
            wait(64);
            compare(widget.scroller.contentY,before);
            verify(!widget.dragging);
        }
        function test_drag_contact_ownership_survives_other_grip_events() {
            create(overviewComponent,{active:true});
            const bridge=child("overviewBridge");
            const worker=findChild(bridge,"bridgeWorker");
            const spaces=Array.from({length:9},(_,i)=>({number:i+1,windows:i===0?2:0,hidden:0,groups:0}));
            worker.stdout.text=JSON.stringify({ok:true,epoch:"0123456789abcdef",active:1,selected:1,total:2,page:0,
                canRelocate:true,workspaces:spaces,profiles:[],windows:[
                    {id:"1111111111111111",title:"First",app:"paint",hidden:false,group:"",groupVisible:false,bounds:[0,0,4000,4000]},
                    {id:"2222222222222222",title:"Second",app:"paint",hidden:false,group:"",groupVisible:false,bounds:[4000,4000,8000,8000]}]});
            worker.stdout.streamFinished(); worker.running=false; worker.exited(0,0);
            tryCompare(bridge,"running",false);
            verify(!!widget.snapshot);
            const a={}, b={};
            const point=Qt.point(20,20), moved=Qt.point(60,60);
            widget.startDrag("window","1111111111111111",point,a);
            verify(widget.ownsDrag(a));
            widget.startDrag("window","2222222222222222",point,b);
            compare(widget.dragTarget,"1111111111111111");
            widget.updateDrag(moved,b);
            verify(!widget.dragging);
            widget.clearDrag(b);
            widget.finishDrag(moved,b);
            verify(widget.ownsDrag(a));
            compare(widget.pendingOperation,"");
            widget.updateDrag(moved,a);
            verify(widget.dragging);
            widget.clearDrag(a);
            widget.startDrag("window","2222222222222222",point,b);
            widget.finishDrag(moved,a);
            widget.clearDrag(a);
            verify(widget.ownsDrag(b));
            compare(widget.dragTarget,"2222222222222222");
            widget.clearDrag();
            compare(widget.dragOwner,null);
            compare(widget.dragTarget,"");
        }
        function test_overview_move_requires_destination_and_clears_drag_on_refresh() {
            create(overviewComponent);
            widget.pendingOperation="move-window";
            widget.pendingDestination=0;
            verify(!child("overviewConfirm").enabled);
            widget.pendingDestination=2;
            verify(child("overviewConfirm").enabled);
            widget.dragTarget="0123456789abcdef";
            widget.dragging=true;
            verify(!widget.acceptInventory({ok:false,error:"busy"}));
            compare(widget.pendingDestination,0);
            compare(widget.dragTarget,"");
        }

        function test_workspace_overview_invalid_inventory_clears_pending() {
            create(overviewComponent);
            const empty={ok:true,epoch:"0123456789abcdef",active:2,selected:2,page:0,total:0,
                workspaces:Array.from({length:9},(_,i)=>({number:i+1,windows:0,hidden:0,groups:0})),windows:[],profiles:[]};
            verify(widget.acceptInventory(empty));
            widget.pendingOperation="workspace";
            verify(!widget.acceptInventory(Object.assign({},empty,{active:10})));
            compare(widget.snapshot,null);
            compare(widget.pendingOperation,"");
            verify(!child("overviewConfirm").visible);
        }
        function test_inventory_rejects_wrong_page_and_implicit_workspace() {
            create(overviewComponent);
            const spaces=Array.from({length:9},(_,i)=>({number:i+1,windows:i===2?16:0,hidden:0,groups:0}));
            const windows=Array.from({length:8},(_,i)=>({id:(i+1).toString(16).padStart(16,"0"),
                title:"Window",app:"app",hidden:false,group:"",groupVisible:false,bounds:null}));
            const reply={ok:true,epoch:"0123456789abcdef",active:3,selected:3,total:16,page:0,
                workspaces:spaces,profiles:[],windows:windows};
            widget.requestedPage=1;
            verify(!widget.acceptInventory(reply));
            compare(widget.snapshot,null);
            verify(widget.acceptInventory(Object.assign({},reply,{page:1})));
            verify(!widget.acceptInventory(Object.assign({},reply,{page:1,active:2})));
            compare(widget.snapshot,null);
            widget.requestedWorkspace=3;
            verify(widget.acceptInventory(Object.assign({},reply,{page:1,active:2})));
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
            create(overviewComponent,{width:row.width,height:row.height});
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
