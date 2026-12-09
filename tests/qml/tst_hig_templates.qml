// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Layouts
import QtTest
import "shell" as Shell
import "shell/templates" as Templates

Item {
    id: root
    width: 640
    height: 700
    Shell.Config { id: config }
    Component {
        id: disclosureFixture
        Templates.DisclosureSection {
            width: 360
            height: implicitHeight
            theme: config
            title: "장치 상태"
            symbol: "settings"
            summary: "연결 상태를 확인하지 못했습니다"
            Shell.TouchButton { objectName:"disclosureTestAction"; theme:config; text:"확인" }
        }
    }
    Component {
        id: drawerFixture
        Shell.TrayDrawer {
            width: 420
            height: implicitHeight
            theme: config
        }
    }
    Component {
        id: confirmFixture
        Templates.InlineConfirmBar {
            width: 420
            height: implicitHeight
            theme: config
            message: "저장한 내용을 지웁니다."
            confirmText: "지우기"
            Shell.TouchButton { objectName: "testConfirmOpener"; theme: config; text: "지우기" }
        }
    }
    Component {
        id: pageFixture
        Templates.ScreenPageTemplate {
            width: 420
            height: 500
            theme: config
            emptyMessage: "아직 내용이 없어요"
            Shell.TouchButton { objectName: "testFocusFallback"; theme: config; text: "열기" }
        }
    }
    Component {
        id: statusFixture
        Item {
            width: 280
            height: 48
            Templates.StatusChip {
                objectName: "testStatusChip"
                theme: config
                restMs: 100
            }
        }
    }
    Component {
        id: emptyFixture
        Templates.EmptyStateCard {
            width: 420
            height: implicitHeight
            theme: config
            message: "아직 내용이 없어요"
            actionText: "새로 만들기"
        }
    }
    TestCase {
        name: "HigTemplates"
        when: windowShown
        function init() {
            failOnWarning(/.*/);
            config.applyOptions(config.normalized({animationsEnabled: true,
                reducedMotion: false, fades: true, speed: 0.5,
                motionDistance: 12, motionStrength: 1}));
        }
        function test_disclosure_header_preserves_long_summary_and_chevron_at_large_text() {
            config.applyOptions(config.normalized({animationsEnabled:false,textScale:1.3}));
            const section=createTemporaryObject(disclosureFixture,root,{width:220});
            verify(section);
            const title=findChild(section,"disclosureTitle");
            const summary=findChild(section,"disclosureSummary");
            const chevron=findChild(section,"disclosureChevron");
            tryCompare(section,"stackedHeader",true);
            verify(section.header.height>=48);
            for (const item of [title,summary,chevron]) {
                tryVerify(() => {
                    const bounds=item.mapToItem(section.header,0,0,item.width,item.height);
                    return bounds.x>=0 && bounds.x+bounds.width<=section.header.width+1
                        && bounds.y>=0 && bounds.y+bounds.height<=section.header.height+1;
                });
            }
            verify(summary.y>title.y);
            verify(section.header.Accessible.name.includes(section.summary));
            section.header.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(section.expanded);
            section.width=620;
            tryCompare(section,"stackedHeader",false);
            verify(section.header.activeFocus);
            section.LayoutMirroring.childrenInherit=true;
            section.LayoutMirroring.enabled=true;
            section.width=220;
            tryCompare(section,"stackedHeader",true);
            for (const item of [title,summary,chevron]) {
                tryVerify(() => {
                    const bounds=item.mapToItem(section.header,0,0,item.width,item.height);
                    return bounds.x>=0 && bounds.x+bounds.width<=section.header.width+1
                        && bounds.y>=0 && bounds.y+bounds.height<=section.header.height+1;
                });
            }
            verify(section.expanded);
        }
        function test_external_collapse_restores_only_owned_focus_and_modified_escape_is_ignored() {
            config.applyOptions(config.normalized({animationsEnabled:false}));
            const section=createTemporaryObject(disclosureFixture,root,{expanded:true});
            const action=findChild(section,"disclosureTestAction");
            action.forceActiveFocus(Qt.TabFocusReason);
            tryCompare(action,"activeFocus",true);
            keyClick(Qt.Key_Escape,Qt.ControlModifier);
            verify(section.expanded && action.activeFocus);
            section.expanded=false;
            tryCompare(section.header,"activeFocus",true);
            section.open();
            action.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Escape);
            verify(!section.expanded && section.header.activeFocus);
            section.open();
            const other=createTemporaryObject(pageFixture,root,{x:100,y:300});
            const unrelated=findChild(other,"testFocusFallback");
            unrelated.forceActiveFocus(Qt.TabFocusReason);
            section.expanded=false;
            wait(20);
            verify(unrelated.activeFocus);
        }
        function test_disclosure_reversal_keeps_pose_and_disabled_content() {
            const drawer = createTemporaryObject(drawerFixture, root);
            const pose = findChild(drawer, "disclosureTransition");
            const body = findChild(drawer, "disclosureBody");
            verify(pose !== null && body !== null);
            drawer.open();
            tryVerify(() => pose.running && pose.progress > 0);
            drawer.close(false);
            verify(!body.enabled);
            const y = pose.poseY;
            const scale = pose.poseScale;
            drawer.open();
            fuzzyCompare(pose.poseY, y, 0.001);
            fuzzyCompare(pose.poseScale, scale, 0.001);
            verify(body.enabled);
            tryCompare(pose, "running", false, 3000);
            compare(drawer.reveal, 1);
            config.applyOptions(config.normalized({animationsEnabled: true,
                reducedMotion: true, fades: true}));
            drawer.close(false);
            compare(drawer.reveal, 0);
            compare(pose.paintScale, 1);
            compare(pose.paintY, 0);
            verify(!body.enabled && !body.visible);
            tryCompare(pose, "running", false, 1000);
            verify(!drawer.presentationActive);
        }
        function test_inline_confirmation_shared_effect_endpoints_and_input() {
            const bar = createTemporaryObject(confirmFixture, root);
            const actions = findChild(bar, "confirmActions");
            const face = findChild(bar, "confirmBar");
            bar.ask(null);
            verify(!actions.enabled && face.enabled);
            tryVerify(() => bar.transition.running && bar.reveal > 0 && bar.reveal < 1);
            bar.cancelConfirmation();
            verify(actions.enabled && !face.enabled);
            const progress = bar.reveal;
            bar.ask(null);
            fuzzyCompare(bar.reveal, progress, 0.001);
            config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: true, fades: true}));
            compare(bar.reveal, 1);
            compare(bar.effectProgress, 1);
            bar.cancelConfirmation();
            compare(bar.reveal, 0);
            tryCompare(bar, "effectProgress", 0, 1000);
            verify(!face.visible && actions.enabled);
        }
        function test_hidden_confirmation_cannot_reappear_or_commit() {
            const bar = createTemporaryObject(confirmFixture, root);
            let accepts = 0, cancels = 0;
            bar.confirmed.connect(() => accepts++);
            bar.canceled.connect(() => cancels++);
            verify(bar.ask(null));
            const epoch = bar.confirmationEpoch;
            verify(!bar.ask(null));
            compare(bar.confirmationEpoch, epoch);
            tryVerify(() => bar.transition.running);
            bar.visible = false;
            verify(!bar.confirming);
            compare(cancels, 1);
            verify(!bar.accept() && !bar.ask(null));
            tryCompare(bar.transition, "running", false);
            bar.visible = true;
            verify(!bar.confirming);
            verify(bar.ask(null));
            verify(bar.confirmationEpoch !== epoch);
            bar.enabled = false;
            compare(cancels, 2);
            verify(!bar.accept());
            bar.enabled = true;
            verify(bar.ask(null));
            verify(bar.accept());
            compare(accepts, 1);
            compare(cancels, 2);
        }
        function test_confirmation_contact_does_not_survive_cancel_and_reask() {
            config.applyOptions(config.normalized({animationsEnabled:false}));
            const bar = createTemporaryObject(confirmFixture, root);
            let accepted = 0;
            bar.confirmed.connect(() => accepted++);
            verify(bar.ask(null));
            waitForRendering(bar);
            const button = bar.confirmButton;
            mousePress(button, button.width / 2, button.height / 2);
            verify(button.pressed);
            const oldEpoch = bar.confirmationEpoch;
            bar.cancelConfirmation(false);
            verify(bar.ask(null));
            verify(bar.confirmationEpoch !== oldEpoch);
            mouseRelease(button, button.width / 2, button.height / 2);
            compare(accepted, 0);
            verify(bar.confirming);
            mouseClick(button, button.width / 2, button.height / 2);
            compare(accepted, 1);
            verify(!bar.confirming);
        }
        function test_disclosure_chevron_matches_reading_direction() {
            config.applyOptions(config.normalized({animationsEnabled:false}));
            const drawer = createTemporaryObject(drawerFixture, root);
            const chevron = findChild(drawer, "disclosureChevron");
            compare(chevron.rotation, 0);
            drawer.LayoutMirroring.enabled = true;
            compare(chevron.rotation, 180);
            drawer.open();
            compare(chevron.rotation, 90);
            drawer.close(false);
            compare(chevron.rotation, 180);
            drawer.LayoutMirroring.enabled = false;
            compare(chevron.rotation, 0);
        }
        function test_changed_confirmation_wording_requires_a_new_approval() {
            config.applyOptions(config.normalized({animationsEnabled:false}));
            const bar=createTemporaryObject(confirmFixture,root);
            let accepted=0, canceled=0;
            bar.confirmed.connect(()=>accepted++);
            bar.canceled.connect(()=>canceled++);
            verify(bar.ask(null));
            const oldEpoch=bar.confirmationEpoch;
            bar.message="다른 내용을 지웁니다.";
            verify(!bar.confirming);
            compare(canceled,1);
            verify(!bar.accept());
            verify(bar.ask(null));
            verify(bar.confirmationEpoch!==oldEpoch);
            const button=bar.confirmButton;
            mousePress(button,button.width/2,button.height/2);
            bar.confirmText="모두 지우기";
            verify(!bar.confirming);
            mouseRelease(button,button.width/2,button.height/2);
            compare(accepted,0);
            compare(canceled,2);
            verify(bar.ask(null));
            mouseClick(button,button.width/2,button.height/2);
            compare(accepted,1);
        }
        function test_narrow_confirmation_preserves_both_action_targets() {
            config.applyOptions(config.normalized({animationsEnabled:false, textScale:1.3}));
            const bar = createTemporaryObject(confirmFixture, root, {width:260,
                cancelText:"변경하지 않고 닫기", confirmText:"저장한 내용 모두 지우기"});
            verify(bar.ask(null));
            const grid = findChild(bar, "confirmationActionGrid");
            tryCompare(grid, "columns", 1);
            verify(bar.confirmButton.y > bar.cancelButton.y);
            verify(bar.confirmButton.height >= 48 && bar.cancelButton.height >= 48);
            verify(bar.cancelButton.activeFocus);
            bar.width = 600;
            tryCompare(grid, "columns", 2);
            compare(bar.confirmButton.y, bar.cancelButton.y);
            verify(bar.cancelButton.activeFocus);
        }
        function test_hidden_disclosure_settles_without_rebuilding_open_content() {
            const drawer = createTemporaryObject(drawerFixture, root);
            const pose = findChild(drawer, "disclosureTransition");
            drawer.open();
            tryVerify(() => pose.running);
            drawer.visible = false;
            tryCompare(pose, "running", false);
            compare(drawer.reveal, 1);
            const loader = findChild(drawer, "trayDrawerContentLoader");
            tryVerify(() => loader.item !== null);
            const content = loader.item;
            drawer.visible = true;
            compare(loader.item, content);
            drawer.close(false);
            drawer.visible = false;
            tryCompare(pose, "running", false);
            tryVerify(() => loader.item === null);
        }

        function test_inline_confirmation_unavailable_opener_uses_safe_fallback() {
            config.applyOptions(config.normalized({animationsEnabled:false}));
            const bar = createTemporaryObject(confirmFixture, root);
            const fallback = createTemporaryObject(pageFixture, root, {x: 100, y: 120});
            const button = findChild(bar, "testConfirmOpener");
            // Use the actual button by name rather than a layout child.
            verify(button !== null);
            const safe = findChild(fallback, "testFocusFallback");
            verify(safe !== null);
            bar.focusFallback = safe;
            button.forceActiveFocus(Qt.TabFocusReason);
            bar.ask(button);
            verify(bar.cancelButton.activeFocus);
            button.enabled = false;
            bar.cancelConfirmation(false);
            tryVerify(() => safe.activeFocus);
            verify(!bar.confirming);
            button.enabled = true;
            bar.ask(button);
            safe.forceActiveFocus(Qt.TabFocusReason);
            bar.cancelConfirmation(false);
            verify(safe.activeFocus, "automatic cancellation must not steal unrelated focus");
            bar.ask(button);
            bar.cancelConfirmation();
            tryVerify(() => button.activeFocus);
        }

        function test_tray_loader_survives_close_and_reversal() {
            const drawer = createTemporaryObject(drawerFixture, root);
            verify(drawer !== null);
            const loader = findChild(drawer, "trayDrawerContentLoader");
            verify(loader !== null);
            compare(loader.item, null);
            drawer.open();
            tryVerify(() => loader.item !== null);
            tryCompare(drawer, "reveal", 1, 3000);
            const content = loader.item;
            drawer.close(false);
            compare(loader.item, content, "closing must retain the live service");
            drawer.open();
            compare(loader.item, content, "reopening must not rebuild the service");
            tryCompare(drawer, "reveal", 1, 3000);
            drawer.close(false);
            tryVerify(() => loader.item === null, 3000);
        }
        function test_reduced_motion_snaps_layout_but_keeps_effects_bounded() {
            config.applyOptions(config.normalized({animationsEnabled: true,
                reducedMotion: true, fades: true}));
            const drawer = createTemporaryObject(drawerFixture, root);
            const confirm = createTemporaryObject(confirmFixture, root);
            const page = createTemporaryObject(pageFixture, root);
            verify(drawer !== null && confirm !== null && page !== null);
            drawer.open();
            compare(drawer.reveal, 1);
            confirm.ask(null);
            compare(confirm.reveal, 1);
            page.empty = true;
            compare(page.emptyReveal, 1);
            tryCompare(page, "effectProgress", 1, 500);
            drawer.close(false);
            compare(drawer.reveal, 0);
            confirm.cancelConfirmation();
            compare(confirm.reveal, 0);
            page.empty = false;
            compare(page.emptyReveal, 0);
            tryCompare(page, "effectProgress", 0, 500);
        }
        function test_status_receipt_gets_full_reading_window_after_motion() {
            const host=createTemporaryObject(statusFixture,root);
            const chip=findChild(host,"testStatusChip");
            chip.restMs=180;
            chip.status="applied";
            verify(!chip.restEligible,"entry is not reading time");
            tryCompare(chip,"restEligible",true,2000);
            verify(chip.active && !chip.rested);
            wait(30);
            verify(chip.active && !chip.rested);
            tryCompare(chip,"rested",true,800);
            tryCompare(chip,"reveal",0,2000);

            chip.status="saving";
            tryCompare(chip,"reveal",1,2000);
            chip.status="applied";
            verify(!chip.restEligible,"the state nudge also precedes reading time");
            tryCompare(chip,"restEligible",true,2000);
            verify(chip.active && !chip.rested);
            host.visible=false;
            compare(chip.restEligible,false);
            wait(220);
            verify(!chip.rested);
            host.visible=true;
            tryCompare(chip,"restEligible",true,2000);
            wait(30);
            verify(!chip.rested);
            tryCompare(chip,"rested",true,800);

            config.applyOptions(config.normalized({animationsEnabled:false}));
            chip.status="saving";
            chip.status="applied";
            compare(chip.restEligible,true,"no animation does not introduce a delay");
            verify(!chip.rested);
        }
        function test_status_chip_semantic_failure_and_hidden_clock() {
            const host = createTemporaryObject(statusFixture,root);
            const chip = findChild(host,"testStatusChip");
            const dots = findChild(chip,"statusChipDots");
            const pill = findChild(chip,"statusChipPill");
            chip.status = "saving";
            tryVerify(() => chip.active && chip.visible);
            compare(chip.Accessible.name,"저장 중…");
            host.visible = false;
            compare(chip.presentationActive,false);
            compare(dots.animating,false);
            compare(dots.phase,0);
            compare(chip.reveal,1);
            chip.status = "applied";
            wait(150);
            verify(!chip.rested && chip.active);
            compare(chip.reveal,1);
            host.visible = true;
            verify(chip.visible);
            tryCompare(chip,"rested",true,500);
            tryCompare(chip,"reveal",0,500);
            chip.status = "saving";
            chip.status = "failed";
            compare(chip.Accessible.role,Accessible.AlertMessage);
            compare(chip.Accessible.name,"저장 실패");
            compare(chip.reveal,1);
            compare(pill.opacity,1);
            compare(pill.color,config.berry);
            compare(dots.animating,false);
            wait(160);
            verify(chip.active && chip.visible);
            chip.status = "saving";
            compare(chip.Accessible.role,Accessible.StaticText);
            compare(pill.color,config.tint);
            config.applyOptions(config.normalized({animationsEnabled:true,reducedMotion:true,fades:true}));
            compare(dots.animating,false);
            compare(dots.phase,0);
            verify(chip.active);
        }
        function test_empty_action_has_fixed_input_and_scrolls_when_short() {
            const page = createTemporaryObject(pageFixture, root, {height:180, width:300,
                emptyActionText:"새로 만들기", emptyMessage:"긴 안내 문장입니다. ".repeat(20)});
            let actions = 0;
            page.emptyAction.connect(() => actions++);
            page.empty = true;
            const viewport = findChild(page,"pageEmpty");
            const empty = findChild(page,"pageEmptyCard");
            const action = empty.actionButton;
            const message = findChild(empty,"emptyMessage");
            verify(viewport.visible && action.visible && action.enabled);
            compare(action.opacity,1);
            compare(action.scale,1);
            tryVerify(() => message.lineCount > 2);
            tryVerify(() => viewport.contentHeight > viewport.availableHeight);
            action.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => viewport.flickable.contentY > viewport.flickable.originY);
            const position = action.mapToItem(empty,0,0);
            tryCompare(page,"effectProgress",1,3000);
            compare(action.mapToItem(empty,0,0),position);
            keyClick(Qt.Key_Return);
            compare(actions,1);
            page.visible = false;
            page.empty = false;
            compare(page.emptyReveal,0);
            compare(page.effectProgress,0);
            page.empty = true;
            compare(page.emptyReveal,1);
            compare(page.effectProgress,1);
            page.visible = true;
            verify(action.enabled && action.visible);
            page.empty = false;
            verify(!viewport.visible && !viewport.enabled);
        }
        function test_compact_empty_guide_keeps_artwork_and_action_in_bounds() {
            const empty = createTemporaryObject(emptyFixture, root, {width:80, externalPose:true,
                externalReveal:0, externalEffect:1});
            verify(empty !== null);
            const mascot = findChild(empty,"emptyMascot");
            const action = empty.actionButton;
            tryVerify(() => mascot.width <= empty.compact.innerWidth);
            verify(action.width >= 48);
            verify(action.x >= -0.01);
            verify(action.mapToItem(empty,0,0).x + action.width <= empty.width + 0.01);
            const position=action.mapToItem(empty,0,0);
            for(const phase of [0,0.25,0.5,1]){
                empty.externalReveal=phase;
                verify(empty.pose.mascotY >= -empty.compact.padding);
                compare(action.mapToItem(empty,0,0),position);
            }
            empty.width=420;
            tryCompare(mascot,"width",76);
        }
        function test_empty_card_effect_is_independent_of_spatial_track() {
            config.applyOptions(config.normalized({animationsEnabled: true,
                reducedMotion: true, fades: true, speed: 0.5}));
            const empty = createTemporaryObject(emptyFixture, root);
            verify(empty !== null);
            compare(empty.reveal, 1, "no spatial entry under reduced motion");
            tryCompare(empty, "effectProgress", 1, 500);
            config.applyOptions(config.normalized({animationsEnabled: false,
                reducedMotion: false}));
            empty.playEntry();
            compare(empty.reveal, 1);
            compare(empty.effectProgress, 1);
        }
    }
}
