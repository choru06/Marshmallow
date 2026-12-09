// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 420; height: 340
    Shell.Config { id: config }
    Component { id: stateFactory; Shell.ImeState {} }
    Component { id: viewFactory; Shell.ImeCandidateList { width: 300; height: 180; theme: config; ownerOutput: "DP-1" } }
    TestCase {
        name: "ImeCandidateView"
        when: windowShown
        property var ime: null
        property var view: null
        property var worker: null
        function init() {
            ime = createTemporaryObject(stateFactory,root);
            verify(ime);
            worker = findChild(ime,"imeWorker");
            ime.setEnabled(true);
            ime.accept({ready:true});
            view = createTemporaryObject(viewFactory,root,{ime:ime});
            verify(view);
        }
        function publish(rev,cursor,prefix) {
            const candidates = [];
            for(let i=0;i<12;++i) candidates.push({index:i,label:String(i+1),text:prefix+String(i)});
            ime.accept({state:{revision:rev,labelRevision:0,label:"",aux:"",preedit:"",
                auxVisible:false,preeditVisible:false,lookup:true,rows:candidates,
                previous:true,following:true,cursor:cursor,rect:[10,10,1,20]}});
        }
        function test_cursor_keeps_rows_and_scrolls_to_actual_candidate() {
            publish(4,0,"한");
            const first = findChild(view,"imeCandidate_0");
            verify(first);
            const target = findChild(view,"imeCandidate_10");
            verify(target);
            publish(4,10,"한");
            compare(findChild(view,"imeCandidate_0"),first);
            compare(findChild(view,"imeCandidate_10"),target);
            tryVerify(() => view.contentY > 0);
            const y=target.mapToItem(view,0,0).y;
            verify(y>=-1 && y+target.height<=view.height+1);
            verify(findChild(target,"imeCursorSeal").visible);
            verify(target.Accessible.name.includes("현재 후보"));
            verify(!findChild(first,"imeCursorSeal").visible);
            mouseClick(target,target.width/2,target.height/2);
            compare(worker.writes.length,1);
            compare(JSON.parse(worker.writes[0]),{action:"select",index:10,revision:4});
            verify(!target.enabled);
        }
        function test_held_page_action_cannot_cross_output_or_revision() {
            publish(5,11,"글");
            const next=findChild(view,"imeNext");
            verify(next);
            tryVerify(() => view.contentHeight > view.height && !view.followPending);
            view.contentY=Math.max(0,view.contentHeight-view.height);
            wait(50);
            mousePress(next,next.width/2,next.height/2);
            verify(next.pressed);
            view.ownerOutput="DP-2";
            view.ownerOutput="DP-1";
            mouseRelease(next,next.width/2,next.height/2);
            compare(worker.writes.length,0);
            mouseClick(next,next.width/2,next.height/2);
            compare(worker.writes.length,1);
        }
    }
}
