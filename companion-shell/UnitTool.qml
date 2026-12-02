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

    ToolLabel { theme: tool.theme; heading: true; text: "다른 단위로 바꾸기" }
    ToolChoice {
        objectName: "unitCategory"
        theme: tool.theme
        label: "단위 종류"
        model: MathTools.categories
        currentIndex: tool.categoryIndex
        onActivated: index => tool.categoryIndex = index
    }
    ToolLabel { theme: tool.theme; text: "변환할 값" }
    ToolField {
        id: amount
        objectName: "unitAmount"
        theme: tool.theme
        label: "변환할 값"
        text: "1"
        inputMethodHints: Qt.ImhFormattedNumbersOnly
    }
    ToolLabel { theme: tool.theme; text: "입력 단위" }
    ToolChoice {
        id: fromChoice
        objectName: "unitFrom"
        theme: tool.theme
        label: "입력 단위"
        model: tool.category.units
        currentIndex: tool.fromIndex
        onActivated: index => tool.fromIndex = index
    }
    ToolLabel { theme: tool.theme; text: "결과 단위" }
    ToolChoice {
        id: toChoice
        objectName: "unitTo"
        theme: tool.theme
        label: "결과 단위"
        model: tool.category.units
        currentIndex: tool.toIndex
        onActivated: index => tool.toIndex = index
    }
    TouchButton {
        objectName: "swapUnits"
        theme: tool.theme
        Layout.fillWidth: true
        text: "단위 맞바꾸기"
        label: "입력값을 유지하고 단위 맞바꾸기"
        symbol: "swap"
        onClicked: {
            const from = tool.fromIndex;
            tool.fromIndex = tool.toIndex;
            tool.toIndex = from;
        }
    }
    ToolResult {
        objectName: "unitResult"
        theme: tool.theme
        valid: tool.result.ok
        value: valid ? tool.result.text + " " + tool.result.unit : ""
        copyValue: valid ? tool.result.text : ""
        error: tool.result.error || ""
        detail: "숫자만 복사합니다. 결과는 유효 숫자 12자리까지 표시합니다."
        onCopyRequested: text => tool.copyRequested(text)
    }
    ToolLabel {
        theme: tool.theme
        text: tool.category.id === "data" ? "MB·GB는 1000 기준, MiB·GiB는 1024 기준입니다."
            : "소수·음수·지수 표기와 1,000처럼 묶은 숫자를 사용할 수 있습니다."
    }
}
