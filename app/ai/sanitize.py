"""Remove personal identifiers before anything is sent to an AI provider."""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Callable, Iterable

logger = logging.getLogger(__name__)

MAX_PROBLEM_CHARS = 500

# A path: folders may contain spaces ("C:\Program Files\Slack\") as long as a separator follows (at most five
# words each); the last part has no spaces. Backslashes or forward slashes.
_PATH_SEG = r'[^\\/\s"<>|*?:,;]+'  # no colon, comma or semicolon: "x.txt, D:\..." is two paths
_PATH_DIRS = rf"(?:{_PATH_SEG}(?: {_PATH_SEG}){{0,4}}[\\/])*"
_PATH_TAIL = r'[^\s"<>|]*'

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+"), "[email]"),
    (re.compile(r"\b(?:https?://|www\.)\S+", re.IGNORECASE), "[link]"),
    (re.compile(rf"\\\\[^\s\\/]+[\\/]{_PATH_DIRS}{_PATH_TAIL}"), "[network path]"),  # \\server\share
    (re.compile(rf"%[A-Za-z_][A-Za-z0-9_()]*%(?:[\\/]{_PATH_DIRS}{_PATH_TAIL})?"), "[path]"),  # %LOCALAPPDATA%\...
    (re.compile(rf"\b[A-Za-z]:[\\/]{_PATH_DIRS}{_PATH_TAIL}"), "[path]"),  # C:\Users\name\..., C:/Program Files/...
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "[ip]"),
    (re.compile(r"(?<!\w)\+?\d[\d\s()-]{7,}\d(?!\w)"), "[number]"),  # phone-like digit runs
]


def redact_text(text: str, max_chars: int = MAX_PROBLEM_CHARS) -> str:
    # Invisible characters first: one inside an identifier ("john<U+200B>@contoso.com") would stop its pattern
    # matching, and a later step that removes it would put the identifier back together unredacted.
    text = strip_invisible(text)
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_chars]


class SubjectAliaser:
    """Replaces process names with neutral aliases ("application A") for cloud providers."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled
        self._aliases: dict[str, str] = {}

    def __call__(self, name: str | None) -> str:
        if not name:
            return ""
        if not self.enabled:
            return name
        if name not in self._aliases:
            index = len(self._aliases)
            self._aliases[name] = "application " + (chr(ord("A") + index) if index < 26 else str(index + 1))
        return self._aliases[name]

    @property
    def reverse(self) -> dict[str, str]:
        """alias → real name. Used only locally, after validation, to show real app names."""
        return {alias: name for name, alias in self._aliases.items()}


# ---------------------------------------------------------------- app names in free text
# App names are Latin-script, so their word boundaries are ASCII-only: a Sinhala or Tamil suffix written straight
# after a name ("Spotifyට") must not hide it from the replacement or from the leak check. Spaces inside a known
# name match any whitespace (repeated spaces, a line break, a non-breaking space).
# An *.exe token is any run of file-name characters ("Notepad++.exe", "AT&T.exe", "Résumé.exe") that starts after
# a separator (space, bracket, quote, slash, comma...) or at the start, so it is never cut in two.
_SEP = r"""\s\\/:"'<>|()\[\]{},;`*?="""
_START = rf"(?<![^{_SEP}])"
_NAME_START = r"(?<![A-Za-z0-9_])"  # a known name: also straight after a full stop or hyphen
_END = r"(?![A-Za-z0-9_])"
_EXE = rf"[^{_SEP}]+\.exe"
# A script interpreter's detail as monitoring writes it ("python.exe (leaky.py)"): a file name in brackets, also
# with no space or a line break before the bracket, or one level of brackets inside ("report (1).py").
_DETAIL = r"\s*\((?:[^()\n]|\([^()\n]{0,20}\)){0,80}?\.[A-Za-z0-9]{1,6}\s*\)"
# A process label: "Teams.exe", or "python.exe (leaky.py)" (ProcessInfo.label). Any such token in free text is an
# app name, known to the caller or not.
APP_LABEL = re.compile(rf"{_START}{_EXE}(?:{_DETAIL})?", re.IGNORECASE)


def _found_labels(text: str) -> list[str]:
    """The app labels written in ``text`` itself: once one is aliased, its bare name ("Spotify" for an unknown
    "Spotify.exe") and script name are known names for the rest of the same text."""
    return [" ".join(m.group(0).split()) for m in APP_LABEL.finditer(text)]
# Characters that are invisible but would split a name ("Teams​.exe"): removed before matching, but only
# between ASCII characters (inside a Latin-script name). Sinhala and Tamil need the zero-width joiners.
_INVISIBLE = re.compile("(?<=[\x00-\x7f])[­​-‍⁠﻿]+(?=[\x00-\x7f])")
_JOINERS = "‌‍"  # zero-width non-joiner / joiner: Sinhala conjuncts and emoji sequences need them


