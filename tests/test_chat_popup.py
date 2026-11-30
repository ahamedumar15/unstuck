"""The chat popup: it keeps one assistant for good, opens beside the launcher on screen, hides when you
move on unless pinned, and works from the keyboard."""

from __future__ import annotations

import threading
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QApplication, QPushButton

from app.config import Language
from app.core.orchestrator import AppContext
from app.ui.chat_popup import GAP, MIN_PANEL, SHADOW, ChatPopup
from app.ui.components.chat import MessageRow
from app.ui.services import UiServices

pytestmark = pytest.mark.gui

PANEL_GAP = GAP


@pytest.fixture
def themed() -> Iterator[None]:
    from app.ui.styles.theme import application_font, build_stylesheet

    app = QApplication.instance()
    old_font, old_sheet = app.font(), app.styleSheet()
    app.setFont(application_font())
    app.setStyleSheet(build_stylesheet())
    yield
    app.setStyleSheet(old_sheet)
    app.setFont(old_font)


@pytest.fixture
def popup(qtbot, ctx: AppContext, themed) -> ChatPopup:
    ctx.start_monitoring()
    ctx.engine.min_sampling_s = 0
    ctx.engine.evidence_wait_s = 0
    services = UiServices(ctx=ctx, navigate=lambda key: None, notify=lambda text: None)
    widget = ChatPopup(services, size=(400, 520))
    qtbot.addWidget(widget)
    return widget


def _avail() -> QRect:
    return QGuiApplication.primaryScreen().availableGeometry()


def _panel_rect(popup: ChatPopup) -> QRect:
    return popup.geometry().adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)


def _messages(page) -> list[MessageRow]:  # noqa: ANN001
    from PySide6.QtCore import QCoreApplication

    QApplication.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)  # removed rows are deleted later
    return [w for w in page.column_widget.findChildren(MessageRow) if not w.isHidden()]


def _lose_focus(monkeypatch, popup: ChatPopup) -> None:
    """The window was deactivated and another one is active (offscreen has no real focus changes)."""
    monkeypatch.setattr(popup, "isActiveWindow", lambda: False)
    QApplication.sendEvent(popup, QEvent(QEvent.Type.WindowDeactivate))
    QApplication.processEvents()


# --- one assistant, for good -------------------------------------------------------------------------


def test_it_holds_one_compact_assistant_that_survives_hide_and_show(qtbot, popup: ChatPopup) -> None:
    page = popup.assistant
    assert page.compact and page.minimumSizeHint().width() <= MIN_PANEL.width()
    popup.show()
    page.send("hello")  # a greeting: answered at once, nothing measured
    assert len(_messages(page)) == 2
    popup.hide()
    popup.show()
    popup.toggle()
    popup.toggle()
    assert popup.assistant is page and len(_messages(page)) == 2


def test_a_diagnosis_in_flight_lands_while_the_popup_is_hidden(qtbot, popup: ChatPopup, ctx: AppContext,
                                                                monkeypatch) -> None:
    gate = threading.Event()
    real = ctx.engine.diagnose
    monkeypatch.setattr(ctx.engine, "diagnose", lambda text, lang: (gate.wait(5), real(text, lang))[1])
    popup.show()
    popup.assistant.send("My laptop is very slow")
    assert popup.assistant.busy
    popup.hide()
    gate.set()
    qtbot.waitUntil(lambda: bool(popup.assistant.diagnosis_cards) and not popup.assistant.busy, timeout=5000)
    popup.show()
    assert popup.assistant.diagnosis_cards[0].isVisibleTo(popup)


def test_closing_the_window_only_hides_it(qtbot, popup: ChatPopup) -> None:
    popup.show()
    popup.close()
    assert not popup.isVisible() and popup.assistant.parent() is not None


# --- showing, hiding ------------------------------------------------------------------------------------


def test_toggle_and_the_visibility_signal(qtbot, popup: ChatPopup) -> None:
    seen = []
    popup.shown_or_hidden.connect(seen.append)
    popup.toggle()
    assert popup.isVisible()
    popup.toggle()
    assert not popup.isVisible() and seen == [True, False]
    popup.close_button.click()
    assert not popup.isVisible()


def test_escape_closes_even_from_the_composer(qtbot, popup: ChatPopup) -> None:
    popup.show()
    qtbot.keyClick(popup.assistant.input, Qt.Key.Key_Escape)
    assert not popup.isVisible()


