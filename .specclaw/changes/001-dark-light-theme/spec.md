# Spec: Dark and Light theme switching

**Change:** 001-dark-light-theme
**Created:** 2026-12-06
**Status:** 🟡 Draft

## Overview

Users can choose a Light or Dark look for every Unstuck surface, or let Unstuck match Windows.

- **Dark** is today's look, unchanged.
- **Light** is a new palette designed to meet accessible contrast.
- The choice is made on the Settings page, takes effect when **Save changes** is clicked, updates every
  open window without a restart, and is remembered across restarts.
- First-time users get **Match Windows**. If Windows does not report a colour scheme, they get **Dark**.

## Requirements

### Functional Requirements

- **FR-1 — Theme setting.** `Settings` gains `theme: ThemeMode`, with values `system` (Match Windows),
  `light` and `dark`.
  - The default is `system`.
  - The field is in `USER_EDITABLE_FIELDS`.
  - An unknown saved value falls back to `system` without raising, the same way `launcher_mode` behaves.
- **FR-2 — Persistence.** The setting is saved through the existing `orchestrator.update_preferences`
  store. On the next launch the saved value is used before any window is shown.
- **FR-3 — Settings control.** A new **Appearance** card on the Settings page holds a "Theme" dropdown
  with the options *Match Windows*, *Light* and *Dark*, and an accessible name.
  - Changing the dropdown marks the page as having unsaved changes.
  - **Discard** restores the saved value.
  - **Save changes** saves it.
- **FR-4 — Apply on save.** Saving a different theme re-themes the running app at once, with no restart.
  - Covered surfaces:
    - main window: sidebar, all six pages, cards;
    - chat popup and floating launcher;
    - tray menu and other menus, tooltips, toasts;
    - dialogs (including the Device Health close dialog), message boxes and native title bars;
    - charts, icons, pills and badges, banners, stat cards;
    - action, diagnosis, verification, ticket and voice components;
    - custom-painted widgets: toggle, voice orb, loading spinner, resize grip, launcher.
  - Widgets are updated in place, not rebuilt. Open chats, running verifications, form contents, scroll
    position and the current page are kept.
- **FR-5 — Match Windows.**
  - With `system`, the effective theme is Light when Windows reports Light, and Dark when Windows reports
    Dark or Unknown.
  - While `system` is selected, a change of the Windows scheme re-themes the running app.
  - With an explicit `light` or `dark`, Windows changes are ignored.
- **FR-6 — Dark is unchanged.** Every colour Dark Mode shows is identical to today's.
- **FR-7 — Light palette.** A purpose-designed palette, not an inversion:
  - off-white page background, white cards, soft grey borders, near-black text;
  - a deeper blue accent and darker status colours (ok, warning, error, neutral, demo) and violet;
  - the same token names as Dark.
- **FR-8 — Widgets created later.** Anything created after a switch (a new chat message, a new card, a
  dialog) is created in the active theme.

### Non-Functional Requirements

- **NFR-1 — Accessibility (WCAG 2.1 AA), Light theme:**
  - `text`, `text_muted`, `text_faint` and every status colour used as text: ≥ 4.5:1 on `bg`, `surface`
    and `surface_alt`;
  - button text (`on_accent`) on `accent`: ≥ 4.5:1;
  - pill text on its own 16 % tint over `surface`: ≥ 4.0:1, which is at least as readable as Dark's pills
    today;
  - the toggle's off track (`toggle_off`) on `surface`: ≥ 3:1, the threshold for non-text UI (WCAG 1.4.11).
- **NFR-2 — No layout change.** Only colours change between themes. Geometry, spacing, fonts and text are
  identical.