def strip_invisible(text: str) -> str:
    """``text`` without invisible formatting characters (Unicode category Cf: zero-width space, soft hyphen,
    word joiner, BOM, direction marks, ...). The zero-width joiners are kept, except between ASCII characters,
    where they can only split a Latin-script word or identifier."""
    kept = "".join(ch for ch in text if ch in _JOINERS or unicodedata.category(ch) != "Cf")
    return _INVISIBLE.sub("", kept)


# Windows' own pseudo-processes: not private, and common words ("my system is slow"): never treated as app names
# in free text (tool results still alias them like any process).
PSEUDO_PROCESSES = frozenset({"system", "system idle process", "idle", "registry", "memory compression",
                              "secure system", "interrupts", "vmmem", "vmmemwsl"})


def is_pseudo_process(name: str) -> bool:
    return " ".join(name.split()).lower() in PSEUDO_PROCESSES


def _base(name: str) -> str:
    """The process name without its script detail: ``python.exe (leaky.py)`` -> ``python.exe``."""
    return re.split(r"\s*\(", name, maxsplit=1)[0].strip()


def name_parts(name: str) -> list[str]:
    """``"python.exe (leaky.py)"`` -> the label, ``python.exe`` and ``leaky.py``: none may reach a cloud AI while
    sharing is off. Parts shorter than 2 characters are ignored (a measured ``.exe`` name's stem: ``_stem``).
    Only an ``.exe`` label's bracket is a separate part (a script's name): a startup app's bracketed suffix
    ("Microsoft OneDrive (Personal)") is an ordinary word, so only the whole name and "Microsoft OneDrive" are."""
    base = _base(name)
    detail = name[len(base):].strip()
    if not base.lower().endswith(".exe"):
        detail = ""
    parts = [name, base, detail[1:-1] if detail.startswith("(") and detail.endswith(")") else detail]
    return list(dict.fromkeys(" ".join(p.split()) for p in parts if len(p.strip()) >= 2))


def _stem(name: str) -> tuple[str, bool] | None:
    """A measured ``.exe`` name's stem, as people write it ("Teams" for ``Teams.exe``), and whether it may match
    in any case. A short, plain stem ("Teams") matches only as measured, so "my teams meeting" is left alone; a
    long or distinctive one ("chrome", "MsMpEng", "7zFM") matches in any case. A generic stem that is an everyday
    word ("Update", "Code", "Setup") is never a name on its own: only its whole label ("Update.exe") is."""
    base = _base(name)
    if not base.lower().endswith(".exe"):
        return None
    stem = " ".join(base[:-4].split())
    if len(stem) < 2 or is_pseudo_process(stem) or stem.lower() in _COMMON_STEMS:
        return None  # "System.exe" must not make "my system is slow" a name, nor "Update.exe" "Windows Update"
    distinctive = any(c.isdigit() for c in stem) or any(c.isupper() for c in stem[1:]) or len(stem) >= 6
    return stem, distinctive


# Generic process stems that are also everyday words ("Update.exe", "Code.exe"): never matched without ".exe".
_COMMON_STEMS = frozenset({
    "update", "updater", "service", "services", "helper", "launcher", "monitor", "browser", "server", "client",
    "install", "installer", "uninstall", "runtime", "manager", "security", "search", "widgets", "explorer",
    "settings", "notepad", "photos", "calculator", "terminal", "backup", "screen", "camera", "printer",
    "player", "remote", "assistant", "network", "driver", "control", "console", "code", "setup", "app", "host",
    "agent", "run", "start", "power", "sync", "store", "mail", "news", "video", "music", "game", "games", "tool",
    "tools", "config", "data", "cloud", "help", "support", "error", "report", "service host", "main", "test",
})


def _known(names: Iterable[str | None]) -> list[str]:
    """Names to protect: not Windows' pseudo-processes, and not a name without ``.exe`` (a startup app) shorter
    than 3 characters ("Go" would replace the word "go" everywhere)."""
    return list(dict.fromkeys(n.strip() for n in names if n and n.strip() and not is_pseudo_process(n)
                              and (len(_base(n)) >= 3 or _base(n).lower().endswith(".exe"))))


def _flexible(part: str) -> str:
    return r"\s+".join(re.escape(word) for word in part.split())


def _parts(names: list[str], owners: dict[str, str] | None = None) -> tuple[dict[str, str], dict[str, str]]:
    """(any-case parts by lower-cased text, as-measured stems by text) -> the known name they belong to.
    ``owners``: a label found in the text -> the caller's known name it belongs to (one app, one alias)."""
    owners = owners or {}
    any_case: dict[str, str] = {}
    exact: dict[str, str] = {}
    for name in names:
        for part in name_parts(name):
            any_case.setdefault(part.lower(), owners.get(name, name))
    for name in names:  # stems after every full part, so a stem never takes over another name's part
        if stem := _stem(name):
            text, distinctive = stem
            if distinctive:
                any_case.setdefault(text.lower(), owners.get(name, name))
            elif text.lower() not in any_case:
                exact.setdefault(text, owners.get(name, name))
    return any_case, exact