def test_the_composer_gets_focus_when_it_opens(qtbot, popup: ChatPopup) -> None:
    popup.show_near(QRect(_avail().right() - 60, 200, 56, 56))
    assert popup.focusWidget() is popup.assistant.input


def test_hides_when_another_window_takes_focus(qtbot, popup: ChatPopup, monkeypatch) -> None:
    popup.show()
    _lose_focus(monkeypatch, popup)
    assert not popup.isVisible()


def test_stays_when_pinned_and_hiding_never_clears_the_conversation(qtbot, popup: ChatPopup, monkeypatch) -> None:
    popup.show()
    popup.assistant.send("hello")
    popup.set_pinned(True)
    _lose_focus(monkeypatch, popup)
    assert popup.isVisible()
    popup.set_pinned(False)
    _lose_focus(monkeypatch, popup)
    assert not popup.isVisible() and len(_messages(popup.assistant)) == 2


def test_does_not_hide_for_its_own_dropdowns_or_when_being_clicked(qtbot, popup: ChatPopup, monkeypatch) -> None:
    popup.show()
    monkeypatch.setattr(QApplication, "activePopupWidget", staticmethod(lambda: popup.menu))  # a list or menu is open
    _lose_focus(monkeypatch, popup)
    assert popup.isVisible()
    monkeypatch.undo()

    popup.show()
    monkeypatch.setattr(popup, "isActiveWindow", lambda: False)
    monkeypatch.setattr(QApplication, "mouseButtons", staticmethod(lambda: Qt.MouseButton.LeftButton))
    monkeypatch.setattr(QCursor, "pos", staticmethod(lambda: popup.geometry().center()))
    QApplication.sendEvent(popup, QEvent(QEvent.Type.WindowDeactivate))
    QApplication.processEvents()
    assert popup.isVisible()  # the pointer is down inside the popup: a click on us, not a click elsewhere


def test_pinned_property_and_signal(qtbot, popup: ChatPopup) -> None:
    seen = []
    popup.pinned_changed.connect(seen.append)
    assert not popup.pinned
    popup.pin_button.click()
    assert popup.pinned and popup.pin_button.accessibleName() == "Unpin"
    popup.set_pinned(True)  # no change, no signal
    popup.set_pinned(False)
    assert seen == [True, False] and not popup.pin_button.isChecked()


def test_constructed_pinned(qtbot, ctx: AppContext) -> None:
    widget = ChatPopup(UiServices(ctx=ctx, navigate=lambda k: None, notify=lambda t: None), pinned=True)
    qtbot.addWidget(widget)
    assert widget.pinned and widget.pin_button.isChecked()


# --- placement ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("where", ["right-middle", "left-middle", "bottom-right", "top-right", "top-left"])
def test_opens_beside_the_launcher_and_stays_on_screen(qtbot, popup: ChatPopup, where: str) -> None:
    avail = _avail()
    size = 56
    x_left, x_right = avail.left() + 8, avail.right() + 1 - size - 8
    spots = {
        "right-middle": QRect(x_right, avail.center().y() - 28, size, size),
        "left-middle": QRect(x_left, avail.center().y() - 28, size, size),
        "bottom-right": QRect(x_right, avail.bottom() + 1 - size - 8, size, size),
        "top-right": QRect(x_right, avail.top(), size, size),
        "top-left": QRect(x_left, avail.top(), size, size),
    }
    anchor = spots[where]
    popup.show_near(anchor)
    panel = _panel_rect(popup)
    assert avail.contains(panel), (where, panel, avail)
    assert not panel.intersects(anchor), (where, panel, anchor)  # never covers the launcher
    if where.endswith("right") or where == "right-middle":
        assert panel.right() < anchor.left() and anchor.left() - panel.right() - 1 == PANEL_GAP
    else:
        assert panel.left() > anchor.right() and panel.left() - anchor.right() - 1 == PANEL_GAP


def test_clamps_inside_the_screen_the_launcher_is_on(qtbot, popup: ChatPopup) -> None:
    avail = _avail()
    popup.show_near(QRect(avail.right() - 20, avail.bottom() - 10, 56, 56))  # half off the corner
    assert avail.contains(_panel_rect(popup))


