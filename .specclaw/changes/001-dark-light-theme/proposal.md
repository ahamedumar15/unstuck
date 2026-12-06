# Proposal: Dark and Light theme switching

**Created:** 2026-12-06
**Status:** 🟡 Draft

## Problem

Unstuck has only one look: a dark charcoal theme. Users who work in bright offices, or who use Windows
in Light mode, can't get a light interface. The app also ignores the Windows colour scheme, so it can
clash with the rest of the desktop.

The colours are centralised in `app/ui/styles/theme.py` (`Palette` + `build_stylesheet`), but the
current structure can't switch theme while the app is running:

- About 28 modules import a fixed `PALETTE` object.
- About 30 widgets bake palette colours into inline `setStyleSheet(f"...")` strings when they are built.
- `STATE_COLORS` / `VERDICT_STYLE` are fixed when their module loads.
- Icons are cached and coloured once (`icons.icon`, qtawesome).
- pyqtgraph chart pens are set once, on import and in `LineChart.__init__`.

The current white-on-`#4c8dff` button text is about 3.3:1 contrast, so an accessible light theme needs
its own accent colours, not inverted ones.

## Proposed Solution

- **Two palettes:**
  - `DARK_PALETTE` holds today's values exactly; a snapshot test pins them.
  - `LIGHT_PALETTE` is a new, professional light theme: off-white page, white cards, soft grey borders,
    near-black text, a deeper accent, and darker status colours, all meeting WCAG AA contrast.
- **Keep `PALETTE` working:** it becomes a read-only proxy for the *active* palette, so every existing
  `PALETTE.x` use keeps working and colours read at paint time follow the theme.
- **New `ThemeManager`** (`app/ui/styles/theme_manager.py`, QObject):
  - It works out the effective theme from the `theme` setting: `system` / `light` / `dark`.
  - `system` follows Windows via `QStyleHints.colorScheme()`, falls back to Dark when Windows reports
    no scheme, and follows `colorSchemeChanged` live.
  - On a change it rebuilds the app stylesheet, sets Qt's colour scheme and Fusion `QPalette` (title
    bars, dialogs, message boxes), clears the icon cache, updates the pyqtgraph defaults, and emits
    `theme_changed`.
- **Inline styles:**
  - Fixed ones move into the global stylesheet as object-name/property rules, the approach `theme.py`'s
    docstring already describes.
  - Data-driven ones (state badges, usage bars, verdict/delta colours, agent-step marks) keep their
    meaning and re-apply it on `theme_changed`.
  - Icons set once and chart axes re-apply on `theme_changed` too.
- **Setting:** a new `theme` setting (`ThemeMode`, default `system`).
  - It is added to `USER_EDITABLE_FIELDS`, with an optional `UNSTUCK_THEME` environment variable.
  - It is saved through the existing `orchestrator.update_preferences` store, so it persists across
    restarts.
  - The theme is applied at startup before any window is built, so the wrong theme never flashes.
- **Settings page:** a new **Appearance** card with a "Theme" dropdown: Match Windows / Light / Dark.
  The theme applies when the user clicks **Save changes**, through `SETTINGS_CHANGED`. Open windows,
  including the chat popup and floating icon, update in place with no restart.

## Scope

### In Scope
- The `theme` setting (config, persistence, environment variable) and the Appearance card on Settings
- Dark palette identical to today's; new accessible Light palette
- `ThemeManager`: live switching and following Windows
- Re-theming every UI surface:
  - main window, sidebar, pages and cards;
  - dialogs and message boxes, menus and tooltips, toasts;
  - chat popup and floating launcher;
  - charts, icons, badges, verification panel, voice panels;
  - custom-painted widgets (toggle, voice orb, state view, grip)
- Tests: palette snapshot, contrast checks, config/persistence, live switching, Match Windows,
  Settings round-trip, hard-coded colour guard
- README: one line in Configuration and one in Using the app

### Out of Scope
- Any change to monitoring, diagnosis, AI/agent, actions, tickets, privacy or voice behaviour
- Layout, spacing, font or text changes
- A second switch in the sidebar, tray or chat popup
- Extra themes (high contrast, custom accents) or per-window themes
- Re-designing the floating launcher's blue disc. It is the brand mark and stays the same in both themes.
- New dependencies

## Impact

- **Size:** architectural (spike / bounded / architectural)
  - It adds a new subsystem, the `ThemeManager` and active-palette proxy.
  - Every UI component will depend on it from now on.
- **Files affected:** ~22 (estimated)
  - `config.py`, `main.py`, `shell.py`, `styles/theme.py`, the new `styles/theme_manager.py`,
    `icons.py`, `settings_page.py`;
  - about 12 component/page files with inline styles;
  - `README.md` and new or updated tests.
- **Complexity:** medium (small / medium / large)
- **Risk:** medium (low / medium / high)
  - The change touches many UI files.
  - A palette snapshot test, an unchanged layout and the full UI test suite limit the risk.

## Open Questions

- **Branch:** this feature should not go on the privacy PR branch (`fix/cloud-ai-process-name-privacy`,
  PR #5). Build on a new `feature/dark-light-theme` branch from `main`, or from the PR #5 branch until
  it merges?
- `.specclaw/changes/eval` holds the plugin's eval journal and is not a change. I recommend **not**
  renumbering it to `001-eval`.
- Known pre-existing failure, not part of this change: `tests/test_ui.py::test_device_health_shows_live_data`.

---

**To proceed:** Review this proposal and approve to begin planning.
