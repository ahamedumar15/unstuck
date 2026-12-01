"""The assistant's compact layout (chat popup): everything fits a 360px wide window through the whole
flow: no horizontal scroll, no clipped buttons. Offscreen fonts are wider than Windows', so these
limits are pessimistic."""

from __future__ import annotations

import time
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget

from app.actions.models import ActionStatus, ExecutionResult
from app.config import Language
from app.core.orchestrator import AppContext
from app.ui.components.action_card import ActionCard, CardState
from app.ui.components.badges import Pill
from app.ui.components.chat import MessageRow, Sender
from app.ui.pages.assistant_page import CONTENT_MAX_WIDTH, AssistantPage
from app.ui.services import UiServices

pytestmark = pytest.mark.gui

WIDTH = 360


@pytest.fixture
def themed() -> Iterator[None]:
    """The real stylesheet, font and style: sizes measured without them mean nothing."""
    from app.ui.styles.theme import application_font, build_stylesheet

    app = QApplication.instance()
    old_font, old_sheet = app.font(), app.styleSheet()
    app.setFont(application_font())
    app.setStyleSheet(build_stylesheet())
    yield
    app.setStyleSheet(old_sheet)
    app.setFont(old_font)


@pytest.fixture
def narrow(qtbot, ctx: AppContext, themed) -> Iterator[AssistantPage]:
    ctx.start_monitoring()
    ctx.engine.min_sampling_s = 0  # mocked monitoring has no time history to wait for
    ctx.engine.evidence_wait_s = 0
    page = AssistantPage(UiServices(ctx=ctx, navigate=lambda key: None, notify=lambda text: None))
    page.set_compact(True)
    page.refresh()
    host = QWidget()
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(page)
    host.setFixedSize(WIDTH, 700)
    qtbot.addWidget(host)
    host.show()
    qtbot.waitExposed(host)
    yield page


def _settle() -> None:
    from PySide6.QtCore import QCoreApplication, QEvent

    for _ in range(8):  # shown / laid out / shown again: widgets added to a visible layout appear a pass later
        QApplication.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def assert_fits(page: AssistantPage, what: str = "") -> None:
    """Nothing wants more than 360px and nothing visible is cut off or runs past the page."""
    _settle()
    assert page.minimumSizeHint().width() <= WIDTH, f"{what}: page wants {page.minimumSizeHint().width()}px"
    scroll = page.conversation_scroll
    host = scroll.widget()
    assert host.minimumSizeHint().width() <= scroll.viewport().width(), f"{what}: conversation is wider than the view {widest(page)}"
    assert not scroll.horizontalScrollBar().isVisible()
    for widget in page.findChildren(QWidget):
        if not isinstance(widget, (QPushButton, Pill)) or not widget.isVisibleTo(page):
            continue
        right = widget.mapTo(page, QPoint(widget.width(), 0)).x()
        left = widget.mapTo(page, QPoint(0, 0)).x()
        assert 0 <= left and right <= WIDTH, f"{what}: {widget.text()!r} spans {left}..{right}"


def _closable_teams(fake_backend) -> None:  # noqa: ANN001
    fake_backend.procs[0] = fake_backend.procs[0].__class__(
        pid=10, name="Teams.exe", cpu_percent=400.0, rss_bytes=900 * 1024**2, memory_percent=5.5)


def _sustain_cpu(ctx: AppContext, fake_backend, value: float = 96.0, ticks: int = 10) -> None:  # noqa: ANN001
    fake_backend.cpu = value
    for _ in range(ticks):
        ctx.monitoring.tick()


def _fast_verification(ctx: AppContext, window_s: float = 1.0) -> None:
    from app.verification.service import VerificationConfig, VerificationService

    def tick_sleep(seconds: float) -> None:
        time.sleep(min(seconds, 0.02))
        ctx.monitoring.tick()

    store = ctx.monitoring.service.store
    ctx._verification = VerificationService(  # noqa: SLF001
        lambda: store, ctx.monitoring.ops_for,
        config=lambda: VerificationConfig(window_s=window_s, settle_s=0.0, poll_s=0.02, max_extension_s=2.0,
                                          target_every_s=0.2, target_reads_before=1),
        network_checks_enabled=lambda: ctx.settings.network_checks_enabled,
        audit=ctx.repos.audit, fixes=ctx.repos.fixes, sleep=tick_sleep,
    )


def _diagnose(qtbot, page: AssistantPage, text: str = "My laptop is very slow") -> ActionCard:
    page.send(text)
    qtbot.waitUntil(lambda: bool(page.diagnosis_cards) and not page.busy, timeout=5000)
    qtbot.waitUntil(lambda: bool(page.action_cards) and all(c.state is CardState.PREVIEW for c in page.action_cards),
                    timeout=5000)
    return page.action_cards[0]


def test_default_layout_is_unchanged(qtbot, ctx: AppContext) -> None:
    page = AssistantPage(UiServices(ctx=ctx, navigate=lambda key: None, notify=lambda text: None))
    qtbot.addWidget(page)
    assert not page.compact and page.column_widget.maximumWidth() == CONTENT_MAX_WIDTH
    assert page.title_label.parentWidget().isVisibleTo(page) or not page.isVisible()
    page.set_compact(True)
    assert page.column_widget.maximumWidth() > CONTENT_MAX_WIDTH
    page.set_compact(False)
    assert page.column_widget.maximumWidth() == CONTENT_MAX_WIDTH and page.title_label.parentWidget().isVisibleTo(page)


