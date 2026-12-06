# Verification Report: 001-dark-light-theme

**Verdict:** PASS
**Verified:** 2026-12-06 (re-verification after the NFR-5 target change)
**Verifier:** Sonnet 5.5, plus orchestrator measurements

All 11 acceptance criteria pass, and no code defects were found. NFR-5 was changed by the developer from under 1 s to under 2.5 s (spec.md Notes, *Decision: NFR-5 target*), and it passes at that target. The local review loop runs after the first commit, and its result is recorded at the end of this report.

## Acceptance Criteria
- AC-1: pass
  - `tests/test_config.py::test_theme_defaults_to_match_windows_and_tolerates_unknown_values` checks the SYSTEM default, `"theme"` in `USER_EDITABLE_FIELDS`, and that an unknown value (`"purple"`) falls back to SYSTEM.
- AC-2: pass
  - `tests/test_config.py::test_saved_theme_survives_a_restart`: after `update_preferences({"theme":"light"})`, a restarted context loads LIGHT.
  - `test_a_saved_theme_is_applied_at_start_before_any_window`.
  - In production, `app/main.py:99-103` applies the theme after `bootstrap()` and before `AppShell` is built.
- AC-3: pass
  - `tests/test_settings_appearance.py::test_theme_choice_shows_saves_and_discards` checks:
    - the options and the accessible name "Theme";
    - that Save is enabled on change;
    - that Discard restores the saved value;
    - that Save emits `SETTINGS_CHANGED` with `changed == ["theme"]` and persists `"dark"`.
- AC-4: pass
  - `tests/test_theme_switching.py::test_dark_to_light_and_back_updates_every_widget_in_place` switches through Settings → Save, with all pages built and the popup open with a diagnosis and fix card. It checks:
    - the app stylesheet;
    - that no Dark-only value is left in any widget stylesheet;
    - that every themed icon is re-rendered;
    - that the chart axis pens are recoloured;
    - that the windows, popup, launcher and pages are the same objects after the switch;
    - that switching back reverses everything.
  - The toggle repaint test covers painted widgets.
- AC-5: pass
  - `test_switching_keeps_what_the_user_was_doing`: the current page, the chat widgets and an unsaved Settings field all survive a switch.
  - Caveat: the chat is compared by its widgets, not by message text.
- AC-6: pass
  - `test_effective_theme_follows_windows_only_for_match_windows`.
  - `test_match_windows_follows_windows_and_explicit_choices_do_not`, which simulates Windows changes with a fake `QStyleHints`.
  - Not checked on a real Windows desktop.
- AC-7: pass
  - `test_dark_palette_is_the_original_look_unchanged` pins all 20 original Dark values.
  - Dark screenshots (`shots/dark/`) match the pre-change baseline pixel for pixel. The only differences are times and live values, and the new Appearance card at the end of Settings (reports/T9.md).
- AC-8: pass
  - `test_light_text_colours_meet_wcag_aa_on_every_surface` and `test_light_buttons_pills_and_toggle_are_readable` both compute WCAG contrast ratios.
- AC-9: pass
  - `test_no_colour_literals_outside_the_theme_module`.
  - A separate grep for `#rrggbb` and `rgb(` finds no matches outside `styles/theme.py`.
- AC-10: pass
  - Full suite at verify: 1168 passed, 1 skipped, 1 failed. After the review fixes (77e4503): 1252 passed, 1 skipped, 1 failed, the same failure. The failure is `tests/test_ui.py::test_device_health_shows_live_data`, which fails identically on the unmodified branch base `faf8231`. That commit was `origin/main` at verification time, so the failure was there before this change. After `origin/main` moved on, the same failure was also confirmed on unmodified `e8e4389`.
  - `git diff HEAD --stat` on app/core, monitoring, ai, actions, tickets, privacy and voice logic is empty.
  - `git diff main` lists files only because the local `main` branch is behind `origin/main`.
- AC-11: pass
  - The Light screenshots are now saved in `shots/light/` (fresh start) and `shots/light_live/` (switched live from Dark). Every page, the popup with a diagnosis and fix card, and both launcher states were viewed. All are readable, with no Dark leftovers.
  - The live and fresh sets differ only in sample data and the focus ring.

