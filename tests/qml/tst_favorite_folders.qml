// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 360
    height: 760
    EverydayTheme { id: sampleTheme }
    QtObject {
        id: store
        property var favoriteFolders: []
        property bool settingsLoaded: true
        property bool settingsWritable: true
        property bool savingSettings: false
        property var pending: null
        signal optionsSaved(var snapshot)
        signal optionsSaveFailed()
        function setOptions(values) {
            if (!settingsWritable || savingSettings) return false;
            pending = values.favoriteFolders;
            savingSettings = true;
            return true;
        }
        function finish(ok) {
            savingSettings = false;
            if (ok) {
                favoriteFolders = pending;
                optionsSaved({favoriteFolders: favoriteFolders});
            } else optionsSaveFailed();
            pending = null;
        }
    }
    Component {
        id: component
        Shell.FavoriteFoldersCard { theme: sampleTheme; settings: store; width: 300 }
    }
    TestCase {
        name: "FavoriteFolders"
        when: windowShown
        property var card
        property var worker
        property var request
        property string opened
        function init() {
            failOnWarning(/.*/);
            store.favoriteFolders = [];
            store.pending = null;
            store.savingSettings = false;
            store.settingsWritable = true;
            opened = "";
            card = createTemporaryObject(component, root);
            verify(card !== null);
            card.openUri = uri => { opened = uri; return true; };
            request = findChild(card, "favoriteFoldersRequest");
            worker = findChild(request, "bridgeWorker");
            card.requested = true;
        }
        function reply(payload) {
            worker.stdout.text = JSON.stringify(payload);
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            tryCompare(request, "running", false);
        }
        function test_add_save_failure_retry_and_remove() {
            const input = findChild(card, "favoriteFolderPath");
            const add = findChild(card, "favoriteFolderAdd");
            tryVerify(() => add.width >= 48 && add.height >= 48);
            input.text = "/home/user/작업";
            input.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(worker.command.slice(-2), ["validate", "/home/user/작업"]);
            reply({ok:true,value:{path:"/home/user/작업"}});
            verify(store.savingSettings);
            compare(card.folders.length, 0);
            store.finish(false);
            compare(card.folders.length, 0);
            compare(input.text, "/home/user/작업");
            verify(card.message.includes("이전"));
            add.clicked();
            reply({ok:true,value:{path:"/home/user/작업"}});
            store.finish(true);
            compare(card.folders, ["/home/user/작업"]);
            compare(input.text, "");
            const remove = findChild(card, "favoriteFolderRemove_0");
            verify(remove !== null);
            tryVerify(() => remove.width >= 48 && remove.height >= 48);
            remove.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(card.folders.length, 1);
            store.finish(true);
            compare(card.folders.length, 0);
        }
        function test_reorder_commits_only_after_save_and_rejects_stale_order() {
            const a="/home/Work", b="/home/work", c="/home/작업 #";
            store.favoriteFolders=[a,b,c];
            const up=findChild(card,"favoriteFolderUp_1");
            tryVerify(()=>up && up.enabled && up.width>=48 && up.height>=48);
            verify(!findChild(card,"favoriteFolderUp_0").enabled);
            verify(!findChild(card,"favoriteFolderDown_2").enabled);
            const input=findChild(card,"favoriteFolderPath");
            input.text="/home/다음 작업";
            up.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(store.pending,[b,a,c]);
            compare(card.folders,[a,b,c]);
            verify(!card.move(c,-1,[a,b,c]));
            store.finish(false);
            compare(card.folders,[a,b,c]);
            compare(input.text,"/home/다음 작업");
            verify(card.message.includes("이전"));
            tryVerify(()=>findChild(card,"favoriteFolderOpen_1").activeFocus);
            verify(!card.move(b,-1,[b,a,c]));
            const again=findChild(card,"favoriteFolderUp_1");
            again.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            store.finish(true);
            compare(card.folders,[b,a,c]);
            tryVerify(()=>findChild(card,"favoriteFolderOpen_0").activeFocus);
            compare(card.message,"즐겨찾기 순서를 저장했습니다.");
            verify(!request.running);
            compare(input.text,"/home/다음 작업");
            card.chooseSearch(b);
            verify(!card.move(a,-1,[b,a,c]));
            card.closeSearch();
            verify(card.move(b,1,[b,a,c]));
            store.finish(true);
            compare(card.folders,[a,b,c]);
        }
        function test_external_folder_add_preserves_manual_draft_and_reports_failure() {
            const input = findChild(card,"favoriteFolderPath");
            input.text = "/home/user/다음 프로젝트";
            verify(card.addPath("/home/user/현재 프로젝트"));
            compare(worker.command.slice(-2),["validate","/home/user/현재 프로젝트"]);
            reply({ok:true,value:{path:"/home/user/현재 프로젝트"}});
            verify(store.savingSettings);
            store.finish(false);
            compare(input.text,"/home/user/다음 프로젝트");
            compare(card.folders.length,0);
            verify(card.addPath("/home/user/현재 프로젝트"));
            reply({ok:true,value:{path:"/home/user/현재 프로젝트"}});
            store.finish(true);
            compare(card.folders,["/home/user/현재 프로젝트"]);
            compare(input.text,"/home/user/다음 프로젝트");
            verify(!card.addPath("/home/user/현재 프로젝트"));
            verify(!request.running);
        }
        function test_open_only_matches_selected_path_and_drops_closed_reply() {
            store.favoriteFolders = ["/home/user/Work #"];
            card.select("/not-saved");
            verify(!request.running);
            card.select(store.favoriteFolders[0]);
            compare(worker.command.slice(-2), ["resolve", "/home/user/Work #"]);
            reply({ok:true,value:{uri:"file:///home/user/other"}});
            compare(opened, "");
            card.select(store.favoriteFolders[0]);
            reply({ok:true,value:{uri:"file:///home/user/Work%20%23"}});
            compare(opened, "file:///home/user/Work%20%23");
            opened = "";
            card.select(store.favoriteFolders[0]);
            card.requested = false;
            card.requested = true;
            reply({ok:true,value:{uri:"file:///home/user/Work%20%23"}});
            compare(opened, "");
            compare(card.folders.length, 1);
        }
        function test_scoped_search_keyboard_open_copy_and_stale_replies() {
            store.favoriteFolders = ["/home/user/Work", "/home/user/Other"];
            const choose = findChild(card, "favoriteFolderSearch_0");
            tryVerify(() => choose.width >= 48 && choose.height >= 48);
            choose.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            const field = findChild(card, "favoriteSearchField");
            tryCompare(field, "activeFocus", true);
            field.text = "model";
            keyClick(Qt.Key_Return);
            compare(worker.command.slice(-3), ["search", store.favoriteFolders[0], "model"]);
            const hit = {path:"/home/user/Work/Assets/model.blend",kind:"file"};
            reply({ok:true,value:{rows:[hit],limited:true,skipped:1}});
            compare(card.searchRows.length, 1);
            verify(card.searchMessage.includes("한도"));
            const open = findChild(card, "favoriteSearchOpen_0");
            const copy = findChild(card, "favoriteSearchCopy_0");
            tryVerify(() => open.width >= 48 && open.height >= 48 && copy.width >= 48 && copy.height >= 48);
            let copied = "";
            card.copyText = text => { copied = text; };
            copy.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(copied, hit.path);
            open.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(worker.command.slice(-4), ["resolve-result", store.favoriteFolders[0], hit.path, "file"]);
            reply({ok:true,value:{uri:"file:///home/user/Other"}});
            compare(opened,"");
            verify(card.openSearchResult(hit.path,hit.kind));
            reply({ok:true,value:{uri:"file:///home/user/Work/Assets"}});
            compare(opened,"file:///home/user/Work/Assets");
            opened = "";
            verify(card.openSearchResult(hit.path,hit.kind));
            field.text = "different";
            reply({ok:true,value:{uri:"file:///home/user/Work/Assets"}});
            compare(opened,"");
            compare(card.searchRows.length,0);
            verify(card.submitSearch());
            field.text = "model";
            field.text = "different";
            reply({ok:true,value:{rows:[hit],limited:false,skipped:0}});
            compare(card.searchRows.length,0);
            verify(card.submitSearch());
            reply({ok:true,value:{rows:[{path:"/home/user/Other/file",kind:"file"}],limited:false,skipped:0}});
            compare(card.searchRows.length,0);
            verify(card.submitSearch());
            store.favoriteFolders = ["/home/user/Other"];
            reply({ok:true,value:{rows:[hit],limited:false,skipped:0}});
            compare(card.searchFolder,"");
            compare(card.searchRows.length,0);
            verify(!card.openSearchResult(hit.path,hit.kind));
            compare(store.pending,null);
            const other = findChild(card, "favoriteFolderSearch_0");
            other.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryCompare(field,"activeFocus",true);
            const close = findChild(card,"favoriteSearchClose");
            close.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryCompare(other,"activeFocus",true);
            compare(card.searchFolder,"");
        }
        function test_scoped_preview_keyboard_and_stale_responses() {
            store.favoriteFolders = ["/home/user/Work"];
            card.chooseSearch(store.favoriteFolders[0]);
            const field = findChild(card,"favoriteSearchField");
            field.text = "notes";
            verify(card.submitSearch());
            const first = {path:"/home/user/Work/notes.md",kind:"file"};
            const second = {path:"/home/user/Work/notes.png",kind:"file"};
            reply({ok:true,value:{rows:[first,second],limited:false,skipped:0}});
            const button = findChild(card,"favoriteSearchPreview_0");
            tryVerify(() => button.visible && button.enabled && button.width >= 48 && button.height >= 48);
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(worker.command.slice(-3),["preview-result",store.favoriteFolders[0],first.path]);
            reply({ok:true,value:{path:first.path,kind:"text",text:"<b>literal</b>",truncated:false}});
            compare(card.previewValue.text,"<b>literal</b>");
            compare(findChild(card,"favoriteSearchPreviewText_0").text,"<b>literal</b>");
            compare(opened,"");
            verify(card.togglePreview(second.path));
            reply({ok:true,value:{path:first.path,kind:"text",text:"wrong",truncated:false}});
            compare(card.previewValue,null);
            verify(card.previewError.length>0);
            verify(card.togglePreview(first.path));
            verify(card.togglePreview(first.path));
            reply({ok:true,value:{path:first.path,kind:"text",text:"late",truncated:false}});
            compare(card.previewValue,null);
            compare(card.previewPath,"");
            verify(card.togglePreview(first.path));
            field.text="other";
            reply({ok:true,value:{path:first.path,kind:"text",text:"late",truncated:false}});
            compare(card.previewValue,null);
            compare(card.previewPath,"");
        }

        function test_all_search_routes_each_result_and_invalidates_on_folder_change() {
            const a="/home/user/A", b="/home/user/B";
            store.favoriteFolders=[a,b];
            const choose=findChild(card,"favoriteSearchAll");
            tryVerify(()=>choose.enabled && choose.width>=48 && choose.height>=48);
            choose.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            const field=findChild(card,"favoriteSearchField");
            tryCompare(field,"activeFocus",true);
            field.text="model";
            keyClick(Qt.Key_Return);
            compare(worker.command.slice(-4),["search-all","model",a,b]);
            const hit={path:b+"/Assets/model.blend",kind:"file",root:b};
            reply({ok:true,value:{rows:[hit],limited:true,skipped:0,failedRoots:1}});
            compare(card.searchRows.length,1);
            verify(card.searchMessage.includes("접근하지 못한"));
            verify(card.openSearchResult(hit.path,hit.kind));
            compare(worker.command.slice(-4),["resolve-result",b,hit.path,"file"]);
            reply({ok:true,value:{uri:"file:///home/user/B/Assets"}});
            compare(opened,"file:///home/user/B/Assets");
            opened="";
            verify(card.openSearchResult(hit.path,hit.kind));
            store.favoriteFolders=[a];
            reply({ok:true,value:{uri:"file:///home/user/B/Assets"}});
            compare(opened,"");
            compare(card.searchRows.length,0);
            verify(!card.searchAll);
            verify(!card.openSearchResult(hit.path,hit.kind));
            card.chooseAllSearch();
            field.text="model";
            verify(card.submitSearch());
            reply({ok:true,value:{rows:[hit],limited:false,skipped:0,failedRoots:0}});
            compare(card.searchRows.length,0);
            verify(card.submitSearch());
            card.closeSearch(true);
            reply({ok:true,value:{rows:[{path:a+"/model.blend",kind:"file",root:a}],limited:false,skipped:0,failedRoots:0}});
            compare(card.searchRows.length,0);
        }
        function test_invalid_path_and_closed_add_do_not_write() {
            const input = findChild(card, "favoriteFolderPath");
            input.text = "file:///home/user";
            card.add();
            verify(!request.running);
            input.text = "/home/user";
            card.add();
            verify(request.running);
            card.requested = false;
            reply({ok:true,value:{path:"/home/user"}});
            verify(!store.savingSettings);
            compare(store.favoriteFolders.length, 0);
            compare(input.text, "");
        }
    }
}