def _with_found(text: str, names: Iterable[str | None]) -> tuple[list[str], dict[str, str]]:
    """The caller's known names plus the app labels written in ``text`` itself, and which known name each found
    label belongs to ("python.exe (leaky.py)" -> a known "python.exe"), so its parts take that name's alias."""
    known = _known(names)
    caller = {part.lower(): name for name in known for part in name_parts(name)}
    owners: dict[str, str] = {}
    for label in _found_labels(text):
        owner = caller.get(label.lower()) or caller.get(_base(label).lower())
        if owner is not None and owner != label:
            owners.setdefault(label, owner)
    return _known([*known, *_found_labels(text)]), owners


def _known_pattern(any_case: dict[str, str], exact: dict[str, str]) -> str | None:
    entries = [(p, "i") for p in any_case] + [(p, "-i") for p in exact]
    if not entries:
        return None
    entries.sort(key=lambda e: len(e[0]), reverse=True)  # longest first: a whole name before any part of it
    return "|".join(f"(?{flag}:{_flexible(p)})" for p, flag in entries)


def _substitute(text: str, names: list[str], replace: Callable[[str], str],
                owners: dict[str, str] | None = None) -> str:
    """One left-to-right pass, nothing re-scanned (an inserted alias is never replaced again). At each position
    the first of these that matches wins:

    1. an app label with a script detail (``python.exe (leaky.py)``, also unspaced or one level nested), replaced
       WHOLE so the script name can never be left behind;
    2. a known name or part of one, longest first (``GitHub Desktop.exe`` as a whole, whatever whitespace is
       inside it; bare ``.exe`` names, script names, measured stems, names without ``.exe`` such as startup apps);
    3. any other ``*.exe`` name.

    A label takes the alias of the known name it belongs to (its label or bare ``.exe`` name), else its own."""
    any_case, exact = _parts(names, owners)
    alternatives = [rf"(?P<detail>{_START}(?i:{_EXE}{_DETAIL}))"]
    if known := _known_pattern(any_case, exact):
        alternatives.append(rf"(?P<known>{_NAME_START}(?:{known}){_END})")
    alternatives.append(rf"(?P<exe>{_START}(?i:{_EXE}))")
    pattern = re.compile("|".join(alternatives))

    def one(match: re.Match[str]) -> str:
        found = " ".join(match.group(0).split())
        if match.lastgroup == "known":
            return replace(any_case.get(found.lower()) or exact[found])
        owner = any_case.get(found.lower()) or any_case.get(_base(found).lower())
        return replace(owner or found)

    return pattern.sub(one, text)


def leaks_names(text: str, names: Iterable[str | None]) -> bool:
    """True if ``text`` still contains an app label or any part (or measured stem) of a known name: ASCII word
    boundaries (a Sinhala/Tamil suffix can't hide one) and any whitespace inside a name."""
    if APP_LABEL.search(text):
        return True
    any_case, exact = _parts(_known(names))
    known = _known_pattern(any_case, exact)
    return bool(known and re.search(rf"{_NAME_START}(?:{known}){_END}", text))


def alias_names(text: str, names: Iterable[str | None], aliaser: SubjectAliaser, *, fallback: str) -> str:
    """``text`` as a cloud AI may see it under the user's process-name setting (the shared protection).

    Sharing allowed (``aliaser.enabled`` False): ``text`` unchanged. Otherwise every known app name in it, and any
    other app label (``*.exe``), is replaced by ``aliaser``'s alias: the SAME aliaser the request's other fields
    use, so an app has one alias throughout and the reply's names are restored locally from ``aliaser.reverse``.
    An app label written in the text makes its bare name and script name known for the rest of it ("Spotify.exe
    ... Spotify"). Windows' pseudo-processes ("System") are not app names here. Fail closed: if aliasing raises, or any part of a
    real name remains, ``fallback`` (measurements only, or a neutral sentence) is returned instead."""
    if not aliaser.enabled or not text:
        return text
    text = _INVISIBLE.sub("", text)
    try:
        known, owners = _with_found(text, names)
        safe = _substitute(text, known, aliaser, owners)
    except Exception:  # noqa: BLE001 - never risk the real name: the fallback
        logger.warning("Could not alias app names; sending the fallback text instead")
        return fallback
    return fallback if leaks_names(safe, known) else safe


