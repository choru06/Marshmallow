pragma Singleton
import QtQml
import Quickshell

QtObject {
    readonly property var exactEntries: {
        const lookup = Object.create(null);
        for (const entry of DesktopEntries.applications.values) lookup[entry.id] = entry;
        return lookup;
    }
    readonly property var entries: {
        const lookup = Object.create(null);
        const identifiers = Object.create(null);
        const apps = DesktopEntries.applications.values;
        for (const entry of apps) {
            const key = entry.id.toLowerCase();
            lookup[key] = Object.prototype.hasOwnProperty.call(lookup, key) ? null : entry;
            identifiers[key] = true;
        }
        for (const entry of apps) {
            for (const alias of [entry.startupClass, entry.icon]) {
                if (!alias || alias.includes("/")) continue;
                const key = alias.toLowerCase();
                if (identifiers[key]) continue;
                if (!Object.prototype.hasOwnProperty.call(lookup, key)) lookup[key] = entry;
                else if (lookup[key] !== entry) lookup[key] = null;
            }
        }
        return lookup;
    }

    function source(entry, fallbackIcon, generic) { return ""; }
}
