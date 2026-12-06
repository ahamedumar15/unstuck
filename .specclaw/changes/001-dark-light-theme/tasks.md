# Tasks: Dark and Light theme switching

**Change:** 001-dark-light-theme
**Created:** 2026-12-06
**Total Tasks:** 9

## Summary

Five waves, small and in order:
1. Take the Dark baseline screenshots before touching code.
2. Build the foundation: setting and palettes.
3. Add the switching engine and the Settings control.
4. Make every component and page re-themable.
5. Prove it: switching tests, docs, full suite, Dark pixel check and Light review.

Each wave ends with its own tests green before the next one starts.

## Tasks

### Wave 1 — Baseline (no repo changes)

- [x] `T1` — Capture Dark baseline screenshots from `main`
  - Files: none in the repo; a script and PNGs in the session scratchpad
  - Estimate: small
  - Kind: test
  - Notes: build the app offscreen with demo mode and fixed fake data. Grab every page, the chat popup and
    the launcher at a fixed size. Re-run the same script after T7 for AC-7. Record the baseline test-suite
    result on `main` as well, including whether `test_device_health_shows_live_data` still fails.

### Wave 2 — Foundation

- [x] `T2` — Theme setting in config
  - Files: `app/config.py`, `tests/test_config.py`
  - Estimate: small
  - Kind: impl
  - Notes: `ThemeMode` (system/light/dark); `theme` field defaulting to `SYSTEM`; an unknown value falls
    back to `SYSTEM` (mirrors `launcher_mode`); add to `USER_EDITABLE_FIELDS`. Tests cover AC-1 and AC-2.
- [x] `T3` — Palettes, tokens and stylesheet rules
  - Files: `app/ui/styles/theme.py`, `tests/test_theme.py`, `tests/conftest.py`
  - Estimate: medium
  - Kind: impl
  - Depends: T2
  - Notes:
    - Add `on_accent`, `toggle_off`, `DARK_PALETTE` (today's values exactly), `LIGHT_PALETTE` (design.md
      table), `ThemeColor`, the `PALETTE` proxy, `resolve`, `set/active_palette`, and `effective_theme`;
      `tint` resolves tokens.
    - Add global rules for the styles moving out of components, using object names that already exist
      (`ActionCard`, `Blocked`, `TicketOffer`, `VoiceBar`, `VoicePanel`, `CompareTable`,
      `VerificationPanel`, `Bubble`, Device Health `QDialog`).
    - Add the autouse Dark-restore fixture.
    - Tests: AC-6 (pure part), AC-7 (palette pin), AC-8.

### Wave 3 — Switching engine and control

- [x] `T4` — ThemeManager and startup wiring
  - Files: `app/ui/styles/theme_manager.py` (new), `app/main.py`, `app/ui/shell.py`, `app/ui/icons.py`,
    `app/ui/components/chart.py`
  - Estimate: medium
  - Kind: impl
  - Depends: T3
  - Notes:
    - Apply in the order given in design.md; follow `SETTINGS_CHANGED` when theme changes, and
      `colorSchemeChanged` only in `system` mode.
    - Style hints can be injected for tests. Skip deleted widgets during the walk.
    - In `icons.py`: resolve the default colour per call, and add `set_themed_icon` and cache clearing.
    - In `chart.py`: `LineChart.apply_theme`.
    - Startup applies the theme before `AppShell`. The manager is disposed on quit.
- [x] `T5` — Appearance card on Settings
  - Files: `app/ui/pages/settings_page.py`, `tests/test_settings_appearance.py` (new)
  - Estimate: small
  - Kind: impl
  - Depends: T2
  - Notes: Theme combo (Match Windows / Light / Dark) with an accessible name, wired into `form_values`,
    `refresh`, the dirty signals and the widget block list. Tests: AC-3.

### Wave 4 — Re-themable components and pages

- [x] `T6` — Components
  - Files: `app/ui/components/` `common.py`, `badges.py`, `banner.py`, `card.py`, `stat_card.py`,
    `chat.py`, `agent_steps.py`, `ticket_offer.py`, `voice_bar.py`, `voice_mode_panel.py`,
    `action_card.py`, `verification_panel.py`, `toggle.py`, `voice_orb.py`, `state_view.py`,
    `sidebar.py`; `app/ui/launcher.py`, `app/ui/chat_popup.py`
  - Estimate: large
  - Kind: refactor
  - Depends: T3, T4
  - Notes:
    - Rule: any component that keeps a colour calls `resolve()` inside `apply_theme()`, the constructor
      calls `apply_theme()`, and painted widgets resolve at paint time.
    - Add `IconLabel`. Every `"#ffffff"` becomes `PALETTE.on_accent`.
    - No layout, text or behaviour changes.
- [x] `T7` — Pages
  - Files: `app/ui/pages/device_health_page.py`, `productivity_page.py`, `tickets_page.py`,
    `assistant_page.py`, `overview_page.py`
  - Estimate: medium
  - Kind: refactor
  - Depends: T6
  - Notes:
    - Device Health dialog background via a stylesheet rule; disk usage bar and faint values via
      `apply_theme`.
    - Tickets: the detail `QTextDocument` is re-rendered in `apply_theme`.
    - Send-button icon via `set_themed_icon`.

### Wave 5 — Prove it

- [x] `T8` — Switching tests and the literal guard
  - Files: `tests/test_theme_switching.py` (new), `tests/test_theme.py`
  - Estimate: medium
  - Kind: test
  - Depends: T4, T5, T6, T7
  - Notes:
    - AC-4: build the dashboard with all pages and the popup (hidden), save `light`, scan the stylesheets of
      every live widget for Dark-only values, then save `dark` and scan the reverse. Also check icons and
      chart pens, and that the objects are the same.
    - AC-5: state is kept. AC-6: a fake Windows scheme change. AC-9: the literal guard.
- [x] `T9` — Docs, full suite and visual verification
  - Files: `README.md`, `docs/ARCHITECTURE.md`
  - Estimate: small
  - Kind: docs
  - Depends: T8
  - Notes:
    - One line in the README settings / "Using the app", and one in ARCHITECTURE's UI structure.
    - Run the full suite (AC-10) and check the diff scope.
    - Re-run the T1 script in Dark and compare pixels with the baseline (AC-7).
    - Run it in Light and review every screenshot (AC-11).
    - Results go to verify-report.md during `/specclaw:verify`.

---

## Legend

- `[ ]` Pending
- `[~]` In Progress
- `[x]` Complete
- `[!]` Failed
- `[>]` Deferred — correctly blocked on a sibling change, not incomplete through any fault of its own; excluded from the incomplete-task count that gates `verify`

**Task format:**
```
- [ ] `T<n>` — <title>
  - Files: <files to create/modify>
  - Estimate: small | medium | large
  - Kind: docs | test | config | refactor | impl | migration   (optional; hints the build subagent's role, tools, and model)
  - Depends: <task ids> (if any)
  - Notes: <additional context>
  - Deferred-Reason: <why this can't be built yet>            (required when marker is `[>]`)
  - Deferred-Blocked-On: <sibling change name, if known>      (optional; free text, not a structured link)
```
