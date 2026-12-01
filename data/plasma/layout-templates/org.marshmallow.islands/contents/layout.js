// SPDX-License-Identifier: MIT
(function () {
    // The marker travels with the containment, even if its owner moves the panel.
    function existingIsland(role) {
        var current = panels();
        for (var i = 0; i < current.length; ++i) {
            var panel = current[i];
            var previous = panel.currentConfigGroup;
            panel.currentConfigGroup = ["Marshmallow"];
            var marker = panel.readConfig("IslandRole", "");
            panel.currentConfigGroup = previous;
            if (marker === role) return panel;
        }
        return null;
    }

    function addIsland(role, location, alignment, height) {
        var panel = new Panel();
        panel.currentConfigGroup = ["Marshmallow"];
        panel.writeConfig("IslandRole", role);
        panel.currentConfigGroup = [];
        panel.location = location;
        panel.alignment = alignment;
        panel.floating = true;
        panel.lengthMode = "fit";
        panel.height = height;
        return panel;
    }

    var status = existingIsland("status");
    var newStatus = !status;
    if (newStatus) {
        status = addIsland("status", "top", "right", 32);
        status.addWidget("org.kde.plasma.systemtray");
        var clock = status.addWidget("org.kde.plasma.digitalclock");
        clock.currentConfigGroup = ["Appearance"];
        clock.writeConfig("showDate", false);
    }
    status.currentConfigGroup = ["Marshmallow"];
    if (!status.readConfig("CompactStatusVersion", 0)) {
        // Migrate only the previous template height. Keep manually resized panels.
        var previousHeight = 2 * Math.ceil(Math.max(56, gridUnit * 3.5) / 2);
        if (newStatus || status.height === previousHeight) {
            status.height = 32;
            status.widgets().forEach(function (widget) {
                if (widget.type !== "org.kde.plasma.systemtray") return;
                var group = widget.currentConfigGroup;
                widget.currentConfigGroup = ["General"];
                widget.writeConfig("scaleIconsToFit", false);
                widget.writeConfig("iconSpacing", 1);
                widget.currentConfigGroup = group;
            });
        }
        status.writeConfig("CompactStatusVersion", 1);
    }
    if (!existingIsland("dock")) {
        var dock = addIsland("dock", "bottom", "center", 2 * Math.ceil(Math.max(64, gridUnit * 4) / 2));
        var fullscreen = knownWidgetTypes.indexOf("org.kde.plasma.kickerdash") !== -1;
        var menu = dock.addWidget(fullscreen ? "org.kde.plasma.kickerdash" : "org.kde.plasma.kickoff");
        menu.currentConfigGroup = ["General"];
        menu.writeConfig("icon", "org.marshmallow.launcher");
        var tasks = dock.addWidget("org.kde.plasma.icontasks");
        tasks.currentConfigGroup = ["General"];
        tasks.writeConfig("iconSpacing", 2);
    }
})();
