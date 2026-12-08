// SPDX-License-Identifier: MIT
.pragma library

function bindDisclosure(attached, expanded) {
    // Qt Quick added the disclosure states in 6.12.
    if (typeof attached.expanded === "boolean") {
        attached.expandable = true;
        attached.expanded = Qt.binding(expanded);
    } else {
        attached.checkable = true;
        attached.checked = Qt.binding(expanded);
    }
}
