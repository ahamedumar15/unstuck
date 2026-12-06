# Design: Dark and Light theme switching

**Change:** 001-dark-light-theme
**Created:** 2026-12-06

## Technical Approach

There are two problems:

1. **Choosing the palette.** This is a small, pure decision: setting × Windows scheme → palette.
2. **Getting already-built widgets to show it.** This is the bulk of the work.

Colours today are **resolved when a widget is built**. About 100 call sites pass `PALETTE.x` into a Pill,
`icon_label`, `Banner`, `StatCard`, a module-level colour dict or an f-string stylesheet. There are three
ways to make built widgets switch:

- **Rebuild every window on a switch.** Rejected: it loses chat history, a running verification and form
  input (FR-4).
- **Rewrite stylesheet strings, swapping Dark values for Light.** Rejected: it's fragile, can't re-colour
  icons or painted widgets, and is the "visual workaround" the brief rules out.
- **Chosen: colour tokens that remember their role, and widgets that re-resolve them.** Details below.

**Colour tokens.**
- `PALETTE.ok` returns a `ThemeColor`: a `str` subclass whose value is the current hex and which also
  carries `.role == "ok"`.
- Existing call sites and colour dicts (`STATE_COLORS`, `RISK_COLOR`, `NETWORK_COLORS`, …) stay as written.
- Components that keep a colour call `resolve(color)` when they (re)style, so a token becomes the
  *current* value of its role. A plain hex string is returned unchanged.
- Every component that bakes colours in gets an `apply_theme()` method. Its constructor calls it once, and
  the theme manager calls it again on a switch.

**Applying a switch.** `ThemeManager.apply()` does this, in order:
1. Swap the active palette.
2. Rebuild the app stylesheet.
3. Set Qt's colour scheme. That moves the Fusion palette and the Windows title bars.
4. Clear the icon cache and update the pyqtgraph defaults.
5. Walk `QApplication.allWidgets()`, call `apply_theme()` on widgets that define it, re-apply icons tagged
   with the `themeIcon` property, and `update()` every widget so painted widgets repaint.

Walking the live widget list, not connecting a signal per widget, means:
- there are no connections to clean up when widgets are deleted;
- a deleted widget can't be called;
- widgets created later need nothing extra, because they are built from the active palette (FR-8).

## Architecture

```
Settings page ──Save──► orchestrator.update_preferences({"theme": …})   (existing path, persists)
                                   │ publishes SETTINGS_CHANGED{changed:[…]}
                                   ▼
QStyleHints.colorSchemeChanged ──► ThemeManager (app/ui/styles/theme_manager.py, QObject)
                                   │ effective_theme(mode, scheme) → DARK_PALETTE | LIGHT_PALETTE
                                   ▼
            theme.set_active_palette(p) ─► PALETTE proxy now reads p
            app.setStyleSheet(build_stylesheet(p))
            styleHints().setColorScheme(Dark|Light)  /  unsetColorScheme() for Match Windows
            icons.icon.cache_clear(); pg.setConfigOptions(foreground=…)
            for w in QApplication.allWidgets():
                w.apply_theme()  if defined
                re-set icon      if w has property "themeIcon"
                w.update()
```

- **Startup:** `run_gui` creates the `ThemeManager` right after `bootstrap()` and calls `apply()` *before*
  `AppShell` is built, so the first frame is already in the right theme. Today `app.setStyleSheet` runs
  before bootstrap; it moves to just after.
- **Ownership:** the manager is parented to the `QApplication`, and it unsubscribes from the event bus in
  `AppShell.quit()`'s shutdown path through `dispose()`.
- **Layering:** `app/core` is not touched. `ThemeMode` lives in `app/config.py` next to `LauncherMode`, and
  everything Qt-related stays in `app/ui`.

## File Changes Map