# A Latin-script word, as a local model's text is checked word by word (app names are Latin-script).
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9+&_]*")
_ALIAS = re.compile(r"\bapplication (?:[A-Z]|\d+)\b")
# Three or more single letters in a row, split by spaces or punctuation ("S l a c k", "T-e-a-m-s", "s.l.a.c.k").
_SPELLED = re.compile(r"(?<![A-Za-z0-9])[A-Za-z](?:[\s.\-_·/*'’]+[A-Za-z](?![A-Za-z0-9])){2,}")


def _word_ok(word: str, vocabulary: frozenset[str] | set[str]) -> bool:
    """A number is fine; a number with a unit is fine if the unit is a known word; letters glued to digits
    ("7z", "x86") or any other word must be in the vocabulary. Single letters are fine (runs: ``_SPELLED``)."""
    lower = word.lower()
    if lower.isdigit() or lower in vocabulary:
        return True
    rest = lower.lstrip("0123456789")
    if rest != lower:  # starts with a number: "40gb", "7z"
        return rest in vocabulary and len(rest) >= 2
    return len(lower) < 2 and not any(c.isdigit() for c in lower)


def strict_local_text(text: str, names: Iterable[str | None], aliaser: SubjectAliaser, *,
                      vocabulary: frozenset[str] | set[str], fallback: str) -> str:
    """Text a LOCAL model wrote (it saw the real names, so it may write one in a form nothing recognises, e.g.
    "teams" for Teams.exe or a name never measured) before it goes to a cloud AI. Full-width and other
    compatibility characters are first folded to plain ones (NFKC: "Ｓｌａｃｋ" -> "Slack"); the text is aliased
    like any text (``alias_names``), then accepted only if:

    - no known name's bare name is left, in ANY case;
    - it has no letters outside A-Z (a Cyrillic look-alike "Теамs", Sinhala or Tamil script, "Résumé");
    - no word is spelled out in single letters ("S l a c k", "T-e-a-m-s");
    - every word is in ``vocabulary`` (Unstuck's own English wording), numbers and number+unit aside.

    Otherwise ``fallback``. Strict on purpose: an ordinary word outside the vocabulary, or a non-English text,
    also withholds it. Sharing allowed: ``text`` unchanged."""
    if not aliaser.enabled or not text:
        return text
    try:
        text = unicodedata.normalize("NFKC", text)
    except Exception:  # noqa: BLE001
        return fallback
    safe = alias_names(text, names, aliaser, fallback=fallback)
    if safe == fallback:
        return fallback
    try:
        known, _ = _with_found(text, names)
        stems = [stem[0] for name in known if (stem := _stem(name))]
        if any(re.search(rf"{_NAME_START}{_flexible(s)}{_END}", safe, re.IGNORECASE) for s in stems):
            return fallback
        checked = _ALIAS.sub(" ", safe)
        if any(c.isalpha() and not c.isascii() for c in checked) or _SPELLED.search(checked):
            return fallback
        words = _WORD.findall(checked)
    except Exception:  # noqa: BLE001 - can't check it: don't send it
        logger.warning("Could not check a local model's text; sending the fallback text instead")
        return fallback
    return safe if all(_word_ok(w, vocabulary) for w in words) else fallback


def cloud_text(text: str, names: Iterable[str | None], aliaser: SubjectAliaser, *, fallback: str,
               max_chars: int = MAX_PROBLEM_CHARS) -> str:
    """Free text (the user's words) for a cloud AI, in this order: note the app labels written in it (also
    inside a path: "C:\\Apps\\Zoomy.exe"), redact personal identifiers (a file path in the forms ``redact_text``
    knows, user name included, before an app name inside it could be aliased), then alias app names with the
    noted labels as known names (so "Zoomy" elsewhere in the text is still replaced after its path is gone), then
    cut to ``max_chars``. Sharing allowed: exactly ``redact_text``."""
    if not aliaser.enabled:
        return redact_text(text, max_chars=max_chars)
    try:
        found = _found_labels(_INVISIBLE.sub("", text))
    except Exception:  # noqa: BLE001 - never risk the real name: the fallback
        return fallback[:max_chars]
    redacted = redact_text(text, max_chars=len(text) + 1)
    return alias_names(redacted, [*names, *found], aliaser, fallback=fallback)[:max_chars]


def neutral_names(text: str, names: Iterable[str | None], phrase: str) -> str | None:
    """``text`` with every known app name, and any other app label, replaced by ``phrase`` (e.g. "the app shown on
    screen"), for speech sent to a cloud voice. None if that cannot be made safe (send nothing)."""
    text = _INVISIBLE.sub("", text)
    try:
        known, owners = _with_found(text, names)
        safe = _substitute(text, known, lambda name: phrase, owners)
    except Exception:  # noqa: BLE001
        logger.warning("Could not neutralise app names in spoken text")
        return None
    return None if leaks_names(safe, known) else safe
