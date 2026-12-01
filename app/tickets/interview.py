"""The short interview that adds the user's own report to an IT ticket.

Four fixed questions with fixed answers. Only the keys are stored; the words come from the catalog in
the user's language on screen and always in English in the ticket body. Answers are reported by the
user and are never measured, so they never change the ticket's severity.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.i18n import t


@dataclass(frozen=True)
class Question:
    key: str
    answers: tuple[str, ...]


QUESTIONS: tuple[Question, ...] = (
    Question("started", ("just_now", "earlier_today", "this_week", "longer_ago")),
    Question("impact", ("cannot_work", "slowing_down", "annoying")),
    Question("recurring", ("first_time", "keeps_coming_back")),
    Question("changed", ("update", "new_app", "network_or_place", "nothing_known")),
)

_ANSWERS = {q.key: q.answers for q in QUESTIONS}


def question_text(key: str, lang: str) -> str:
    return t(f"ticket.q.{key}", lang)


def answer_text(key: str, answer: str, lang: str) -> str:
    return t(f"ticket.a.{key}.{answer}", lang)


def validate(report: dict[str, str]) -> dict[str, str]:
    """Keep only known questions answered with one of their known answers."""
    return {key: answer for key, answer in report.items() if answer in _ANSWERS.get(key, ())}