- **NFR-3 — No unrelated change.** Monitoring, diagnosis, AI/agent, actions, verification logic, tickets,
  privacy and voice behaviour are untouched. `app/core` stays Qt-free (docs/ARCHITECTURE.md: "The core
  never imports Qt").
- **NFR-4 — No new dependencies.** Use only PySide6 6.12, pyqtgraph and qtawesome.
- **NFR-5 — Performance.** A theme switch finishes in under **2.5 s** on a typical laptop with the
  dashboard (every page built) and the chat popup open with a diagnosis. Nothing is re-themed on a timer or
  poll. The target was 1 s until verify; see *Decision: NFR-5 target* in Notes.
- **NFR-6 — Single source of truth.** No colour literals in `app/ui` outside `app/ui/styles/theme.py`.

## Acceptance Criteria

Each criterion must pass for the change to be considered complete.

- **AC-1 (FR-1):** `Settings().theme == ThemeMode.SYSTEM`; `"theme" in USER_EDITABLE_FIELDS`; a saved
  value of `"purple"` loads as `ThemeMode.SYSTEM`.
- **AC-2 (FR-2):** after `update_preferences({"theme": "light"})`, a fresh `load_settings` on the same data
  folder returns `ThemeMode.LIGHT`.
- **AC-3 (FR-3):** the Settings dropdown shows the three options. Selecting one enables Save. Discard
  restores the saved value. Save calls `update_preferences` with `{"theme": <value>}`.
- **AC-4 (FR-4, FR-8):** with the dashboard (all pages built) and chat popup open, saving `light`:
  - makes the application stylesheet equal `build_stylesheet(LIGHT_PALETTE)`;
  - leaves no widget whose `styleSheet()` contains a Dark-only colour value;
  - re-applies every themed icon;
  - repens chart axes with Light colours.

  Saving `dark` again reverses all of this, checked the same way for Light-only values. The main window,
  chat popup and page objects are the *same objects* before and after.
- **AC-5 (FR-4):** state survives a switch: the current page, a chat message in the popup, and an
  unsaved text field on Settings other than theme.
- **AC-6 (FR-5):** `effective_theme(SYSTEM, Light) == light`, `(SYSTEM, Dark) == dark`,
  `(SYSTEM, Unknown) == dark`, and `LIGHT`/`DARK` ignore the scheme. A simulated Windows scheme change
  re-themes the app with `system` and does nothing with `light` or `dark`.
- **AC-7 (FR-6):**
  - `DARK_PALETTE` equals today's 20 values exactly, pinned in a test.
  - Offscreen screenshots of every page, the chat popup and the launcher, taken in Dark on `main` before
    the change and on this branch after it, match pixel for pixel. The tolerance is only for
    anti-aliasing, and any difference is investigated and reported.
- **AC-8 (NFR-1):** a contrast test computes the WCAG ratios in NFR-1 for `LIGHT_PALETTE`, and all pass.
- **AC-9 (NFR-6):** a guard test finds no `#rrggbb` / `rgb(` literals in `app/ui/**/*.py` outside
  `styles/theme.py`.
- **AC-10 (NFR-3):** the full test suite passes, apart from the known pre-existing failure
  `tests/test_ui.py::test_device_health_shows_live_data`, if it still fails on `main`.
  `git diff main --stat` shows no files under `app/core`, `app/monitoring`,
  `app/diagnosis`, `app/ai`, `app/agent`, `app/actions`, `app/tickets`, `app/verification` or
  `app/voice`.
- **AC-11 (FR-7, NFR-2):** Light screenshots of every page, the chat popup and the launcher are reviewed
  and attached to verify-report.md. No unreadable text, invisible borders or dark-theme leftovers.

## Edge Cases

- **Windows reports Unknown** (older Windows, Qt can't tell): Dark.
- **The Windows scheme changes while the user has an explicit theme:** ignored.
- **Saving other settings without changing theme:** no re-theme, which avoids flicker.
- **Theme saved while the popup is hidden or the dashboard is closed to the tray:** hidden widgets are
  re-themed too and look right when next shown.
- **Background start (`run.py --background`):** the theme is applied before the launcher and tray appear.
- **Demo mode and red-alert glow:** the demo amber and alert red follow the active palette. The glow
  animation keeps running across a switch.
- **A widget deleted during a switch** (for example a chat bubble being removed): skipped safely, with no
  crash.
- **Native Windows file dialog** (ticket export): drawn by Windows and follows the Windows scheme, not
  Unstuck's. This is documented as a limitation.
- **The saved preference store can't be written:** the existing `update_preferences` error path shows the
  error, and the theme does not change.

## Dependencies

- PySide6 6.12: `QStyleHints.colorScheme()`, `setColorScheme()`, `unsetColorScheme()` and
  `colorSchemeChanged`. All are confirmed present in the project venv.
- Existing `orchestrator.update_preferences` / `SETTINGS_CHANGED` event, and `PreferencesRepository`.
- No other change depends on this one, and it depends on no other change.

## Notes

- **Assumption (simplicity):** no `UNSTUCK_THEME` environment variable. The proposal listed it as
  optional. `theme` is a preference-only setting, like `launcher_mode`, because the Settings page is the
  intended control.
- **Assumption:** the floating launcher's blue disc is the brand mark. It uses each theme's accent, and its
  ring and hairline use each theme's background.
- **Pre-existing, unchanged by FR-6:** Dark's `text_faint` is 3.3–3.9:1 and white-on-accent is 3.2:1,
  below AA for normal text. Preserving Dark exactly was required, so this is reported, not fixed.
- **Decision: NFR-5 target (2026-12-06, approved by the developer at verify).** The target changed from
  under 1 s to under 2.5 s.
  - **Measured:**
    - Real Windows desktop: 1.61–2.14 s over 20 switches.
    - Qt's offscreen backend: 1.94–2.33 s over 30 switches.
  - **Test conditions:**
    - Every page built and the chat popup open with a diagnosis, about 1,080 live widgets.
    - Intel i5-1135G7 laptop.
    - Qt's pending widget deletions processed between switches, as the real event loop does.
  - **Why it takes this long:** about 1.7 s of each switch is Qt re-applying the application-wide
    stylesheet to every widget. Repaint is about 0.4 s. The theme code itself is under 0.1 s. Pausing
    repaints during the switch saved only 0.1–0.2 s.
  - **Why the target was raised, not the design changed:**
    - Switching is an occasional, user-triggered action.
    - The app stays usable, and no user data or open state is lost: open chats, running checks and unsaved
      form input are kept (AC-5).
    - Reworking the approved architecture only to reach the original target would add unnecessary
      complexity and risk.
  - **Why 2.5 s, not 2 s:** 2 s was considered and rejected. The slowest switches measured 2.14 s on the
    real desktop and 2.33 s offscreen.
- Grounding: docs/ARCHITECTURE.md:23 "Dependencies point inward: `ui → core → database`. The core never
  imports Qt". docs/DEPENDENCIES.md:10 qtawesome "Professional icon set… so we don't hand-draw SVGs" (icons
  are re-coloured via qtawesome, not redrawn).
