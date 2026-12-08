// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "ToolMath.js" as MathTools
import "Accessibility.js" as A11y

ToolPage {
    id: tool
    required property var theme
    signal copyRequested(string text)
    property int categoryIndex: 0
    property int fromIndex: 0
    property int toIndex: 1
    property bool comparisonOpen: false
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
    readonly property string sourceUnit: (category.units[fromIndex] || category.units[0]).id
    function conversionFor(unit) {
        return MathTools.convert(amount.text, category.id, sourceUnit, unit);
    }
    readonly property string targetUnit: (category.units[toIndex] || category.units[1]).id
    readonly property var result: conversionFor(targetUnit)
    readonly property var reverse: MathTools.reverseConversion(amount.text, category.id, sourceUnit, targetUnit)
    function swapIndices() {
        const from = fromIndex;
        fromIndex = toIndex;
        toIndex = from;
        // Activation in ComboBox can remove the original index binding.
        fromChoice.currentIndex = Qt.binding(() => tool.fromIndex);
        toChoice.currentIndex = Qt.binding(() => tool.toIndex);
    }
    function reverseResult() {
        const next = reverse;
        if (!next.ok || amount.inputMethodComposing) return;
        swapIndices();
        amount.text = next.input;
    }
    // A selected target can overflow even when the source and other targets
    // are valid. Only hide the list when the source itself is invalid.
    readonly property bool validSource: comparisonOpen && conversionFor(sourceUnit).ok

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
            onClicked: tool.swapIndices()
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
    TouchButton {
        objectName: "unitReverseResult"
        theme: tool.theme
        Layout.fillWidth: true
        plain: true
        text: "결과로 역변환"
        label: "표시된 결과를 입력값으로 사용하고 단위 맞바꾸기"
        enabled: tool.reverse.ok && !amount.inputMethodComposing
        disabledReason: amount.inputMethodComposing ? "입력을 완료하세요." : tool.reverse.error || ""
        onClicked: tool.reverseResult()
    }
    ToolLabel {
        theme: tool.theme
        visible: tool.result.ok && !tool.reverse.ok && tool.sourceUnit !== tool.targetUnit
        text: tool.reverse.error || ""
    }
    TouchButton {
        id: comparisonButton
        objectName: "unitComparisonToggle"
        theme: tool.theme
        Layout.fillWidth: true
        text: tool.comparisonOpen ? "단위 비교 접기" : "모든 단위 비교"
        accent: tool.comparisonOpen
        Component.onCompleted: A11y.bindDisclosure(Accessible, () => tool.comparisonOpen)
        onClicked: tool.comparisonOpen = !tool.comparisonOpen
    }
    ToolLabel {
        objectName: "unitComparisonNotice"
        theme: tool.theme
        visible: tool.comparisonOpen && !tool.validSource
        text: "변환할 값을 확인하세요."
    }
    Repeater {
        id: comparisonRows
        // Do not recreate delegates for every input edit; keep their focus.
        model: tool.comparisonOpen && tool.validSource ? tool.category.units : []
        RowLayout {
            id: row
            required property var modelData
            readonly property var converted: tool.conversionFor(modelData.id)
            objectName: "unitComparison_" + modelData.id
            Layout.fillWidth: true
            spacing: 8
            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.preferredWidth: 1
                spacing: 2
                ToolLabel {
                    theme: tool.theme
                    text: row.modelData.label
                    wrapMode: Text.WrapAnywhere
                }
                ToolLabel {
                    objectName: "unitComparisonValue_" + row.modelData.id
                    theme: tool.theme
                    heading: row.converted.ok
                    text: row.converted.ok ? row.converted.text + " " + row.converted.symbol : row.converted.error
                    wrapMode: Text.WrapAnywhere
                    Accessible.role: row.converted.ok ? Accessible.StaticText : Accessible.AlertMessage
                }
            }
            TouchButton {
                objectName: "unitComparisonCopy_" + row.modelData.id
                theme: tool.theme
                Layout.preferredWidth: implicitWidth
                baseHeight: 48
                text: "복사"
                label: row.converted.ok ? row.modelData.label + ", " + row.converted.text + " 복사" : row.modelData.label + " 복사"
                enabled: row.converted.ok
                onClicked: {
                    const current = row.converted;
                    if (tool.comparisonOpen && current.ok) tool.copyRequested(current.copy);
                }
            }
        }
    }
}