def test_minimum_size_and_debounced_size_signal(qtbot, popup: ChatPopup) -> None:
    sizes = []
    popup.size_changed.connect(lambda w, h: sizes.append((w, h)))
    popup.show()
    popup.resize(100, 100)
    assert popup.width() >= MIN_PANEL.width() + 2 * SHADOW and popup.height() >= MIN_PANEL.height() + 2 * SHADOW
    for w in (420, 440, 460):
        popup.resize(w, 560)
    assert sizes == []  # nothing while the size is still changing
    qtbot.waitUntil(lambda: len(sizes) == 1, timeout=2000)
    assert sizes == [(460, 560)]


# --- ask / refresh / notify --------------------------------------------------------------------------------


def test_ask_opens_and_sends_once_unless_busy(qtbot, popup: ChatPopup, monkeypatch) -> None:
    sent = []
    monkeypatch.setattr(popup.assistant, "send", sent.append)
    popup.ask("Why is my laptop slow?")
    assert popup.isVisible() and sent == ["Why is my laptop slow?"]
    popup.assistant.busy = True
    before = len(_messages(popup.assistant))
    popup.ask("")  # just opening the chat while busy says nothing
    assert len(_messages(popup.assistant)) == before
    popup.ask("again")  # second review: this used to vanish without a word
    assert sent == ["Why is my laptop slow?"]  # it is not sent...
    assert _messages(popup.assistant)[-1].text_label.text().startswith("I'm still checking")  # ...but the user is told


def test_refresh_and_notify(qtbot, popup: ChatPopup, ctx: AppContext) -> None:
    popup.show()
    assert not popup.demo_badge.isVisible()
    ctx.update_preferences({"demo_mode": True})
    popup.refresh()
    assert popup.demo_badge.isVisible() and "Demo mode" in popup.title_label.toolTip()
    popup.notify("Saved")
    assert popup.toast.isVisible() and popup.toast.text() == "Saved"
    assert popup.toast.parent() is popup.panel  # its own toast: the dashboard's may be hidden


# --- header ------------------------------------------------------------------------------------------------


def test_header_buttons_are_named_and_have_tooltips(popup: ChatPopup) -> None:
    buttons = [popup.dashboard_button, popup.new_button, popup.more_button, popup.pin_button, popup.close_button]
    names = {b.accessibleName() for b in buttons}
    assert names == {"Open dashboard", "New conversation", "More options", "Pin", "Close"}
    for b in buttons:
        assert b.toolTip() and b.focusPolicy() & Qt.FocusPolicy.TabFocus and b.width() >= 32


def test_open_dashboard_and_new_conversation(qtbot, popup: ChatPopup) -> None:
    popup.show()
    with qtbot.waitSignal(popup.open_dashboard_requested, timeout=1000):
        popup.dashboard_button.click()
    popup.assistant.send("hello")
    assert len(_messages(popup.assistant)) == 2
    popup.new_button.click()
    assert _messages(popup.assistant) == []  # only the welcome (not a message) remains
    assert popup.assistant.welcome is not None and popup.assistant.welcome.isVisibleTo(popup)


def test_overflow_menu_sets_language_and_speak_replies(qtbot, popup: ChatPopup, ctx: AppContext) -> None:
    popup.menu.aboutToShow.emit()
    assert popup._language_actions[Language.ENGLISH].isChecked()  # noqa: SLF001
    popup._language_actions[Language.SINHALA].trigger()  # noqa: SLF001
    assert popup.assistant.language is Language.SINHALA and ctx.settings.language is Language.SINHALA
    popup.menu.aboutToShow.emit()
    assert popup._language_actions[Language.SINHALA].isChecked()  # noqa: SLF001
    assert not popup._language_actions[Language.ENGLISH].isChecked()  # noqa: SLF001
    popup._speak_action.trigger()  # noqa: SLF001
    assert ctx.settings.voice_speak_replies is True
    popup.menu.aboutToShow.emit()
    assert popup._speak_action.isChecked()  # noqa: SLF001


def test_header_is_reachable_by_keyboard_in_order(popup: ChatPopup) -> None:
    popup.show()
    order, widget = [], popup.dashboard_button
    for _ in range(8):
        order.append(widget)
        widget = widget.nextInFocusChain()
    header = [popup.dashboard_button, popup.new_button, popup.more_button, popup.pin_button, popup.close_button]
    assert order[:5] == header
    chain = [w for w in order if isinstance(w, QPushButton)]
    assert popup.close_button in chain