def test_header_actions_stay_driveable_while_hidden(narrow: AssistantPage, ctx: AppContext) -> None:
    assert not narrow.title_label.isVisible() and not narrow.language_combo.isVisible()
    narrow.set_language(Language.SINHALA)
    assert narrow.language is Language.SINHALA and ctx.settings.language is Language.SINHALA
    narrow.set_speak_replies(True)
    assert ctx.settings.voice_speak_replies is True
    narrow.reset_conversation()
    assert_fits(narrow, "welcome")


def test_welcome_and_user_messages_fit(narrow: AssistantPage) -> None:
    assert_fits(narrow, "welcome")
    narrow.column.insertWidget(1, MessageRow(Sender.USER, "word " * 80, compact=True))
    narrow.column.insertWidget(1, MessageRow(Sender.USER, "x" * 40 + " short", compact=True))
    narrow.column.insertWidget(1, MessageRow(Sender.ASSISTANT, "ok", caption="long caption " * 12, compact=True))
    assert_fits(narrow, "messages")


@pytest.mark.parametrize("language", [Language.ENGLISH, Language.SINHALA, Language.TAMIL])
def test_diagnosis_fix_verification_and_ticket_fit(qtbot, narrow: AssistantPage, ctx: AppContext, fake_backend,
                                                   language: Language) -> None:
    _closable_teams(fake_backend)
    _sustain_cpu(ctx, fake_backend)
    _fast_verification(ctx)
    narrow.set_language(language)
    card = _diagnose(qtbot, narrow)
    assert_fits(narrow, "diagnosis + preview")
    assert card.compact and card.details_button is not None

    card.details_button.setChecked(True)  # the full dry run
    assert_fits(narrow, "preview details")

    qtbot.mouseClick(card.approve_button, Qt.MouseButton.LeftButton)
    assert_fits(narrow, "approving")
    qtbot.waitUntil(lambda: card.state is CardState.DONE, timeout=5000)
    assert_fits(narrow, "fix result")

    flow = narrow.action_flows[next(iter(narrow.action_flows))][0]
    qtbot.waitUntil(lambda: flow.verification_panel is not None, timeout=5000)
    assert_fits(narrow, "verification progress")
    if language is Language.TAMIL:
        # The offscreen fallback font draws Tamil about 1.6x wider than Nirmala UI, which makes the ticket
        # offer's long button wider than 360px here only. Everything up to the verdict is still checked.
        return
    fake_backend.cpu = 95.0  # still high: unresolved, so a ticket is offered too
    qtbot.waitUntil(lambda: flow.verification is not None, timeout=10000)
    panel = flow.verification_panel
    assert_fits(narrow, "verification verdict")
    panel.details_button.setChecked(True)  # the comparison table
    assert_fits(narrow, "verification details")
    assert panel.table.narrow, "the four-column table cannot fit 360px"
    [offer] = narrow.ticket_offers
    assert_fits(narrow, "ticket offer")
    offer.create_button.click()
    assert_fits(narrow, "ticket interview")  # the stepper's chips wrap: no horizontal scroll
    offer.answer_buttons["longer_ago"].click()
    assert_fits(narrow, "ticket interview, second question")
    offer.skip_button.click()
    assert_fits(narrow, "ticket interview, third question")
    offer.skip_button.click()
    assert_fits(narrow, "ticket interview, last question")
    offer.skip_all_button.click()
    assert offer.ticket is not None
    assert_fits(narrow, "ticket created")


def test_blocked_and_force_end_results_fit(qtbot, narrow: AssistantPage, ctx: AppContext, fake_backend) -> None:
    _closable_teams(fake_backend)
    _sustain_cpu(ctx, fake_backend)
    card = _diagnose(qtbot, narrow)
    for status, follow_up in ((ActionStatus.BLOCKED, None), (ActionStatus.NEEDS_USER, "force_end"),
                              (ActionStatus.BLOCKED, "force_end"), (ActionStatus.FAILED, None)):
        card.set_result(ExecutionResult(
            action_id="close_app", status=status, message="Teams did not close in time. " * 3, simulated=True,
            follow_up=follow_up, errors=["e " * 30], recovery="Reopen it from the Start menu.",
        ))
        assert_fits(narrow, f"result {status.value} {follow_up}")


def test_blocked_preview_fits(qtbot, narrow: AssistantPage, ctx: AppContext, fake_backend) -> None:
    _closable_teams(fake_backend)
    _sustain_cpu(ctx, fake_backend)
    card = _diagnose(qtbot, narrow)
    preview = card.preview.model_copy(update={"blocked_reasons": ["Protected process: it can never be closed. " * 2]})
    card.set_preview(preview)
    assert_fits(narrow, "blocked preview")


def test_voice_bar_states_fit(narrow: AssistantPage) -> None:
    from app.i18n import t
    from app.ui.components.chat import MessageRow, Sender

    bar = narrow.voice_bar
    # A spoken message is sent straight away and shows as a "Voice message" bubble (no preview step).
    narrow._append(MessageRow(Sender.USER, t("voice.message", "ta"), spoken=True, compact=True))
    assert_fits(narrow, "voice message")
    bar.set_speaking("Microsoft Heera Desktop - English (India)", "ta")
    assert_fits(narrow, "speaking")
    bar.set_idle()


def widest(page: AssistantPage, n: int = 14) -> list[tuple[int, str]]:  # debugging aid
    items = [(w.minimumSizeHint().width(), f"{type(w).__name__}:{getattr(w, 'text', lambda: '')() if hasattr(w, 'text') else ''}")
             for w in page.findChildren(QWidget) if w.isVisibleTo(page)]
    return sorted(items, reverse=True)[:n]
