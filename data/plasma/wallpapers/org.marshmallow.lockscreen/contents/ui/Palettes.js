// SPDX-License-Identifier: MIT
.pragma library

// The artwork names and colors follow source/palettes.json.
var entries = [
    { id: "Strawberry", ko: "딸기우유", en: "Strawberry", ink: "#493239", accent: "#934358", view: "#FFF8F8", card: "#FFF0F0", tint: "#F5D1D8", secondary: "#7B5D66" },
    { id: "Cream", ko: "크림", en: "Cream", ink: "#49372E", accent: "#86522C", view: "#FFFBF3", card: "#FFF7E8", tint: "#F5DAAD", secondary: "#776456" },
    { id: "Lavender", ko: "라벤더", en: "Lavender", ink: "#3F364C", accent: "#66518B", view: "#FBF8FF", card: "#F5F0FF", tint: "#E1D7F3", secondary: "#70637D" },
    { id: "Mint", ko: "민트", en: "Mint", ink: "#30473C", accent: "#376D5A", view: "#F7FCF8", card: "#EEF8F1", tint: "#CDE8D8", secondary: "#576F61" }
]

function indexOf(id) {
    const index = entries.findIndex(entry => entry.id === id);
    return index < 0 ? 0 : index;
}
