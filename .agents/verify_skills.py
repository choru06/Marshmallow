#!/usr/bin/env python3
"""Verify the checked-in skill snapshot and its agent aliases, without network access."""

import hashlib
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]


def verify():
    manifest = json.loads((ROOT / ".agents/skills.lock.json").read_text(encoding="utf-8"))
    errors = []
    expected_files = set()
    skills_root = ROOT / ".agents/skills"
    for name, skill in manifest["skills"].items():
        directory = skills_root / name
        entry = directory / "SKILL.md"
        try:
            content = entry.read_text(encoding="utf-8")
            frontmatter = content.split("---", 2)[1] if content.startswith("---\n") else ""
            if not re.search(r"^name: " + re.escape(name) + r"\s*$", frontmatter, re.MULTILINE):
                errors.append(f"{name}: missing or mismatched frontmatter name")
            if not re.search(r"^description: \S", frontmatter, re.MULTILINE):
                errors.append(f"{name}: missing description")
        except (OSError, UnicodeError, IndexError) as exc:
            errors.append(f"{name}: cannot read SKILL.md: {exc}")
        if not (directory / "LICENSE.txt").is_file():
            errors.append(f"{name}: missing LICENSE.txt")
        for relative, record in skill["files"].items():
            path = directory / relative
            expected_files.add(path)
            try:
                if path.is_symlink() or not path.is_file():
                    errors.append(f"{name}/{relative}: expected a regular file")
                    continue
                actual = hashlib.sha256(path.read_bytes()).hexdigest()
                if actual != record["sha256"]:
                    errors.append(f"{name}/{relative}: SHA-256 mismatch")
            except OSError as exc:
                errors.append(f"{name}/{relative}: {exc}")
        for alias in manifest["alias_roots"]:
            link = ROOT / alias / name
            if not link.is_symlink() or link.readlink().is_absolute() or link.resolve() != directory:
                errors.append(f"{alias}/{name}: expected a relative symlink to the canonical skill")
    actual_files = {p for p in skills_root.rglob("*") if p.is_file() or p.is_symlink()}
    for path in sorted(actual_files - expected_files):
        errors.append(f"unrecorded file: {path.relative_to(ROOT)}")
    names = set(manifest["skills"])
    for relative in [".agents/skills", *manifest["alias_roots"]]:
        folder = ROOT / relative
        if not folder.is_dir():
            errors.append(f"missing skill directory: {relative}")
            continue
        if {p.name for p in folder.iterdir()} != names:
            errors.append(f"{relative}: skill inventory differs from the lock file")
    if errors:
        print("Skill verification failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    print(f"Verified {len(names)} skills, {len(expected_files)} files, "
          f"and {len(names) * len(manifest['alias_roots'])} relative aliases.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(verify())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Cannot verify skill manifest: {exc}", file=sys.stderr)
        raise SystemExit(1)
