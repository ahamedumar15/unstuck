"""Speech output with installed Windows voices (SAPI).

Voices are discovered from the registry (standard library only), so Unstuck can always say
exactly which languages have a voice on this laptop. Speaking needs the optional ``comtypes``
package to drive SAPI. If a language has no voice, nothing is "spoken" and the reply stays
text-only; Unstuck never pretends audio was produced.

Windows ships English voices. A Tamil voice ("Microsoft Valluvar", ta-IN) can be added as an
optional Windows language feature; Windows has no Sinhala voice. Detection is done at runtime.
"""

from __future__ import annotations

import importlib.util
import logging
import sys
import threading
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from app.voice.models import SpeakResult, SupportLevel

logger = logging.getLogger(__name__)

VOICE_ROOTS = (
    (r"SOFTWARE\Microsoft\Speech\Voices\Tokens", False),  # classic desktop SAPI voices
    (r"SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens", True),  # newer OneCore voices
)
# Windows primary language IDs (LCID & 0x3FF)
PRIMARY_LANGUAGE = {0x09: "en", 0x5B: "si", 0x49: "ta"}
SVSF_ASYNC, SVSF_PURGE = 1, 2


class WindowsVoice(BaseModel):
    model_config = ConfigDict(frozen=True)

    token_id: str  # full registry path of the voice token
    name: str
    languages: tuple[str, ...]  # en / si / ta
    onecore: bool = False


def _languages(attribute: str) -> tuple[str, ...]:
    out = []
    for part in attribute.split(";"):
        try:
            lang = PRIMARY_LANGUAGE.get(int(part.strip(), 16) & 0x3FF)
        except ValueError:
            continue
        if lang and lang not in out:
            out.append(lang)
    return tuple(out)


def installed_voices() -> list[WindowsVoice]:
    """Voices registered with Windows (both desktop and OneCore)."""
    if sys.platform != "win32":
        return []
    import winreg

    voices: list[WindowsVoice] = []
    for path, onecore in VOICE_ROOTS:
        try:
            root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path)
        except OSError:
            continue
        with root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                token = winreg.EnumKey(root, i)
                try:
                    with winreg.OpenKey(root, token + r"\Attributes") as attrs:
                        lang = str(winreg.QueryValueEx(attrs, "Language")[0])
                        name = str(winreg.QueryValueEx(attrs, "Name")[0])
                except OSError:
                    continue
                voices.append(WindowsVoice(token_id=rf"HKEY_LOCAL_MACHINE\{path}\{token}", name=name,
                                           languages=_languages(lang), onecore=onecore))
    return voices


class SpeechSynthesizer(Protocol):
    def support(self, lang: str) -> tuple[SupportLevel, str | None, str]: ...  # (level, voice, reason)

    def speak(self, text: str, lang: str, stop: threading.Event) -> SpeakResult: ...


class SapiSynthesizer:
    """Speaks through Windows SAPI with a voice that matches the conversation language."""

    def __init__(self, voices=installed_voices) -> None:  # noqa: ANN001
        self._voices = voices

    @staticmethod
    def engine_problem() -> str | None:
        if sys.platform != "win32":
            return "Windows speech is only available on Windows"
        if importlib.util.find_spec("comtypes") is None:
            return "the 'comtypes' package is not installed"
        return None

    def voice_for(self, lang: str) -> WindowsVoice | None:
        matches = [v for v in self._voices() if lang in v.languages]
        # Desktop tokens first: they always work through SAPI 5; OneCore tokens usually do too.
        return next((v for v in matches if not v.onecore), matches[0] if matches else None)

    def support(self, lang: str) -> tuple[SupportLevel, str | None, str]:
        voice = self.voice_for(lang)
        if voice is None:
            return SupportLevel.UNAVAILABLE, None, "no_voice"
        problem = self.engine_problem()
        if problem:
            return SupportLevel.UNAVAILABLE, voice.name, problem
        return SupportLevel.SUPPORTED, voice.name, ""

    def speak(self, text: str, lang: str, stop: threading.Event) -> SpeakResult:
        """Blocking until spoken or stopped. Run on a worker thread."""
        level, voice_name, reason = self.support(lang)
        if level is SupportLevel.UNAVAILABLE:
            return SpeakResult(spoken=False, voice=voice_name, reason=reason)
        voice = self.voice_for(lang)
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        try:
            sp = comtypes.client.CreateObject("SAPI.SpVoice")
            token = _find_token(voice.token_id)
            if token is not None:
                sp.Voice = token
            sp.Speak(text, SVSF_ASYNC)
            while not sp.WaitUntilDone(100):
                if stop.is_set():
                    sp.Speak("", SVSF_ASYNC | SVSF_PURGE)  # stop immediately
                    return SpeakResult(spoken=True, voice=voice.name, reason="stopped")
            return SpeakResult(spoken=True, voice=voice.name)
        except Exception as exc:  # a broken voice must never break the conversation
            logger.warning("Speaking failed", exc_info=True)
            return SpeakResult(spoken=False, voice=voice.name, reason=f"{type(exc).__name__}")
        finally:
            comtypes.CoUninitialize()


def _find_token(token_id: str):  # noqa: ANN202
    import comtypes.client

    category_path, _, _ = token_id.rpartition("\\Tokens\\")
    category = comtypes.client.CreateObject("SAPI.SpObjectTokenCategory")
    category.SetId(category_path, False)
    tokens = category.EnumerateTokens()
    for i in range(tokens.Count):
        token = tokens.Item(i)
        if token.Id.lower() == token_id.lower():
            return token
    return None
