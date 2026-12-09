# Native startup: reuse the already-built complete theme

Base 91080aca64e8e56641834fd1c80b22386376eee2. The native launcher reads shell preferences, creates AppHost (which resolves fonts, shared JS palette, accessibility/material policies, controls and page motion), then follow_shell registers watchers and immediately reloads. With stable settings the same snapshot is built twice before engine.load. #753/#649/#1736 optimize the cost per build; this change removes the redundant complete build. The shared-JS repair now present in main is retained.

The constructor primes the existing reload key only on the normal launcher path with a successful projected settings read. It canonicalizes absent defaults to exactly the constructor/reload values. The actual battery observation is passed into the first build; source identity and system font are observed before/after. Fallback palette, unavailable/incomplete controls/page motion or unstable/missing resources disable priming. The initial follow_shell still installs watchers, performs a fresh strict settings read, recomputes current battery/font/source identity and applies overrides. Changed inputs rebuild normally; local selectTheme always retires the prime. No persistent cache, no delayed work, no reduced visual quality.

## Evidence

CPython 3.13.5, exact remote/local theme_reload.py FNV-1a fa56b3cd→0fb3aaa1, four guard tests passed using real temporary resource files (defaults, battery and appearance changes, mutation during build, fallback/missing). Existing shared JS/QML code was not executed locally. Added real Qt regression checking zero second _snapshot calls, changed battery and dark mode rebuild, local selection invalidation.

101 alternating samples after five warmup pairs, isolated CPU replay using actual extracted accessible_palette and material_opacity (main base code) on shipped Strawberry light colors and synthetic custom high-contrast inputs. The callback builds only these pure CPU stages; Qt/JS/font/watcher/settings read are not measured. Key generation uses actual local resource stat. Baseline executes the color callback twice, candidate once.

| Fixture | baseline p50/p95/p99 ms | candidate p50/p95/p99 ms |
|---|---|---|
| Shipped light | 0.880880 / 1.234575 / 1.725123 | 0.493330 / 0.765131 / 0.874339 |
| Custom high contrast | 2.775159 / 3.951193 / 4.507762 | 1.455919 / 2.136504 / 2.719346 |

No end-to-end speedup claim. Actual native readiness, Qt regression and CI pending. #1744 changes a separate CLI parsing hunk in __main__.py; #1736 changes core.py. Review concurrent host/theme changes before integration.
