// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell
Item {
    id: root
    width: 600; height: 600
    property bool rtl: false
    LayoutMirroring.enabled: rtl
    LayoutMirroring.childrenInherit: true
    Shell.Config { id: config }
    Shell.SquircleSurface { id: shape; width: 40; height: 20; strokeWidth: 4; radius: 30 }
    Shell.InteractionPreview { id: preview; theme: config; y: 40; width: 440; height: implicitHeight }
    Shell.ThemeRecipeCard {
        id: recipe; theme: config; y: 220; width: 240; height: 200
        recipe: ({id:"fixture",name:"긴 테마 이름",note:"테스트",settings:{}})
    }
    SignalSpy { id: applySpy; target: recipe; signalName: "clicked" }
    SignalSpy { id: favoriteSpy; target: recipe; signalName: "favoriteRequested" }
    TestCase {
        name: "SugarForm"
        when: windowShown
        function init() {
            root.rtl = false;
            config.applyOptions(config.normalized({animationsEnabled:false,textScale:1.3}));
            preview.width = 440;
            applySpy.clear(); favoriteSpy.clear();
        }
        function test_collapsed_outline() {
            shape.width = 1; shape.height = 2; shape.strokeWidth = 12;
            compare(shape.effectiveStroke,1);
            compare(shape.r,0);
            verify(shape.edgeLeft <= shape.edgeRight);
            verify(shape.edgeTop <= shape.edgeBottom);
            shape.width = 40; shape.height = 20;
            compare(shape.effectiveStroke,12);
            compare(shape.r,4);
        }
        function test_preview_reflows_at_large_text() {
            preview.width = 180;
            tryCompare(preview,"stacked",true);
            const sample = findChild(preview,"appearancePreviewSample");
            const button = findChild(preview,"appearancePreviewButton");
            verify(sample !== null && button !== null);
            tryVerify(() => button.y >= sample.y + sample.height);
            verify(button.height >= 48);
            preview.width = 540;
            tryCompare(preview,"stacked",false);
        }
        function test_recipe_targets_remain_separate_in_rtl() {
            const apply = findChild(recipe,"themeRecipe_fixture");
            const favorite = findChild(recipe,"favoriteTheme_fixture");
            const title = findChild(recipe,"recipeTitle");
            verify(apply && favorite && title);
            for (const rtl of [false,true]) {
                root.rtl = rtl;
                tryCompare(apply,"mirrored",rtl);
                wait(20);
                const pos = title.mapToItem(recipe,0,0);
                if (rtl) verify(pos.x >= favorite.x + favorite.width - 1);
                else verify(pos.x + title.width <= favorite.x + 1);
                mouseClick(favorite);
                mouseClick(apply,20,20);
            }
            compare(favoriteSpy.count,2);
            compare(applySpy.count,2);
        }
    }
}
