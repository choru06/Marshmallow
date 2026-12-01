// SPDX-License-Identifier: MIT
.pragma library

// The artwork names and colors follow source/palettes.json.
var entries = [
    { id: "Strawberry", ko: "딸기우유", en: "Strawberry", ink: "#493239", accent: "#934358", view: "#FFF8F8" },
    { id: "Cream", ko: "크림", en: "Cream", ink: "#49372E", accent: "#86522C", view: "#FFFBF3" },
    { id: "Lavender", ko: "라벤더", en: "Lavender", ink: "#3F364C", accent: "#66518B", view: "#FBF8FF" },
    { id: "Mint", ko: "민트", en: "Mint", ink: "#30473C", accent: "#376D5A", view: "#F7FCF8" }
]

function indexOf(id) {
    const index = entries.findIndex(entry => entry.id === id);
    return index < 0 ? 0 : index;
}
