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
    property bool transferOpen: false
    readonly property bool transferTime: transferMode.currentValue !== "rate"
    readonly property var transferResult: transferOpen ? MathTools.transferPlan(
        transferSize.text, transferSizeUnit.currentValue, transferSpeed.text, transferSpeedUnit.currentValue,
        transferEfficiency.text, transferTime ? "time" : "rate", transferDuration.text, transferDurationUnit.currentValue) : null
    readonly property bool transferComposing: transferSize.inputMethodComposing || transferEfficiency.inputMethodComposing
        || (transferTime ? transferSpeed.inputMethodComposing : transferDuration.inputMethodComposing)
    TouchButton {
        objectName: "transferPlanningToggle"
        theme: tool.theme
        Layout.fillWidth: true
        text: tool.transferOpen ? qsTr("전송 계획 접기") : qsTr("파일 전송 시간·속도 계산")
        accent: tool.transferOpen
        Component.onCompleted: A11y.bindDisclosure(Accessible, () => tool.transferOpen)
        onClicked: tool.transferOpen = !tool.transferOpen
    }
    ColumnLayout {
        visible: tool.transferOpen
        enabled: visible
        Layout.fillWidth: true
        spacing: 8
        ToolLabel { theme: tool.theme; text: qsTr("파일 크기와 명목 속도로 시간을 예상하거나, 목표 시간에 필요한 속도를 계산합니다. 실제 전송을 측정하지 않습니다.") }
        ToolChoice {
            id: transferMode
            objectName: "transferMode"
            theme: tool.theme
            label: qsTr("전송 계획 방식")
            model: [{id:"time",label:qsTr("예상 시간")},{id:"rate",label:qsTr("필요 속도")}]
        }
        ToolLabel { theme: tool.theme; text: qsTr("전송할 데이터 용량") }
        RowLayout {
            Layout.fillWidth: true
            ToolField { id: transferSize; objectName:"transferSize"; theme:tool.theme; label:qsTr("전송 용량"); text:"1"; inputMethodHints:Qt.ImhFormattedNumbersOnly; Layout.preferredWidth:1 }
            ToolChoice {
                id:transferSizeUnit; objectName:"transferSizeUnit"; theme:tool.theme; label:qsTr("용량 단위"); Layout.preferredWidth:1
                model:MathTools.categories.find(c=>c.id==="data").units
                currentIndex:2
            }
        }
        ToolLabel { theme: tool.theme; visible:tool.transferTime; text:qsTr("명목 전송 속도") }
        RowLayout {
            visible:tool.transferTime
            Layout.fillWidth:true
            ToolField { id:transferSpeed; objectName:"transferSpeed"; theme:tool.theme; label:qsTr("전송 속도"); text:"100"; inputMethodHints:Qt.ImhFormattedNumbersOnly; Layout.preferredWidth:1 }
            ToolChoice { id:transferSpeedUnit; objectName:"transferSpeedUnit"; theme:tool.theme; label:qsTr("속도 단위"); model:MathTools.categories.find(c=>c.id==="data-rate").units; Layout.preferredWidth:1 }
        }
        ToolLabel { theme:tool.theme; visible:!tool.transferTime; text:qsTr("목표 완료 시간") }
        RowLayout {
            visible:!tool.transferTime
            Layout.fillWidth:true
            ToolField { id:transferDuration; objectName:"transferDuration"; theme:tool.theme; label:qsTr("목표 시간"); text:"2"; inputMethodHints:Qt.ImhFormattedNumbersOnly; Layout.preferredWidth:1 }
            ToolChoice { id:transferDurationUnit; objectName:"transferDurationUnit"; theme:tool.theme; label:qsTr("시간 단위"); model:MathTools.categories.find(c=>c.id==="duration").units; currentIndex:1; Layout.preferredWidth:1 }
        }
        ToolLabel { theme:tool.theme; text:qsTr("유효 전송률 (%) · 실제로 사용할 명목 속도의 비율") }
        ToolField { id:transferEfficiency; objectName:"transferEfficiency"; theme:tool.theme; label:qsTr("유효 전송률 퍼센트"); text:"80"; inputMethodHints:Qt.ImhFormattedNumbersOnly }
        ToolResult {
            objectName:"transferResult"
            theme:tool.theme
            valid:tool.transferOpen && !tool.transferComposing && !!tool.transferResult && tool.transferResult.ok
            value:valid ? tool.transferResult.text : ""
            detail:valid ? tool.transferResult.detail : ""
            error:tool.transferComposing ? qsTr("입력을 완료하세요.") : tool.transferResult ? tool.transferResult.error || "" : ""
            copyValue:valid ? tool.transferResult.copyValue : ""
            copyLabel:tool.transferTime ? qsTr("예상 시간의 초 단위 숫자 복사") : qsTr("필요 속도의 Mbps 숫자 복사")
            onCopyRequested: text => { if (valid && tool.visible && tool.enabled) tool.copyRequested(text); }
        }
        ToolLabel { theme:tool.theme; text:qsTr("전송 장치·프로토콜·혼잡에 따라 실제 시간은 달라집니다. Mbps는 비트, MB/s는 바이트 기준입니다.") }
    }

}
