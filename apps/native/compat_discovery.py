# SPDX-License-Identifier: MIT
"""Explicit bounded installed-app discovery and exact-selector registration."""
import unicodedata

from apps.compat.core import CompatError, PACKAGE, valid_flatpak_ref, valid_id
from apps.compat.inventory import flatpak_inventory, android_inventory

SOURCES = {"flatpak": {"flatpak-user", "flatpak-system"}, "android": {"android"}}
MAX_CANDIDATES = 4096


def discover(source, *, flat=flatpak_inventory, android=android_inventory):
    if source not in SOURCES:
        raise CompatError("지원하는 앱 탐색 원본을 선택해 주세요.")
    raw = flat() if source == "flatpak" else android()
    rows = {}
    invalid = 0
    for row in raw.get("apps", []):
        try:
            engine, target = row["engine"], row["target"]
            if engine not in SOURCES[source]:
                raise ValueError("unexpected engine")
            if engine == "android":
                app_id = valid_id(PACKAGE, target)
            else:
                app_id = valid_flatpak_ref(target).split("/")[1]
            name = row.get("name", app_id)
            if (not isinstance(name, str) or not name.strip() or len(name) > 120
                    or any(unicodedata.category(ch) in ("Cc", "Cf", "Cs") for ch in name)):
                name = app_id[:120]
            rows[(engine, target)] = {"engine": engine, "target": target, "name": name}
        except (KeyError, TypeError, ValueError):
            invalid += 1
    ordered = sorted(rows.values(), key=lambda r: (r["name"].casefold(), r["engine"], r["target"]))
    return {"source": source, "status": raw["status"], "apps": ordered[:MAX_CANDIDATES],
            "limited": len(ordered) > MAX_CANDIDATES, "invalid_count": invalid + raw.get("invalid_count", 0),
            "sources": raw.get("sources", {}), "verification": "reported-only"}


def register_discovered(store, source, engine, target, *, query=discover):
    if source not in SOURCES or engine not in SOURCES[source]:
        raise CompatError("지원하는 탐색 후보를 선택해 주세요.")
    # Requery before registration; a stale displayed candidate is not an
    # installation claim. Exact installation scope/branch/arch is preserved.
    current = query(source)
    row = next((r for r in current["apps"] if r["engine"] == engine and r["target"] == target), None)
    if row is None:
        raise CompatError("탐색 후보가 변경되었거나 조회할 수 없습니다. 다시 탐색해 주세요.")
    return store.add(row["name"], engine, target, reuse_existing=True)
