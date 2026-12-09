// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 900
    height: 900
    EverydayTheme { id: sampleTheme }
    Component { id: profilesComponent; Shell.GroupProfileTool { theme: sampleTheme; width: 400; height: 620 } }
    TestCase {
        name: "GroupProfileTool"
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
        function test_invalid_intent_keeps_selection() {
            create(profilesComponent, {active:true});
            widget.entryIntent={serial:1,name:"../bad"};
            compare(widget.requestedProfile,null);
            compare(widget.consumedIntent,0);
        }
        function test_intent_during_read_discards_old_inventory_and_reloads() {
            create(profilesComponent,{active:true});
            const bridge=child("groupProfileReader");
            const worker=findChild(bridge,"bridgeWorker");
            verify(!!worker);
            verify(bridge.running);
            const serial=bridge.serial;
            widget.entryIntent={serial:1,name:"dev"};
            worker.stdout.text=JSON.stringify({ok:true,enabled:false,profiles:[]});
            worker.stdout.streamFinished(); worker.running=false; worker.exited(0,0);
            tryCompare(bridge,"serial",serial+1);
            compare(widget.profiles.length,0);
            compare(widget.selected,null);
            const legacy={name:"",status:"missing",workspace:0,members:[],save:[],launch:[],restore:[]};
            worker.stdout.text=JSON.stringify({ok:true,enabled:true,profiles:[legacy,Object.assign({},legacy,{name:"dev"})]});
            worker.stdout.streamFinished(); worker.running=false; worker.exited(0,0);
            tryCompare(bridge,"running",false);
            compare(widget.selected.name,"dev");
        }
        function finish(bridge, reply) {
            const worker=findChild(bridge,"bridgeWorker");
            verify(!!worker);
            worker.stdout.text=JSON.stringify(reply);
            worker.stdout.streamFinished(); worker.running=false; worker.exited(0,0);
            tryCompare(bridge,"running",false);
        }
        function test_handoff_during_failed_control_reloads_new_profile() {
            create(profilesComponent,{active:true});
            const reader=child("groupProfileReader");
            const controller=child("groupProfileController");
            const legacy={name:"",status:"missing",workspace:0,members:[],save:[],launch:[],restore:[],revision:"missing"};
            finish(reader,{ok:true,enabled:true,profiles:[legacy,Object.assign({},legacy,{name:"dev"})]});
            widget.live={ok:true,profile:"",workspace:1,target:"0123456789abcdef",summary:"one / two",count:2,
                revision:"missing",canLaunch:false,epoch:"1122334455667788"};
            widget.chooseOperation("save");
            widget.executeControl();
            verify(controller.running);
            widget.entryIntent={serial:1,name:"dev"};
            finish(controller,{ok:false,error:"busy"});
            verify(reader.running);
            compare(widget.selected,null);
        }
        function test_intent_invalidates_selection_until_fresh_inventory() {
            create(profilesComponent);
            const legacy={name:"",status:"missing",workspace:0,members:[],save:[],launch:[],restore:[]};
            const dev=Object.assign({},legacy,{name:"dev"});
            verify(widget.acceptReply({ok:true,enabled:true,profiles:[legacy,dev]}));
            verify(widget.requestProfile("dev"));
            compare(widget.selected,null);
            verify(widget.acceptReply({ok:true,enabled:true,profiles:[legacy,dev]}));
            compare(widget.selected.name,"dev");
        }
        function test_profile_handoff_does_not_fall_back_to_default() {
            create(profilesComponent);
            const legacy={name:"",status:"missing",workspace:0,members:[],save:[],launch:[],restore:[]};
            const creative=Object.assign({},legacy,{name:"creative"});
            verify(widget.requestProfile("creative"));
            compare(widget.selectedIndex,-1);
            verify(widget.acceptReply({ok:true,enabled:true,profiles:[legacy,creative]}));
            compare(widget.selected.name,"creative");
            verify(widget.acceptReply({ok:true,enabled:true,profiles:[legacy]}));
            compare(widget.selectedIndex,-1);
            verify(widget.requestProfile("deleted"));
            verify(widget.acceptReply({ok:true,enabled:true,profiles:[legacy,creative]}));
            compare(widget.selectedIndex,-1);
            compare(widget.selected,null);
            verify(!widget.requestProfile("../bad"));
        }

        function test_profile_route_never_substitutes_missing_slot() {
            create(profilesComponent);
            const legacy={name:"",status:"missing",workspace:0,members:[],save:[],launch:[],restore:[]};
            const dev=Object.assign({},legacy,{name:"dev"});
            widget.requestedProfile="dev";
            verify(widget.acceptReply({ok:true,enabled:true,profiles:[legacy]}));
            compare(widget.selectedIndex,-1);
            compare(widget.selected,null);
            verify(widget.acceptReply({ok:true,enabled:true,profiles:[legacy,dev]}));
            compare(widget.selectedName,"dev");
            verify(widget.acceptReply({ok:true,enabled:true,profiles:[legacy]}));
            compare(widget.selected,null);
        }

        function test_group_control_requires_live_confirmation_and_clears_on_selection() {
            create(profilesComponent);
            const legacy={name:"",status:"missing",workspace:0,members:[],save:[],launch:[],restore:[],revision:"missing"};
            const creative={name:"creative",status:"missing",workspace:0,members:[],save:[],launch:[],restore:[],revision:"missing"};
            verify(widget.acceptReply({ok:true,enabled:true,profiles:[legacy,creative]}));
            widget.live={ok:true,profile:"",workspace:1,target:"0123456789abcdef",summary:"one / two",count:2,revision:"missing",canLaunch:false,epoch:"1122334455667788"};
            widget.pendingOperation="save";
            widget.selectedName="creative";
            compare(widget.live,null);
            compare(widget.pendingOperation,"");
            verify(!child("groupControlConfirm").visible);
        }

        function test_group_profile_inventory_preserves_selection_and_rejects_bad_refresh() {
            create(profilesComponent);
            const legacy={name:"",status:"missing",workspace:0,members:[],save:["Super+S"],launch:[],restore:[]};
            const creative={name:"creative",status:"saved",workspace:3,members:[
                {appId:"one",bounds:[0,0,5000,10000],allowed:true},
                {appId:"two",bounds:[5000,0,10000,10000],allowed:false}
            ],save:["Super+F1"],launch:["Super+F2"],restore:["Super+F3"]};
            verify(widget.acceptReply({ok:true,enabled:true,profiles:[legacy,creative]}));
            widget.selectedName="creative";
            compare(widget.selectedIndex,1);
            verify(widget.acceptReply({ok:true,enabled:true,profiles:[legacy,creative]}));
            compare(widget.selected.name,"creative");
            compare(child("groupProfileWorkspace").text,"작업 공간 3 · 앱 2개");
            verify(!widget.acceptReply({ok:true,enabled:true,profiles:[creative]}));
            compare(widget.profiles.length,0);
            verify(!widget.ready);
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
            create(profilesComponent,{width:row.width,height:row.height});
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
