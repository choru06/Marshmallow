// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 360
    height: 760
    EverydayTheme { id: sampleTheme }
    Component {
        id: component
        Shell.RecentFilesCard { theme: sampleTheme; width: 300 }
    }
    TestCase {
        name: "RecentFiles"
        when: windowShown
        property var card
        property var request
        property var worker
        property string opened
        property string copied
        readonly property string key: "a".repeat(64)
        function init() {
            failOnWarning(/.*/);
            opened = "";
            copied = "";
            card = createTemporaryObject(component, root);
            verify(card !== null);
            card.openUri = uri => { opened = uri; return true; };
            card.copyText = text => { copied = text; };
            request = findChild(card, "recentFilesRequest");
            worker = findChild(request, "bridgeWorker");
        }
        function reply(payload) {
            worker.stdout.text = JSON.stringify(payload);
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
        }
        function row(canOpen) {
            return {id: key, name: "한글.blend", folder: "/home/user/Documents", canOpen: canOpen};
        }
        function test_favorite_folder_action_uses_visible_literal_path_only() {
            let chosen = [];
            card.favoriteReady = true;
            card.addFavoriteFolder = path => { chosen = chosen.concat([path]); return true; };
            card.requested = true;
            const first = {id:key,name:"model.blend",folder:"/home/user/작업 #%",canOpen:true};
            const second = {id:"b".repeat(64),name:"script.sh",folder:"/home/user/다른 작업",canOpen:false};
            reply({ok:true,value:{rows:[first,second]}});
            tryCompare(card,"busy",false);
            const button = findChild(card,"recentFavoriteFolder_" + key);
            verify(!!button);
            tryVerify(() => button.visible && button.enabled && button.width >= 48 && button.height >= 48);
            const serial = request.serial;
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(chosen,[first.folder]);
            compare(request.serial,serial);
            compare(opened,"");
            compare(copied,"");
            card.favoriteFolders = [first.folder];
            tryCompare(button,"enabled",false);
            compare(button.text,"등록됨");
            verify(!card.favoriteRecord(key,first.folder));
            verify(!card.favoriteRecord(second.id,first.folder));
            findChild(card,"recentFilesSearch").text = "model";
            verify(!card.favoriteRecord(second.id,second.folder));
            findChild(card,"recentFilesSearch").text = "";
            verify(card.favoriteRecord(second.id,second.folder));
            compare(chosen,[first.folder,second.folder]);
            card.requested = false;
            verify(!card.favoriteRecord(second.id,second.folder));
        }
        function test_explicit_read_and_file_open() {
            verify(!request.running);
            card.requested = true;
            verify(request.running);
            compare(worker.command.slice(-1), ["list"]);
            reply({ok:true,value:{rows:[row(true)]}});
            tryCompare(card, "busy", false);
            compare(card.recentRows.length, 1);
            const button = findChild(card, "recentOpen_" + key);
            verify(button !== null);
            tryVerify(() => button.width >= 48 && button.height >= 48);
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(worker.command.slice(-3), ["resolve", key, "file"]);
            reply({ok:true,value:{uri:"file:///home/user/Documents/test.blend"}});
            tryCompare(card, "busy", false);
            compare(opened, "");
            verify(card.select(key,"file"));
            const expected = "file:///home/user/Documents/%ED%95%9C%EA%B8%80.blend";
            reply({ok:true,value:{uri:expected}});
            tryCompare(card, "busy", false);
            compare(opened, expected);
            card.requested = false;
            compare(card.recentRows.length, 0);
        }
        function test_resolved_open_does_not_outlive_a_withdrawn_visible_target() {
            card.requested = true;
            reply({ok:true,value:{rows:[row(true)]}});
            tryCompare(card,"busy",false);
            const search = findChild(card,"recentFilesSearch");
            const button = findChild(card,"recentOpen_" + key);
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(card.busy);
            search.text = "no match";
            compare(card.openIntent,null);
            search.text = "";
            reply({ok:true,value:{uri:"file:///home/user/Documents/test.blend"}});
            tryCompare(card,"busy",false);
            compare(opened,"");
            const copy = card.targetIntent(key,"path");
            card.recentRows = [{id:key,name:"changed.blend",folder:"/home/user/Documents",canOpen:true}];
            card.copyRecord(key,"path",copy);
            compare(copied,"");
            card.copyRecord(key,"path");
            compare(copied,"/home/user/Documents/changed.blend");
            card.select(key,"file");
            verify(card.busy);
            card.visible = false;
            compare(card.openIntent,null);
            card.visible = true;
            reply({ok:true,value:{uri:"file:///home/user/Documents/changed.blend"}});
            tryCompare(card,"busy",false);
            compare(opened,"");
            card.select(key,"file");
            reply({ok:true,value:{uri:"file:///home/user/Documents/changed.blend"}});
            tryCompare(card,"busy",false);
            compare(opened,"file:///home/user/Documents/changed.blend");
        }
        function test_close_discards_late_reply_and_reopen_reads_again() {
            card.requested = true;
            card.requested = false;
            card.requested = true;
            const stale = request.serial;
            reply({ok:true,value:{rows:[row(true)]}});
            // The stale reply is dropped and a fresh read replaces it; the old
            // request is still active until its reply is processed, so wait
            // for the new request rather than for running alone.
            tryVerify(() => request.serial === stale + 1);
            verify(request.running);
            verify(card.busy);
            compare(worker.command.slice(-1), ["list"]);
            compare(card.recentRows.length, 0);
            reply({ok:true,value:{rows:[row(false)]}});
            tryCompare(card, "busy", false);
            compare(card.recentRows.length, 1);
            card.select(key, "file");
            verify(!card.busy);
            card.select(key, "folder");
            verify(card.busy);
            card.requested = false;
            reply({ok:true,value:{uri:"file:///home/user/Documents"}});
            tryCompare(card, "busy", false);
            compare(opened, "");
            compare(card.recentRows.length, 0);
        }
        function test_search_matches_name_and_folder_without_reading_again() {
            card.requested = true;
            const second = {id: "b".repeat(64), name: "Texture.PNG", folder: "/home/user/작업", canOpen: false};
            const third = {id: "c".repeat(64), name: "Cafe\u0301.blend", folder: "/home/user/Archive", canOpen: true};
            reply({ok:true,value:{rows:[row(true),second,third]}});
            tryCompare(card, "busy", false);
            const serial = request.serial;
            const search = findChild(card, "recentFilesSearch");
            const result = findChild(card, "recentFilesSearchResult");
            search.forceActiveFocus(Qt.TabFocusReason);
            search.text = "ＢＬＥＮＤ Documents";
            compare(card.shownRows.map(item => item.id), [key]);
            compare(result.text, "검색 결과 1개");
            search.text = "작업 png";
            compare(card.shownRows.map(item => item.id), [second.id]);
            verify(findChild(card, "recentOpen_" + second.id).visible === false);
            card.select(key, "file");
            compare(request.serial, serial, "hidden result cannot be opened");
            keyClick(Qt.Key_Down);
            const folder = findChild(card, "recentFolder_" + second.id);
            tryCompare(folder, "activeFocus", true);
            keyClick(Qt.Key_Return);
            compare(worker.command.slice(-3), ["resolve", second.id, "folder"]);
            reply({ok:true,value:{uri:"file:///home/user/%EC%9E%91%EC%97%85"}});
            tryCompare(card, "busy", false);
            compare(opened, "file:///home/user/%EC%9E%91%EC%97%85");
            search.forceActiveFocus(Qt.TabFocusReason);
            search.text = "CAFÉ";
            compare(card.shownRows.map(item => item.id), [third.id]);
            search.text = "없는 파일";
            compare(card.shownRows.length, 0);
            compare(result.text, "일치하는 파일이 없습니다.");
            keyClick(Qt.Key_Escape);
            compare(search.text, "");
            compare(card.shownRows.length, 3);
            compare(request.serial, serial + 1, "only the explicit folder open used the helper");
        }
        function test_search_survives_refresh_but_is_cleared_when_closed() {
            card.requested = true;
            reply({ok:true,value:{rows:[row(true)]}});
            tryCompare(card, "busy", false);
            const search = findChild(card, "recentFilesSearch");
            const clear = findChild(card, "recentFilesSearchClear");
            search.text = "blend";
            verify(clear.visible);
            tryVerify(() => clear.width >= 48 && clear.height >= 48);
            card.refresh();
            compare(search.text, "blend");
            reply({ok:true,value:{rows:[row(true)]}});
            tryCompare(card, "busy", false);
            compare(card.shownRows.length, 1);
            clear.clicked();
            compare(search.text, "");
            tryCompare(search, "activeFocus", true);
            search.text = "한글";
            card.requested = false;
            compare(search.text, "");
            compare(card.shownRows.length, 0);
            card.requested = true;
            compare(search.text, "");
            reply({ok:true,value:{rows:[row(true)]}});
            tryCompare(card, "busy", false);
            compare(card.shownRows.length, 1);
        }
        function test_folder_filter_sort_and_refresh_preserve_provider_identity() {
            card.requested = true;
            const first = {id: key, name: "Zulu.blend", folder: "/home/user/Work", canOpen: true};
            const second = {id: "b".repeat(64), name: "alpha.txt", folder: "/home/user/work", canOpen: false};
            const third = {id: "c".repeat(64), name: "Cafe\u0301.blend", folder: "/home/user/Work", canOpen: true};
            reply({ok:true,value:{rows:[first,second,third]}});
            tryCompare(card, "busy", false);
            const serial = request.serial;
            const folder = findChild(card, "recentFilesFolderFilter");
            const sort = findChild(card, "recentFilesSort");
            tryVerify(() => folder.width >= 48 && folder.height >= 48 && sort.width >= 48 && sort.height >= 48);
            folder.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(card, "selectedFolder", first.folder);
            compare(card.shownRows.map(item => item.id), [first.id,third.id]);
            sort.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(card, "sortMode", "name");
            compare(card.shownRows.map(item => item.id), [third.id,first.id]);
            const search = findChild(card, "recentFilesSearch");
            search.text = "CAFÉ";
            compare(card.shownRows.map(item => item.id), [third.id]);
            card.select(second.id, "folder");
            compare(request.serial, serial);
            search.text = "";
            card.refresh();
            compare(card.selectedFolder, first.folder);
            reply({ok:true,value:{rows:[second]}});
            tryCompare(card, "busy", false);
            compare(card.selectedFolder, first.folder);
            compare(card.sortMode, "name");
            compare(card.shownRows.length, 0);
            compare(folder.currentValue, first.folder);
            folder.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Up);
            tryCompare(card, "selectedFolder", "");
            compare(card.shownRows.map(item => item.id), [second.id]);
            card.select(second.id, "file");
            verify(!card.busy);
            card.select(second.id, "folder");
            compare(worker.command.slice(-3), ["resolve", second.id, "folder"]);
            reply({ok:true,value:{uri:"file:///home/user/work"}});
            tryCompare(card, "busy", false);
            compare(opened, "file:///home/user/work");
            card.requested = false;
            compare(card.selectedFolder, "");
            compare(card.sortMode, "recent");
            compare(card.shownRows.length, 0);
            card.requested = true;
            reply({ok:true,value:{rows:[first,second,third]}});
            tryCompare(card, "busy", false);
            compare(card.shownRows.map(item => item.id), [first.id,second.id,third.id]);
        }
        function test_copy_visible_snapshot_without_open_or_provider_request() {
            card.requested = true;
            const first = {id: key, name: "한글 #100%.blend", folder: "/home/user/Work", canOpen: true};
            const second = {id: "b".repeat(64), name: "script.sh", folder: "/", canOpen: false};
            reply({ok:true,value:{rows:[first,second]}});
            tryCompare(card, "busy", false);
            const serial = request.serial;
            const name = findChild(card, "recentCopyName_" + key);
            const path = findChild(card, "recentCopyPath_" + key);
            tryVerify(() => name.width >= 48 && name.height >= 48 && path.width >= 48 && path.height >= 48);
            name.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(copied, first.name);
            path.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(copied, first.folder + "/" + first.name);
            const script = findChild(card, "recentCopyPath_" + second.id);
            script.clicked();
            compare(copied, "/script.sh");
            const search = findChild(card, "recentFilesSearch");
            search.text = "blend";
            card.copyRecord(second.id, "path");
            compare(copied, "/script.sh");
            card.copyRecord(key, "uri");
            compare(copied, "/script.sh");
            compare(opened, "");
            compare(request.serial, serial);
            card.refresh();
            card.copyRecord(key, "path");
            compare(copied, "/script.sh");
            reply({ok:true,value:{rows:[first]}});
            tryCompare(card, "busy", false);
            card.requested = false;
            card.copyRecord(key, "path");
            compare(copied, "/script.sh");
        }
        function test_extension_filter_composes_and_preserves_selection() {
            card.requested = true;
            const first = {id: key, name: "Model.BLEND", folder: "/home/user/Work", canOpen: true};
            const second = {id: "b".repeat(64), name: "texture.png", folder: "/home/user/Work", canOpen: true};
            const third = {id: "c".repeat(64), name: ".env", folder: "/home/user/Other", canOpen: false};
            reply({ok:true,value:{rows:[first,second,third]}});
            tryCompare(card, "busy", false);
            const serial = request.serial;
            const choice = findChild(card, "recentFilesExtensionFilter");
            tryVerify(() => choice.width >= 48 && choice.height >= 48);
            choice.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(card, "selectedExtension", ".blend");
            compare(card.shownRows.map(item => item.id), [first.id]);
            const search = findChild(card, "recentFilesSearch");
            search.text = "work model";
            compare(card.shownRows.map(item => item.id), [first.id]);
            search.text = "";
            card.copyRecord(second.id, "path");
            card.select(second.id, "file");
            compare(copied, "");
            compare(request.serial, serial);
            card.refresh();
            reply({ok:true,value:{rows:[second,third]}});
            tryCompare(card, "busy", false);
            compare(card.selectedExtension, ".blend");
            compare(choice.currentValue, ".blend");
            compare(card.shownRows.length, 0);
            choice.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(card, "selectedExtension", ".png");
            compare(card.shownRows.map(item => item.id), [second.id]);
            keyClick(Qt.Key_Down);
            tryCompare(card, "selectedExtension", "none");
            compare(card.shownRows.map(item => item.id), [third.id]);
            card.select(third.id, "file");
            verify(!card.busy);
            card.copyRecord(third.id, "path");
            compare(copied, "/home/user/Other/.env");
            card.requested = false;
            compare(card.selectedExtension, "");
            compare(card.shownRows.length, 0);
        }
        function test_compact_view_expands_only_one_visible_record() {
            card.requested = true;
            const first = row(true);
            const second = {id: "b".repeat(64), name: "alpha.txt", folder: "/home/user/Work", canOpen: false};
            reply({ok:true,value:{rows:[first,second]}});
            tryCompare(card, "busy", false);
            const serial = request.serial;
            const toggle = findChild(card, "recentFilesViewToggle");
            const search = findChild(card, "recentFilesSearch");
            const firstDetails = findChild(card, "recentDetails_" + key);
            const secondDetails = findChild(card, "recentDetails_" + second.id);
            const firstFile = findChild(card, "recentOpen_" + key);
            const secondFile = findChild(card, "recentOpen_" + second.id);
            const firstCopy = findChild(card, "recentCopyPath_" + key);
            const secondCopy = findChild(card, "recentCopyPath_" + second.id);
            const secondFolder = findChild(card, "recentFolder_" + second.id);
            verify(!card.compact);
            verify(firstFile.visible);
            toggle.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryCompare(card, "compact", true);
            verify(!firstFile.visible && !firstCopy.visible && !secondCopy.visible);
            tryVerify(() => firstDetails.width >= 48 && firstDetails.height >= 48);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(firstDetails, "activeFocus", true);
            keyClick(Qt.Key_Return);
            compare(card.expandedId, key);
            verify(firstFile.visible && firstCopy.visible);
            verify(!secondCopy.visible);
            secondDetails.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(card.expandedId, second.id);
            verify(!firstFile.visible && !firstCopy.visible);
            verify(!secondFile.visible && secondFolder.visible && secondCopy.visible);
            secondCopy.clicked();
            compare(copied, "/home/user/Work/alpha.txt");
            compare(opened, "");
            compare(request.serial, serial);
            card.sortMode = "name";
            compare(card.expandedId, second.id);
            compare(card.shownRows[0].id, second.id);
            search.forceActiveFocus(Qt.TabFocusReason);
            search.text = "blend";
            compare(card.expandedId, "");
            search.text = "";
            compare(card.expandedId, "");
            card.toggleDetails(second.id);
            compare(card.expandedId, second.id);
            const retained = findChild(card, "recentDetails_" + second.id);
            card.refresh();
            compare(card.expandedId, second.id);
            verify(!retained.enabled);
            reply({ok:true,value:{rows:[first,second]}});
            tryCompare(card, "busy", false);
            verify(card.compact);
            compare(card.expandedId, second.id);
            compare(findChild(card, "recentDetails_" + second.id), retained);
            verify(retained.enabled);
            toggle.clicked();
            verify(!card.compact);
            verify(findChild(card, "recentOpen_" + key).visible);
            toggle.clicked();
            verify(card.compact);
            card.requested = false;
            verify(!card.compact);
            compare(card.expandedId, "");
        }
        function test_refresh_keeps_rows_until_validated_and_clears_on_failure() {
            card.requested = true;
            const first = row(true);
            const second = {id: "b".repeat(64), name: "alpha.txt", folder: "/home/user/Work", canOpen: true};
            reply({ok:true,value:{rows:[first,second]}});
            tryCompare(card, "busy", false);
            const button = findChild(card, "recentOpen_" + key);
            const secondButton = findChild(card, "recentOpen_" + second.id);
            verify(button && secondButton);
            card.sortMode = "name";
            compare(findChild(card, "recentOpen_" + key), button);
            compare(findChild(card, "recentOpen_" + second.id), secondButton);
            card.refresh();
            verify(card.busy);
            compare(card.shownRows.length, 2);
            verify(!button.enabled && !secondButton.enabled);
            const serial = request.serial;
            card.copyRecord(key, "path");
            card.select(key, "file");
            compare(copied, "");
            compare(request.serial, serial);
            const updated = Object.assign({}, first, {canOpen: false});
            reply({ok:true,value:{rows:[second,updated]}});
            tryCompare(card, "busy", false);
            compare(findChild(card, "recentOpen_" + key), button);
            compare(findChild(card, "recentOpen_" + second.id), secondButton);
            verify(!button.visible && secondButton.enabled);
            card.refresh();
            reply({ok:false,message:"읽기 실패"});
            tryCompare(card, "busy", false);
            compare(card.recentRows.length, 0);
            compare(card.expandedId, "");
            tryVerify(() => findChild(card, "recentOpen_" + key) === null);
            compare(card.message, "읽기 실패");
            card.copyRecord(key, "path");
            compare(copied, "");
        }
        function test_properties_explicit_request_and_identity_guard() {
            card.requested = true;
            const first = row(true);
            const second = {id: "b".repeat(64), name: "script.sh", folder: "/home/user/Work", canOpen: false};
            reply({ok:true,value:{rows:[first,second]}});
            tryCompare(card, "busy", false);
            const serial = request.serial;
            const button = findChild(card, "recentProperties_" + key);
            tryVerify(() => button.width >= 48 && button.height >= 48);
            compare(card.propertiesId, "");
            verify(card.fileProperties === null);
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(worker.command.slice(-2), ["properties", key]);
            reply({ok:true,value:{id:key,sizeBytes:"1537",modifiedMs:1700000000123}});
            tryCompare(card, "busy", false);
            const details = findChild(card, "recentPropertiesText_" + key);
            verify(details.visible);
            verify(details.text.includes("1,537 B"));
            verify(details.text.includes(Qt.formatDateTime(new Date(1700000000123), "yyyy-MM-dd hh:mm:ss")));
            compare(opened, "");
            compare(copied, "");
            compare(request.serial, serial + 1);
            card.inspect(second.id);
            compare(worker.command.slice(-2), ["properties", second.id]);
            reply({ok:true,value:{id:key,sizeBytes:"4",modifiedMs:0}});
            tryCompare(card, "busy", false);
            verify(card.fileProperties === null);
            compare(card.propertiesId, "");
            card.inspect(second.id);
            const search = findChild(card, "recentFilesSearch");
            search.text = "blend";
            search.text = "";
            reply({ok:true,value:{id:second.id,sizeBytes:"4",modifiedMs:0}});
            tryCompare(card, "busy", false);
            verify(card.fileProperties === null);
            compare(card.propertiesId, "");
            card.compact = true;
            card.inspect(second.id);
            verify(!card.busy);
            card.toggleDetails(second.id);
            card.inspect(second.id);
            reply({ok:true,value:{id:second.id,sizeBytes:"4",modifiedMs:0}});
            tryCompare(card, "busy", false);
            verify(findChild(card, "recentPropertiesText_" + second.id).visible);
            card.toggleDetails(second.id);
            verify(card.fileProperties === null);
            card.toggleDetails(second.id);
            card.inspect(second.id);
            card.requested = false;
            reply({ok:true,value:{id:second.id,sizeBytes:"4",modifiedMs:0}});
            tryCompare(card, "busy", false);
            verify(card.fileProperties === null);
            compare(card.propertiesId, "");
            compare(opened, "");
            compare(copied, "");
        }
        function test_metadata_sort_explicit_load_and_local_reordering() {
            card.requested = true;
            const first = row(true);
            const second = {id: "b".repeat(64), name: "alpha.txt", folder: "/home/user/Work", canOpen: false};
            const plain = [first,second];
            reply({ok:true,value:{rows:plain}});
            tryCompare(card, "busy", false);
            const serial = request.serial;
            const sort = findChild(card, "recentFilesSort");
            tryVerify(() => sort.width >= 48 && sort.height >= 48);
            sort.activated(3);
            compare(card.sortMode, "size-desc");
            compare(worker.command.slice(-1), ["list-properties"]);
            verify(card.busy);
            verify(!sort.enabled);
            compare(card.shownRows.length, 0);
            const enriched = [
                Object.assign({}, first, {sizeBytes:"4",modifiedMs:2000}),
                Object.assign({}, second, {sizeBytes:"10000",modifiedMs:1000})
            ];
            reply({ok:true,value:{rows:enriched}});
            tryCompare(card, "busy", false);
            compare(card.shownRows.map(item => item.id), [second.id,key]);
            verify(findChild(card, "recentSortMetric_" + second.id).text.includes("10,000 B"));
            const search = findChild(card, "recentFilesSearch");
            search.text = "blend";
            compare(card.shownRows.map(item => item.id), [key]);
            search.text = "";
            sort.activated(4);
            compare(card.sortMode, "size-asc");
            compare(card.shownRows.map(item => item.id), [key,second.id]);
            sort.activated(5);
            compare(card.sortMode, "modified-desc");
            compare(card.shownRows.map(item => item.id), [key,second.id]);
            sort.activated(6);
            compare(card.sortMode, "modified-asc");
            compare(card.shownRows.map(item => item.id), [second.id,key]);
            compare(request.serial, serial + 1);
            card.select(second.id, "file");
            verify(!card.busy);
            card.refresh();
            compare(worker.command.slice(-1), ["list-properties"]);
            reply({ok:true,value:{rows:plain}});
            tryCompare(card, "busy", false);
            compare(card.shownRows.length, 0);
            verify(card.message !== "");
            compare(card.sortMode, "modified-asc");
            card.refresh();
            reply({ok:true,value:{rows:enriched}});
            tryCompare(card, "busy", false);
            sort.activated(0);
            compare(worker.command.slice(-1), ["list"]);
            reply({ok:true,value:{rows:plain}});
            tryCompare(card, "busy", false);
            compare(card.shownRows.map(item => item.id), [key,second.id]);
            verify(!findChild(card, "recentSortMetric_" + key).visible);
            verify(card.recentRows[0].sizeBytes === undefined);
            card.changeSort("size-desc");
            card.requested = false;
            reply({ok:true,value:{rows:enriched}});
            tryCompare(card, "busy", false);
            compare(card.sortMode, "recent");
            compare(card.recentRows.length, 0);
            compare(opened, "");
            compare(copied, "");
        }
        function test_preview_explicit_and_stale_replies_are_discarded() {
            card.requested = true;
            const first = {id:key, name:"한글.md", folder:"/home/user/Documents", canOpen:true};
            const second = {id:"b".repeat(64), name:"model.blend", folder:"/home/user/Work", canOpen:true};
            reply({ok:true,value:{rows:[first,second]}});
            tryCompare(card,"busy",false);
            const button = findChild(card,"recentPreview_" + key);
            verify(button !== null);
            tryVerify(() => button.visible && button.width >= 48 && button.height >= 48);
            verify(!findChild(card,"recentPreview_" + second.id).visible);
            const serial = request.serial;
            verify(card.previewValue === null);
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(worker.command.slice(-2),["preview",key]);
            compare(request.serial,serial + 1);
            const body = "<b>한글</b>\n원문";
            reply({ok:true,value:{id:key,kind:"text",text:body,truncated:false}});
            tryCompare(card,"busy",false);
            const preview = findChild(card,"recentPreviewText_" + key);
            verify(preview.visible);
            compare(preview.text,body);
            compare(preview.textFormat,Text.PlainText);
            keyClick(Qt.Key_Escape);
            verify(card.previewValue === null);
            card.togglePreview(key);
            const search = findChild(card,"recentFilesSearch");
            search.text = "blend";
            search.text = "";
            reply({ok:true,value:{id:key,kind:"text",text:body,truncated:false}});
            tryCompare(card,"busy",false);
            verify(card.previewValue === null);
            card.togglePreview(key);
            reply({ok:true,value:{id:second.id,kind:"text",text:body,truncated:false}});
            tryCompare(card,"busy",false);
            verify(card.previewValue === null);
            verify(card.previewError !== "");
            card.requested = false;
            compare(card.previewId,"");
            compare(card.previewError,"");
            compare(opened,"");
            compare(copied,"");
        }
        function test_image_preview_decodes_local_thumbnail_and_clears_on_refresh() {
            card.requested = true;
            const first = {id:key, name:"texture.png", folder:"/home/user/Work", canOpen:true};
            reply({ok:true,value:{rows:[first]}});
            tryCompare(card,"busy",false);
            card.togglePreview(key);
            compare(worker.command.slice(-2),["preview",key]);
            reply({ok:true,value:{id:key,kind:"image",width:2,height:1,
                png:"iVBORw0KGgoAAAANSUhEUgAAAAIAAAABCAYAAAD0In+KAAAAEUlEQVR4nGP8z8Dwn4GBgQEADQUCAOAHawIAAAAASUVORK5CYII="}});
            tryCompare(card,"busy",false);
            const thumbnail = findChild(card,"recentPreviewImage_" + key);
            tryVerify(() => thumbnail.visible);
            tryCompare(thumbnail,"status",Image.Ready);
            card.refresh();
            verify(card.previewValue === null);
            compare(card.previewId,"");
            verify(!thumbnail.visible);
            compare(String(thumbnail.source),"");
            reply({ok:true,value:{rows:[first]}});
            tryCompare(card,"busy",false);
            compare(opened,"");
        }
        function test_pdf_preview_is_explicit_and_identifies_first_page() {
            card.requested = true;
            const first = {id:key, name:"계약서.PDF", folder:"/home/user/Work", canOpen:true};
            reply({ok:true,value:{rows:[first]}});
            tryCompare(card,"busy",false);
            const button = findChild(card,"recentPreview_" + key);
            tryVerify(() => button.visible && button.enabled && button.width >= 48 && button.height >= 48);
            verify(card.previewValue === null);
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(worker.command.slice(-2),["preview",key]);
            reply({ok:true,value:{id:key,kind:"pdf",width:2,height:1,
                png:"iVBORw0KGgoAAAANSUhEUgAAAAIAAAABCAYAAAD0In+KAAAAEUlEQVR4nGP8z8Dwn4GBgQEADQUCAOAHawIAAAAASUVORK5CYII="}});
            tryCompare(card,"busy",false);
            const thumbnail = findChild(card,"recentPreviewImage_" + key);
            tryVerify(() => thumbnail.visible);
            tryCompare(thumbnail,"status",Image.Ready);
            compare(findChild(card,"recentPreviewStatus_" + key).text,"첫 페이지");
            keyClick(Qt.Key_Escape);
            verify(card.previewValue === null);
            verify(!thumbnail.visible);
            compare(String(thumbnail.source),"");
            compare(opened,"");
            compare(copied,"");
        }
        function test_reveal_in_file_manager_is_explicit_and_never_uses_file_opener() {
            card.requested = true;
            const first = row(true);
            const script = {id:"b".repeat(64), name:"script.sh", folder:"/home/user/Work", canOpen:false};
            reply({ok:true,value:{rows:[first,script]}});
            tryCompare(card,"busy",false);
            const button = findChild(card,"recentReveal_" + key);
            tryVerify(() => button.visible && button.enabled && button.width >= 48 && button.height >= 48);
            const serial = request.serial;
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(worker.command.slice(-2),["reveal",key]);
            compare(request.serial,serial + 1);
            verify(!button.enabled);
            reply({ok:true,value:{id:key,requested:true}});
            tryCompare(card,"busy",false);
            verify(card.message.includes("선택 요청을 전달"));
            compare(opened,"");
            card.revealRecord(script.id);
            compare(worker.command.slice(-2),["reveal",script.id]);
            reply({ok:true,value:{id:key,requested:true,uri:"file:///tmp/script.sh"}});
            tryCompare(card,"busy",false);
            verify(card.message.includes("폴더 열기"));
            compare(opened,"");
            card.revealRecord(script.id);
            reply({ok:false,message:"파일 선택 요청 실패"});
            tryCompare(card,"busy",false);
            compare(card.message,"파일 선택 요청 실패");
            compare(opened,"");
            compare(copied,"");
        }
        function test_reveal_ignores_hidden_and_late_targets() {
            card.requested = true;
            const first = row(true);
            reply({ok:true,value:{rows:[first]}});
            tryCompare(card,"busy",false);
            const search = findChild(card,"recentFilesSearch");
            const serial = request.serial;
            search.text = "missing";
            card.revealRecord(key);
            compare(request.serial,serial);
            search.text = "";
            card.compact = true;
            card.revealRecord(key);
            compare(request.serial,serial);
            card.toggleDetails(key);
            card.revealRecord(key);
            compare(request.serial,serial + 1);
            search.text = "missing";
            search.text = "";
            reply({ok:true,value:{id:key,requested:true}});
            tryCompare(card,"busy",false);
            compare(card.revealId,"");
            compare(card.message,"");
            card.toggleDetails(key);
            card.revealRecord(key);
            compare(request.serial,serial + 2);
            card.requested = false;
            reply({ok:true,value:{id:key,requested:true}});
            tryCompare(card,"busy",false);
            compare(card.revealId,"");
            compare(card.message,"");
            compare(opened,"");
        }
        function test_rejects_invalid_rows_and_nonlocal_reply() {
            card.requested = true;
            reply({ok:true,value:{rows:[row(true),row(true)]}});
            tryCompare(card, "busy", false);
            compare(card.recentRows.length, 0);
            verify(card.message !== "");
            card.refresh();
            reply({ok:true,value:{rows:[row(true)]}});
            tryCompare(card, "busy", false);
            card.select(key, "file");
            reply({ok:true,value:{uri:"https://example.org/file"}});
            tryCompare(card, "busy", false);
            compare(opened, "");
            verify(card.message.includes("열지 못했습니다"));
        }
    }
}