## Spec requirements outside the ACs
- **NFR-5 (switch under 2.5 s; was 1 s before verify): PASS**
  - **Test conditions:**
    - Every page built and the chat popup open with a diagnosis, about 1,081 live widgets.
    - Intel i5-1135G7 laptop.
    - Qt's pending widget deletions processed between switches, as the real event loop does.
    - Script: `shots/time_switch.py`, run with `QT_QPA_PLATFORM=windows` (real desktop) or `QT_QPA_PLATFORM=offscreen`.
  - **Final runs, 10 switches each:**
    - Real desktop, 3 runs: 1.375–1.52 s.
    - Offscreen, 3 runs: 1.607–1.769 s.
  - **Earlier the same day, under heavier machine load:**
    - Real desktop: 1.61–2.14 s over 20 switches.
    - Offscreen: 1.94–2.33 s over 30 switches.
    - The slowest realistic switch was 2.33 s, which is under 2.5 s.
  - **An earlier invalid measurement (up to 3.2 s) was discarded:** that loop did not process pending deletions, so the widget count grew to 1,401–1,721. The count is constant at 1,081 per switch once deletions are processed, so there is no leak.
  - **Where the time goes (cProfile):**
    - Qt re-applying the global stylesheet: about 1.7 s.
    - Repaint: about 0.4 s.
    - Theme code: under 0.1 s.
  - Nothing is re-themed on a timer or poll.
- **NFR-6:** holds. The inline styles that stay on widgets are rebuilt by each widget's `apply_theme()`.

## Commands
| Command | Exit |
|---|---|
| `.venv312/Scripts/python.exe -m pytest -q -p no:cacheprovider` (full suite) | 1 (only the failure that also happens on `HEAD`) |
| `QT_QPA_PLATFORM=offscreen .venv312/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_theme.py tests/test_theme_switching.py tests/test_settings_appearance.py tests/test_config.py` | 0 (57 passed at verify; 141 after the review fixes) |
| `.venv312/Scripts/python.exe -m compileall -q app tests` (ruff is not installed, so no style lint) | 0 |
| Pre-existing failure check: the failing test run on clean worktrees of `HEAD` and of local `main` | 1 on both |
| Switch timing: `shots/time_switch.py` (6 final runs, 60 switches, all under 2.5 s) | 0 |

- Build: not configured.
- E2E: not configured — no e2e evidence.
- Code review (`workflow.code_review`): off.
- Local review (`specclaw-review`): ran after the first commit. The result is under *Local review* below.

## Screenshots
- `.specclaw/changes/001-dark-light-theme/shots/dark/`: Dark after the change. It matches the pre-change baseline.
- `.specclaw/changes/001-dark-light-theme/shots/light/`: Light from a fresh start.
- `.specclaw/changes/001-dark-light-theme/shots/light_live/`: Light after a live switch from Dark.
- `.specclaw/changes/001-dark-light-theme/shots/capture.py` and `compare.py`: how the screenshots were taken and compared.

## Other notes (not failures)
- Real Windows title-bar theming and real Windows colour-scheme events need a manual check on a desktop session.
- The `--background` start path is not tested end to end through `main.py`. In the code, the theme is applied before `AppShell` is built, so before the launcher and tray exist.

## Summary
**Passed:** 11/11 acceptance criteria, plus NFR-5 at the revised 2.5 s target
**Failed:** 0
**Verdict:** PASS

## Local review (specclaw-review)

**Review: ESCALATE — 11 rounds (Sonnet rounds, Opus final passes), 0 blockers in every round.**

- **Fixes:** the review findings were fixed in four commits on this branch: 2f88f03, 1647054, 5b70589 and 77e4503. Each fix has a regression test that fails without it.
- **Why the verdict is not clean:** the remaining findings are recorded in `follow-ups.md` (triage tables) and `design.md` decision 1. Each is one of:
  - **an accepted design rule:** a `str` colour token keeps the colour it was created with underneath, so stored tokens are resolved before Qt or plain-string APIs;
  - **deferred:** guard-test coverage for code shapes the app does not use;
  - **not applicable:** icon surfaces the app does not have;
  - **a false positive:** `_DiskRow._percent`.
- **Decision:** the developer stopped the review loop after a final bounded round (2026-12-06). No remaining finding is a defect in the app as it runs today.
- **After the fixes:** the full suite gives 1252 passed, 1 skipped, and the pre-existing failure. The theme tests give 141 passed. The real-desktop switch takes 1.42–1.59 s. Dark screenshots are pixel-identical outside time-dependent text.
