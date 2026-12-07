// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "SplitMath.js" as SplitMath

ToolPage {
    id: tool
    required property var theme
    signal copyRequested(string text)
    readonly property bool exactMode: unitChoice.currentValue === "exact"
    readonly property var split: exactMode ? SplitMath.exactBill(totalField.text, peopleField.text)
        : SplitMath.splitBill(totalField.text, peopleField.text, unitChoice.currentValue || 1)
    readonly property bool rateMode: discountMode.currentValue === "rate"
    readonly property var discount: rateMode ? SplitMath.rateFromPrices(priceField.text, saleField.text)
        : SplitMath.discountFromRate(priceField.text, rateField.text)

    // Typed won amounts settle into "12,500" once editing ends.
    component WonField: ToolField {
        theme: tool.theme
        inputMethodHints: Qt.ImhFormattedNumbersOnly
        maximumLength: 20
        onEditingFinished: {
            const parsed = SplitMath.parseWon(text);
            if (parsed.ok) {
                const grouped = SplitMath.formatWon(parsed.value).replace(/원$/, "");
                if (grouped !== text) text = grouped;
            }
        }
    }

    ToolLabel { theme: tool.theme; heading: true; text: "더치페이" }
    ToolLabel { theme: tool.theme; text: "총액 (원)" }
    WonField { id: totalField; objectName: "splitTotal"; label: "나눌 총액, 원"; text: "50,000" }
    ToolLabel { theme: tool.theme; text: "인원 (명)" }
    ToolField {
        id: peopleField
        objectName: "splitPeople"
        theme: tool.theme
        label: "나눌 인원, 명"
        text: "4"
        maximumLength: 6
        inputMethodHints: Qt.ImhDigitsOnly
    }
    ToolChoice {
        id: unitChoice
        objectName: "splitUnit"
        theme: tool.theme
        label: "정산 방식"
        model: [{id: 1, label: "1원 단위"}, {id: 100, label: "100원 단위 올림"},
            {id: 1000, label: "1,000원 단위 올림"}, {id: "exact", label: "정확히 나누기 · 잔액 없음"}]
    }
    ToolResult {
        objectName: "splitResult"
        theme: tool.theme
        valid: tool.split.ok
        value: !valid ? "" : tool.exactMode ? tool.split.text : "1인당 " + tool.split.text
        copyValue: !valid ? "" : tool.exactMode ? tool.split.copyValue : tool.split.text
        copyLabel: tool.exactMode ? "인원별 정확한 정산 내역 복사" : "계산 결과 복사"
        error: tool.split.error || ""
        detail: !valid ? "" : tool.exactMode ? tool.split.detail
            : tool.split.people + "명 × " + tool.split.text + " = " + SplitMath.formatWon(tool.split.collected)
              + (tool.split.exact ? " · 남는 돈 없음" : " · 올림으로 " + SplitMath.formatWon(tool.split.surplus) + " 남음")
        onCopyRequested: text => tool.copyRequested(text)
    }

    ToolLabel { theme: tool.theme; heading: true; text: "할인"; Layout.topMargin: 8 }
    ToolChoice {
        id: discountMode
        objectName: "discountMode"
        theme: tool.theme
        label: "할인 계산 방식"
        model: [{id: "price", label: "할인율로 최종 금액"}, {id: "rate", label: "판매가로 할인율"}]
    }
    ToolLabel { theme: tool.theme; text: "정가 (원)" }
    WonField { id: priceField; objectName: "discountPrice"; label: "정가, 원"; text: "39,900" }
    ToolLabel { theme: tool.theme; text: tool.rateMode ? "판매가 (원)" : "할인율 (%)" }
    ToolField {
        id: rateField
        objectName: "discountRate"
        visible: !tool.rateMode
        theme: tool.theme
        label: "할인율, 퍼센트"
        text: "15"
        maximumLength: 8
        inputMethodHints: Qt.ImhFormattedNumbersOnly
    }
    WonField {
        id: saleField
        objectName: "discountSale"
        visible: tool.rateMode
        label: "판매가, 원"
        text: "33,915"
    }
    ToolResult {
        objectName: "discountResult"
        theme: tool.theme
        valid: tool.discount.ok
        value: !valid ? "" : tool.rateMode ? tool.discount.text + " 할인" : "최종 " + tool.discount.text
        copyValue: valid ? tool.discount.text : ""
        error: tool.discount.error || ""
        detail: !valid ? ""
            : tool.rateMode ? SplitMath.formatWon(tool.discount.discount) + " 할인"
                + (tool.discount.rounded ? " · 소수점 셋째 자리에서 반올림" : "")
            : tool.discount.rateText + " 할인 · " + SplitMath.formatWon(tool.discount.discount) + " 할인"
                + (tool.discount.rounded ? " · 1원 미만 반올림" : "")
        onCopyRequested: text => tool.copyRequested(text)
    }
}
