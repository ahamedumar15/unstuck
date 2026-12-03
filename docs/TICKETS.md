# IT handoff tickets and productivity metrics

## When a ticket is offered

Unstuck offers **Prepare IT ticket** in the conversation when it couldn't solve the problem:

| Situation | Offer text |
| --- | --- |
| A fix ran, and verification says **Unresolved** | "The fix ran, but the measurements did not show improvement." |
| A fix ran, and verification says **Inconclusive** | "Unstuck couldn't confirm whether the fix helped." |
| The diagnosis has no safe automatic fix (e.g. a network problem, or no single closable app) | "There is no safe automatic fix for this." |
| **No issue measured** / **not enough measurements** | "Unstuck didn't measure a problem…" / "couldn't measure enough…" |

A ticket is only created when the user presses the button (after the short interview below, or
"Skip questions"). Saying "Fix it" never creates one; it only points to the offer. Tickets are
offered in English, Sinhala and Tamil.

## What a ticket contains

A ticket is generated from the **recorded session** in SQLite (`app/tickets/facts.py`):
- `diagnostic_sessions`: the user's original words, the diagnosis, its evidence (with the
  language-independent keys and parameters) and the English rendering of the diagnosis;
- `fix_history`: each fix's approval or rejection, execution result, verification verdict, and
  the before/after comparison.

In demo mode, where sessions are never saved, the ticket is built from the labelled simulated
session on screen and is never saved either.

