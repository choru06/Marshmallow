// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "ToolMath.js" as MathTools

ToolPage {
    id: tool
    required property var theme
    signal copyRequested(string text)
    property int categoryIndex: 0
    property int fromIndex: 0
    property int toIndex: 1
    onCategoryIndexChanged: {
        fromIndex = 0;
        toIndex = 1;
        // ComboBox resets its current index when a replacement model arrives.
        // Rebind after that reset, including when the index itself stayed at 1.
        Qt.callLater(() => {
            fromChoice.currentIndex = Qt.binding(() => tool.fromIndex);
            toChoice.currentIndex = Qt.binding(() => tool.toIndex);
        });
    }
    readonly property var category: MathTools.categories[categoryIndex]
    readonly property var result: MathTools.convert(amount.text, category.id,
        (category.units[fromIndex] || category.units[0]).id,
        (category.units[toIndex] || category.units[1]).id)

    ToolChoice {
        objectName: "unitCategory"
        theme: tool.theme
        label: "단위 종류"
        model: MathTools.categories
        currentIndex: tool.categoryIndex
        onActivated: index => tool.categoryIndex = index
    }
    // Read as a sentence: [value] [from] → [to]. The swap sits between the units.
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        ToolField {
            id: amount
            objectName: "unitAmount"
            theme: tool.theme
            label: "변환할 값"
            Layout.preferredWidth: 1
            text: "1"
            placeholderText: "값"
            inputMethodHints: Qt.ImhFormattedNumbersOnly
        }
        ToolChoice {
            id: fromChoice
            objectName: "unitFrom"
            theme: tool.theme
            label: "입력 단위"
            Layout.preferredWidth: 1
            model: tool.category.units
            currentIndex: tool.fromIndex
            onActivated: index => tool.fromIndex = index
            // Re-bind as soon as the new list arrives (keyboard choice breaks the
            // binding and ComboBox resets it), not one event-loop turn later.
            onModelChanged: currentIndex = Qt.binding(() => tool.fromIndex)
        }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        TouchButton {
            objectName: "swapUnits"
            theme: tool.theme
            Layout.preferredWidth: 52
            baseHeight: 52
            symbol: "swap"
            label: "입력 단위와 결과 단위 맞바꾸기"
            onClicked: {
                const from = tool.fromIndex;
                tool.fromIndex = tool.toIndex;
                tool.toIndex = from;
            }
        }
        ToolChoice {
            id: toChoice
            objectName: "unitTo"
            theme: tool.theme
            label: "결과 단위"
            model: tool.category.units
            currentIndex: tool.toIndex
            onActivated: index => tool.toIndex = index
            onModelChanged: currentIndex = Qt.binding(() => tool.toIndex)
        }
    }
    ToolResult {
        objectName: "unitResult"
        theme: tool.theme
        valid: tool.result.ok
        value: valid ? tool.result.text + " " + tool.result.symbol : ""
        copyValue: valid ? tool.result.copy : ""
        error: tool.result.error || ""
        onCopyRequested: text => tool.copyRequested(text)
    }
}