| File | Action | Description |
|------|--------|-------------|
| `app/config.py` | modify | `ThemeMode` StrEnum; `theme` field (default `SYSTEM`) with an unknown → `SYSTEM` validator; add to `USER_EDITABLE_FIELDS` |
| `app/ui/styles/theme.py` | modify | Add `on_accent`, `toggle_off` tokens; `DARK_PALETTE` (= today), `LIGHT_PALETTE`; `ThemeColor`, `PALETTE` proxy, `resolve`, `set_active_palette`/`active_palette`, `effective_theme`; `tint` resolves tokens; new property/object-name rules for styles moved out of components |
| `app/ui/styles/theme_manager.py` | create | `ThemeManager`: work out the effective theme, apply it, follow Windows, re-theme live widgets |
| `app/main.py` | modify | Create the manager after bootstrap and apply before building `AppShell` |
| `app/ui/shell.py` | modify | Hold the manager reference; dispose it on quit |
| `app/ui/icons.py` | modify | Resolve the default icon colour per call; `set_themed_icon(widget, name, color)` tags the widget for re-icon |
| `app/ui/components/common.py` | modify | `icon_label` → `IconLabel` with `apply_theme`; `button(icon_name=…)` uses `set_themed_icon`; `"#ffffff"` → `PALETTE.on_accent` |
| `app/ui/components/badges.py` | modify | `Pill`, `StatusBadge`: keep the token, `apply_theme` re-resolves |
| `app/ui/components/banner.py`, `card.py`, `stat_card.py`, `chat.py`, `agent_steps.py`, `ticket_offer.py`, `voice_bar.py`, `voice_mode_panel.py`, `action_card.py`, `verification_panel.py`, `chart.py` | modify | Move inline styles into `apply_theme()` (resolving tokens) or into global stylesheet rules; `LineChart.apply_theme` repens axes and curve |
| `app/ui/components/toggle.py`, `voice_orb.py`, `state_view.py`, `app/ui/launcher.py`, `app/ui/chat_popup.py` | modify | Resolve tokens at paint time (`toggle_off` for the toggle's off track); popup and pin icons via `set_themed_icon` |
| `app/ui/components/sidebar.py` | modify | Ask-button icon via `set_themed_icon` with `on_accent`; status icon via `IconLabel` |
| `app/ui/pages/settings_page.py` | modify | Appearance card + Theme combo; `form_values`, `refresh`, dirty signals |
| `app/ui/pages/device_health_page.py`, `productivity_page.py`, `tickets_page.py`, `assistant_page.py`, `overview_page.py` | modify | Dialog background via stylesheet rule; disk bar and faint values via `apply_theme`; ticket document re-rendered in `apply_theme`; send-button icon via `set_themed_icon` |
| `tests/conftest.py` | modify | Autouse fixture that restores `DARK_PALETTE` after each test (the active palette is process-global) |
| `tests/test_theme.py` | create | Palettes, Dark snapshot, contrast (AC-7, AC-8), tokens/resolve, `effective_theme` (AC-6), literal guard (AC-9) |
| `tests/test_theme_switching.py` | create | Live switch both ways, same objects, state kept, icons/charts, follow Windows (AC-4, AC-5, AC-6) |
| `tests/test_config.py`, `tests/test_settings_desktop_card.py` (or new `tests/test_settings_appearance.py`) | modify / create | AC-1, AC-2, AC-3 |
| `README.md`, `docs/ARCHITECTURE.md` | modify | One line each: the Theme setting; the ThemeManager in "UI structure" |

## Data Model Changes

- There's one new preference key, `theme`, with the value `"system" | "light" | "dark"`. It's stored by
  the existing `PreferencesRepository` like the other `USER_EDITABLE_FIELDS`.
- There's no schema migration, since preferences are key/value. A missing key means the default,
  `system`.

## API Changes

Internal only:
- `theme.ThemeColor`, `theme.resolve(color) -> str`, `theme.set_active_palette(p)`,
  `theme.active_palette()`
- `theme.effective_theme(mode, scheme) -> Palette`, `theme.DARK_PALETTE`, `theme.LIGHT_PALETTE`
- `ThemeManager(app, ctx, style_hints=None)` with `.apply()`, `.dispose()` and a `theme_applied` signal.
  The signal is for tests.
- `icons.set_themed_icon(widget, name, color=None)`, `common.IconLabel`

No external API changes.

## Key Decisions

1. **Tokens (`ThemeColor`), not changing call signatures to role names.**
   - About 100 call sites stay untouched, which keeps the diff and the risk small.
   - The cost is a rule: *components that keep a colour must `resolve()` it when they style*.
   - AC-4's "no Dark-only colour value left in any widget stylesheet after a switch" check enforces that
     rule across the whole live UI.
   - **Review outcome (2026-12-06, approved by the developer).** The local review raised the token design as a
     major three times: a `str` token keeps the colour it was created with underneath. Fixes made:
     - every operation on the token itself, including its arguments and keyword arguments, uses the active
       colour;
     - tokens are unhashable, so a token can never sit in a set or dict and silently go missing after a
       switch;
     - an AST test fails when a stored token reaches a Qt colour call without `resolve()`.
   - **Accepted as a design rule:** code that reads the token's characters itself still sees the old colour.
     That is Qt, `re`, `json`, a plain string's methods (`css.replace(token, x)`, `token in css`) and the items
     of `"sep".join(...)`. Such code must `resolve()` a stored token first; tests/test_theme.py pins the rule.
   - **Rejected alternative:** a token that is not a `str` would remove the rule, but about 130 places that pass
     tokens around would change. That reverses this decision, at a risk not justified by any current defect.
2. **Walk `allWidgets()` on a switch, not a per-widget signal.** No connection lifetimes to manage, and
   deleted widgets are skipped. A switch is rare, so walking ~1–2k widgets once is cheap: the walk took
   under 0.1 s when measured.
   - **Measured at verify:** most of the switch is Qt re-applying the application-wide stylesheet, about
     1.7 s for about 1,080 widgets. A whole switch takes 1.6–2.3 s.
   - **Decision:** NFR-5 was raised to under 2.5 s; the design was not changed. The reasons and test
     conditions are in spec.md, Notes, *Decision: NFR-5 target*.
3. **Use Qt's colour scheme, not a hand-made `QPalette`.**
   - `setColorScheme()` makes Fusion use its own matching palette, and on Windows it also switches title
     bars and native frames.
   - Dark today is drawn by the stylesheet over Fusion, so this changes no Dark colour.
   - For Match Windows the override is removed with `unsetColorScheme()`, so `colorScheme()` and
     `colorSchemeChanged` keep reporting Windows' real value.
4. **Apply on Save through `SETTINGS_CHANGED`** (`"theme" in payload["changed"]`). This uses the existing
   persistence and dirty/discard model, and saving other settings doesn't re-theme.
5. **Two new tokens: `on_accent` (`#ffffff` in both themes) and `toggle_off`.** In Dark, `toggle_off` is
   `#373d49`, today's `border_strong`, so Dark is unchanged. In Light it's a darker grey so the off track
   meets 3:1. This removes the last colour literals from components.
6. **Light palette values** were chosen with a WCAG calculator. The ratios are on surface / bg; full table
   in the contrast test.

   | Token | Light | Ratio |
   |---|---|---|
   | `bg` | `#f5f6f8` | |
   | `surface` | `#ffffff` | |
   | `surface_alt` | `#f6f8fa` | |
   | `surface_hover` | `#eaeef2` | |
   | `border` | `#d8dee4` | |
   | `border_strong` | `#c2c9d1` | |
   | `toggle_off` | `#8c959f` | ≥ 3:1 |
   | `text` | `#1f2328` | 15.8 / 14.6 |
   | `text_muted` | `#4f5761` | 7.3 / 6.8 |
   | `text_faint` | `#626a74` | 5.5 / 5.1 |
   | `accent` | `#1a63d6` | white on it 5.5 |
   | `accent_hover` | `#1756be` | |
   | `accent_pressed` | `#134a9f` | |
   | `violet` | `#6f4fd1` | 5.7 |
   | `ok` | `#1a7f37` | 5.1 / 4.7 |
   | `warning` | `#8a5c00` | 5.8 |
   | `error` | `#c62a33` | 5.6 |
   | `neutral` | `#5f6873` | 5.7 |
   | `demo` | `#8a5c00` | 5.8 |

   `accent_soft` and `violet_soft` are 12 % tints of the Light accent and violet.

## Risks & Mitigations

| Risk | Mitigation |
|---|---|
| A component bakes a colour without `resolve()` and stays Dark after a switch | AC-4 scans every live widget's stylesheet in both directions; Light screenshot review (AC-11) catches icon and painted misses |
| Dark accidentally changes | `DARK_PALETTE` pinned value-by-value; before/after Dark pixel comparison of every page, popup and launcher (AC-7) |
| Process-global active palette leaks between tests | Autouse fixture restores Dark after every test |
| `setColorScheme` behaves differently offscreen or in CI | `ThemeManager` accepts injected style hints; tests use a fake. Real behaviour is checked in the manual Windows test |
| A widget is deleted mid-walk | Guarded with `shiboken6.isValid` / `RuntimeError` skip |
| Hidden-but-alive windows (popup hidden, dashboard in tray) | `allWidgets()` includes hidden widgets; covered in AC-4 by hiding the popup before switching |
| A switch takes about 2 s (Qt re-applies the global stylesheet to every widget) | Accepted: NFR-5 is under 2.5 s. Switching is rare and user-triggered, the app stays usable, and no state is lost. Measured at verify (spec.md Notes) |
| Native file dialog stays in the Windows scheme | Documented limitation; out of scope (drawn by Windows) |

## Grounding sources

- `docs/ARCHITECTURE.md:23`: "Dependencies point inward: `ui → core → database`. The core never imports
  Qt". This is why `ThemeMode` goes in `config.py` and all Qt theming in `app/ui`.
- `docs/ARCHITECTURE.md:10`: `app/ui` holds "reusable components, theme, icons". The new manager lives
  beside `theme.py`.
- `docs/DEPENDENCIES.md:10`: qtawesome, "so we don't hand-draw SVGs". Icons are re-coloured by asking
  qtawesome again.
- `app/ui/styles/theme.py:3-5`: "Components select styles through dynamic properties (`role`, `variant`)
  rather than inline CSS so the look stays consistent and can be changed in one place." This is why fixed
  inline styles move into the global stylesheet.