| Field | Source |
| --- | --- |
| Ticket ID | `UNS-YYYYMMDD-NNN` (demo: `DEMO-101`…) |
| Date and time | creation time, with time zone |
| User's description | the user's original words, unchanged (any language) |
| Issue category, severity | the diagnosis. Severity is high or medium from the diagnosis; an Unresolved fix is at least medium |
| Likely contributing factor | the diagnosis (never called a cause), its explanation and computed confidence |
| Measured evidence | every evidence fact, marked Observed or Assumption, with time and sampling duration; plus what was ruled out |
| Actions attempted / approval history | each previewed fix: approved or rejected by the user, and when |
| Execution result | status, time, message and errors |
| Verification result | verdict, explanation and the before/after/difference table |
| Limitations | the diagnosis's recorded limitations |
| Reported by the user | the interview answers, only if any were given ([The interview](#the-interview)) |
| Since this ticket was prepared | recurrences and re-checks, only once there are any ([Keeping watch](#keeping-watch)) |
| Suggested next investigation | deterministic per category, prefixed with what the verdict implies (`app/tickets/content.py`) |
| Evidence completeness | fields populated out of 12; standard triage questions already answered out of 13 (out of 9 for tickets made before the interview existed) |

**Language.** Tickets are written in English for IT. For Sinhala/Tamil sessions:
- The evidence is re-rendered in English from its stored catalog key and parameters.
- The factor, explanation, ruled-out items, limitations and verification use the English rendering stored at diagnosis and verification time. These come from the same deterministic rules, never machine translation, so every number is identical.
- The user's own words stay in the original language, and the ticket says so.

## The interview (`app/tickets/interview.py`)

**Prepare IT ticket** turns the offer card into four questions, one at a time, answered by tapping
a chip. **Skip** leaves one unanswered; **Skip questions** ends the interview. The ticket is created
once, after the last question or "Skip questions", and the card shows "IT-ready: N of 13", the
triage questions answered so far. The question being asked is read aloud when Speak replies is on, or in Voice mode.

| Question | Answers |
| --- | --- |
| When did this start? | just now · earlier today · this week · longer ago |
| How much is this affecting your work? | I can't work · it's slowing me down · it's annoying, but I can work |
| Has this happened before? | first time · it keeps coming back |
| Did anything change just before it started? | an update · I installed a new app · the network or my location changed · nothing that I know of |

- **Reported, not measured.** The answers appear in their own section, "Reported by the user", marked "not measured". They never change the measured severity.
- **Stored as keys.** Only the answer keys are saved (in the ticket's facts). On screen the words come from the catalog in English, Sinhala or Tamil; the ticket body always renders them in English.
- **Triage.** New tickets count 13 standard triage questions: the 9 answered from measurements plus one per interview question, answered when the user answered it. Tickets made before the interview existed keep their 9 and are never rewritten.

## Keeping watch

Unstuck keeps watching a ticket after it is prepared (`app/tickets/watch.py`). A ticket is
**watched** while its status is Draft or Sent by you, it is at most **14 days** old, and it has a
stored reference. The list shows "Watching", or "Came back N×" once the problem recurred ("Came back 20+×" at the cap). Closing
the ticket, or day 15, ends the watch.

**The reference** is what the ticket is about: the problem's focus (CPU, memory, disk or network),
the drive for disk, and the measurements a later re-check compares against. It is captured when the
questions open (if that capture hasn't finished when the ticket is written, one is captured at write time):

1. the after-window of this session's latest verified fix on the same focus, if it still shows the problem;
2. otherwise the window of the diagnosis itself;
3. if neither shows the problem, the ticket keeps a reference **without a window**. It still logs recurrences, but it can't be re-checked, and the ticket page says why.

Tickets for "no issue measured" and "not enough measurements" have no focus, so they have no
reference and are not watched. Tickets made before this feature are not watched either.

**Recurrences.** When the live monitor's red alert starts again for CPU, memory or disk, every
watched ticket about the same problem gets one event: the time and the alert's message (network
tickets log none, since the monitor has no red alert for it, but they can still be re-checked). Disk
recurrences match the same drive only. Recurrences are logged while the floating icon or tray icon
is running (the shell's health polling stops when the launcher is set to Off), even when critical
alerts are switched off. At most 20 recurrence events are kept per ticket; after that no more are
logged (re-checks are always recorded), and the ticket says "Came back 20 or more times". The
Markdown ticket lists the latest 5 under "Since this ticket was prepared". Demo tickets are watched
in memory only.

**Re-check.** When IT says it's fixed, **IT says it's fixed – check now** (then **Check again**)
measures a fresh window of the same length as a fix verification, compares it with the reference
using the [same verdict rules](VERIFICATION.md#re-check-for-a-ticket), and adds a "Re-check" section
to the ticket. It needs a reference with a window, so it is hidden when the ticket has none. One
re-check runs at a time; a second press is ignored.

| Outcome | When | Ticket status |
| --- | --- | --- |
| Verified fixed | Improved, **and** the problem is below the diagnosis trigger now, **and** it did not come back while measuring | Closed · verified fixed |
| Better, but still high | Improved, but still past the trigger or it came back while measuring | unchanged |
| Still happening | Unresolved | unchanged |
| Couldn't tell | Inconclusive: the reasons are listed | unchanged |

- **Verified fixed is only ever set by a measured re-check.** It is shown in the status list but can't be chosen by hand.
- **The user's status wins.** If the user changes the ticket's status in any way while it is measuring (to Sent by you, Closed, or back to Draft), the re-check is still recorded, but their status is kept, even when it measured as fixed; the note then says "Measured as fixed; your status was kept."
- **One quiet window can miss an intermittent problem.** A "verified fixed" result that follows a recurrence in the last 24 h says so.
- **Closing the app mid-check** leaves the ticket unchanged and records nothing.

Recurrences and re-checks are stored in `ticket_events` and the ticket's reference in
`tickets.reference_json` (migration v5). Both are audited (`ticket.recurrence`, `ticket.recheck`)
and included in the JSON export (`events`, `reference_focus`).

## Gemini agent note

When the Gemini agent investigated the session (DIAGNOSIS.md), the ticket's contributing-factor
section ends with "Investigated by the Gemini agent:" followed by the English labels of the checks it ran
for that problem (such as "Looked at the busiest apps"; never tool names). The agent's wording
does not replace any fact: evidence, severity and confidence are the rules'.

## The optional AI ticket writer (`app/tickets/ai_writer.py`)

When Gemini is available (key set, not offline, provider Auto or Gemini), Unstuck asks it for a
3–5 sentence **summary** written from the structured facts.

- **The facts never change.** The fact sections are always the deterministic template; the AI summary sits on top, labelled "Summary written by Gemini (model) from the facts below."
- **Validated before use.** The summary is rejected, and the template summary kept, if it:
  - contains a digit that isn't in the facts;
  - spells out numbers. Seen live: Gemini wrote "twenty-three percent", which can't be checked, so the prompt now requires digits and spelled-out quantities are rejected;
  - names an `.exe` that isn't in the facts;
  - claims certainty ("root cause"…);
  - says the problem was fixed or resolved when verification wasn't Improved;
  - claims the ticket was submitted, sent or escalated.
- **Privacy.** Process names are sent as "application A" unless the user allowed sharing them, and are restored locally after validation. The user's description is redacted (emails, paths, IPs…) as for diagnosis, before app names are aliased (`cloud_text`), and app names in it, and in every other field (a script's whole label, a fix title's bare `.exe` name), get the same aliases (`alias_names`). The names come from the evidence and from every real name the diagnosis knew: an AI agent's diagnosis stores the names its tools aliased (startup apps included, which appear in its factor and limitations) with the saved session, locally (`TicketFacts.app_names`, left out of exports), so those are aliased too. The same limits as in DIAGNOSIS.md apply (an app Unstuck never measured is not recognised without ".exe").
- **Measured apps.** Every `.exe` app monitoring measured when the rules diagnosed is saved with the session (locally, in the diagnosis record, never in the audit log or a ticket export) and aliased in the AI summary's payload, so a measured app the user named is hidden even if no evidence item names it.
- **Text the local AI model wrote (Ollama).** Ollama sees real names, so a diagnosis it worded may name an app in a form the aliasing doesn't recognise ("teams" in lower case, an app never measured). For such a diagnosis (`diagnosis_source == "ollama"`, older sessions included) the factor, ruled-out notes and limitations are checked word by word before Gemini sees them (`strict_local_text`): full-width and other compatibility letters are folded to plain ones (NFKC), then, after aliasing, no measured app's name may remain in any case, no letter outside A-Z may appear (a Cyrillic look-alike, Sinhala or Tamil script, an accented letter), no word may be spelled out in single letters ("S l a c k"), letters glued to a number ("7z") must form a known unit, and every word must be one of Unstuck's own English words (its message catalog, the category labels and common function words). An older Sinhala or Tamil session saved without its English rendering is therefore withheld whole. An app named only with words Unstuck itself uses ("Fast Copy", "Disk Clean") would still pass. A sentence that fails, or can't be checked, is replaced by "(not sent: written by the local AI model and could not be checked for app names)". This is deliberately strict: ordinary words Unstuck never uses also withhold a sentence. The rules-written facts are sent as usual, and nothing changes when sharing names is allowed or for the ticket on this laptop.
- **Older agent sessions (fallback).** An AI agent's diagnosis saved before Unstuck recorded its app names (no `app_names` in the saved diagnosis, or a ticket created then, whose stored facts lack it: `TicketFacts.app_names_unknown`) may name startup apps in its factor, limitations or the user's description that nothing can recognise any more. While names are protected, those three are never sent to Gemini: the description is replaced by the category, the factor and limitations by "(not sent: saved before Unstuck recorded the app names in it)". The rules-written facts (category, severity, measured evidence, ruled-out checks, fixes and their verification, verdict) are still sent with the usual aliasing, so an AI summary can still be added; the template ticket itself is unchanged and complete, real names included, on this laptop. Rules diagnoses saved earlier are not affected (their texts name only the evidence's and the fixes' apps), and neither is anything when sharing names is allowed. A field that can't be made safe is replaced: the description by its category only, any other by "(not sent: it names an app)".
- **Always available without AI.** If Gemini is unavailable, overloaded or rejected, the template ticket is complete on its own. This was verified live: both models returned 503, and the template was kept with a clear message.

## Ticket UI

The **IT Tickets** page has:
- the list (severity, status);
- the detail view;
- **Status**, which is local only: Draft · not sent / Sent by you / Closed. A fourth, **Closed · verified fixed**, is set only by a measured re-check and can't be picked;
- the **watch line** ("Watching since …") with **IT says it's fixed – check now**, or why a re-check isn't possible;
- **Copy**: the full Markdown ticket to the clipboard;
- **.md** and **.json** export, where the JSON includes the structured facts and completeness and has `"submitted_to_helpdesk": false`;
- **Gemini summary**.

Every ticket says: *"Draft prepared by Unstuck on this laptop. It has not been sent to any
helpdesk."* Unstuck has no helpdesk integration and never pretends otherwise. Creating, copying,
exporting, status changes and AI summaries are all audited. File paths are not logged.

## Productivity metrics (`app/metrics/dashboard.py`, Productivity page)

All metrics are SQL over recorded events. Demo sessions are never stored, so they are never
counted. Every tile shows its method. A value that can't be measured is shown as "—", not 0 or an
estimate.

| Metric | Method |
| --- | --- |
| Issues diagnosed | saved sessions with a diagnosis |
| Fixes approved | APPROVE FIX decisions in fix history |
| Fixes verified as improved | Improved verdicts from before/after verification (out of all verified) |
| Average time to verified result | mean of measured runs: first message to verification verdict |
| Steps taken | mean interactions per verified run (messages and fix-card buttons) |
| **Estimated minutes saved** | sum over **Improved** fixes of (baseline − measured time). Only fixes that had a baseline when verified are counted; the total can be negative |
| Tickets generated | drafted tickets (local only) |
| Evidence fields populated | mean share of the 12 ticket fields with data |
| Triage questions potentially avoided | the standard questions each ticket already answers from recorded data and the user's interview answers (out of 13 for new tickets, 9 for older ones, so the total mixes both). "Potentially": IT may still ask |
| Issues unresolved | sessions whose latest verified fix was Unresolved or Inconclusive, or that ended in a ticket without an improved fix |

**Ticket avoidance is not measured and never claimed.** There is no evidence that an employee
would otherwise have filed a ticket.

The **weekly counter** (minutes saved, improved fixes, tickets generated; Monday 00:00 local time)
is shown on the Productivity page and the Overview, and is persisted in `weekly_metrics`.

## Baselines

Baselines are times **measured by people** (stopwatch, team survey) for resolving an issue without
Unstuck. Enter them on the Productivity page: issue category or "All issues", minutes, optional
steps, number of respondents, and the **required** source. They are stored in
`baseline_measurements`; Unstuck never creates them.

The baseline used for a fix, at the moment it is verified, is chosen in this order:
1. the **respondent-weighted median** of survey entries for that issue category;
2. otherwise, the same for "All issues" entries;
3. otherwise, the personal baseline in Settings;
4. otherwise, none, and no saving is estimated.

The source text (for example "team survey median for high cpu: 15 min from 2 entries, 6
respondents") is stored with each measured run and shown next to the comparison.
