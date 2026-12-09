# Voice (English, Sinhala, Tamil)

Voice is an extra way in and out of the same conversation. Typing, diagnosis and fixes never depend on it,
and every voice failure ends with an explanation while the text interface keeps working. Audio exists only
in memory and is never written to disk (a static test checks that the voice code never writes files).

- **Voice in: Voice mode** (below), a hands-free conversation on Gemini Live. It is the only voice input.
- **Voice out without Voice mode: "Speak replies"**, which reads replies aloud with an installed Windows voice.

Code: `app/voice/` (models, microphone, playback, live_session, tts, service, conversation), UI in
`app/ui/voice_mode.py`, `app/ui/components/voice_orb.py`, `voice_mode_panel.py`, `voice_bar.py` and
`app/ui/voice_controller.py`, strings in `app/i18n/voice_catalog.py`.

## What was investigated (not assumed)

| Engine | English | Sinhala | Tamil | Outcome |
| --- | --- | --- | --- | --- |
| Windows speech recognition (SAPI / OneCore) | ✅ | ❌ | ❌ | Recognisers exist only for a few languages; this laptop has en-US only. |
| Vosk (offline) | ✅ | ❌ | ❌ | The official model list has no Sinhala or Tamil model (checked 2026-11-25). |
| Whisper (`faster-whisper`, local) | ✅ | ❌ base: 107% CER, no Sinhala script | ⚠️ low | **Removed 2026-11-27.** Could not transcribe Sinhala. |
| Gemini `generateContent` on a finished clip | – | ✅ 7% CER (8 clips) | not measured | Removed: Voice mode covers it, hands-free. |
| **Gemini Live** (cloud) | ✅ | ✅ | ✅ | **Used by Voice mode.** Measured below. |
| Windows voices (speech output) | ✅ David, Zira, Mark | ❌ none exists | ⚠️ "Microsoft Valluvar" if the Tamil speech feature is added | Detected at runtime from the registry. |

## Voice mode: a hands-free conversation (Gemini Live; English, Sinhala, Tamil)

A ChatGPT-style voice screen inside the chat popup. The **mic icon in the text box** (or `Ctrl+M`) opens it.
The top of the popup becomes an animated **orb** with a status line and four controls, and the chat stays
visible below it, so the diagnosis, the fix card and the **APPROVE FIX** button are always in view. You just
talk; Unstuck answers out loud; then it listens again.

- **Turn on:** Settings → Voice → "Voice mode, hands-free (Gemini Live, cloud)" (`GEMINI_VOICE_MODE_ENABLED`,
  off by default). If it is off, the mic asks "Turn on Voice mode? It sends your voice, and your name if you set one, to Google Gemini
  while it is open." with **Turn on** / **Not now**. One click saves the setting and starts listening. Offline or
  without a Gemini key it explains why instead.
- **States** (the orb and status line show them): Listening (the orb swells with your voice), Thinking
  (a turning arc), Speaking (ripples), Interrupted (quick collapse), Muted (grey), Error (red).
  Connecting also shows as Thinking.
- **Controls:** mute (really closes the microphone), interrupt (also tap the orb or press Space), keyboard
  (shows the text box; typed messages are answered aloud too) and end.
- **Hands-free turns:** the microphone is streamed only while listening, never while Unstuck is thinking
  or speaking (so it can't hear itself; the laptop has no echo cancellation). Gemini detects the end of
  your turn. After Unstuck finishes, it listens again by itself.
- **Language:** Voice mode listens and speaks in the language chosen in the popup's menu (⋮ → Language:
  English, Sinhala or Tamil), shown as "Listening in Sinhala…". The language is told to Gemini Live
  (`language_codes`), which fixes most wrong-script guesses. Changing the language while Voice mode is open
  reconnects it in the new language; replies (text and speech) follow the same language.
- **Rules still decide.** Gemini Live only *hears* (returns the words you said) and *speaks* (reads the
  text it is given). Your words go into the normal assistant path: a "Voice message" bubble (the words are
  not shown in the chat, only kept in the local session history like typed text), the rules diagnose, the fix
  card appears. After a diagnosis the spoken answer is a short summary (`conversation.spoken_reply`). Voice
  never approves a fix.
- **Speaking over a busy Unstuck:** if you talk while the last problem is still being checked, Unstuck says
  "I'm still checking your last problem. Please try again in a moment." (in writing and aloud, in the chat's
  language) instead of dropping what you said.
- **Privacy:** while it is open, your voice (only while listening) and the text to be spoken are streamed
  to Google Gemini, English included. Unless process names may be shared with cloud AI, every app name Unstuck
  recognises in the text to be spoken (the names it measured or was told about, and any word ending in ".exe")
  is replaced by `voice.app_phrase` ("the app shown on screen", in the reply's
  language) before it is sent (`VoiceController.live_text`); a reply whose names can't be hidden is shown but
  not spoken. Your own voice is sent as audio by design: anything you say, app names included, reaches Google. When Voice mode opens it says "Hi <your name>! How can I help you today?" (skipped during a red alert), so the name from Settings, if you set one, is sent to Google as part of that spoken text. The name is used only if Voice mode was turned on under the wording that mentions it (`voice_name_consent`); someone who turned it on earlier hears "Hi! How can I help you today?" until they turn it off and on again. It is never sent to any other AI service. Nothing is stored; the audit log records `voice.mode` started/ended
  with `local: false`, never the words. It ends when you press end, hide the popup or quit, and is never
  used offline. The popup is kept open while it runs (pinned), then goes back.
- **Failures:** a clear message on the orb ("Tap the orb to try again"): no key or access, microphone
  blocked or in use, connection dropped, or a reply that never finishes (60 s watchdog).

How it works (code: `app/voice/live_session.py`, `playback.py`, `microphone.py`, `app/ui/voice_mode.py`).
Measured 2026-11-27 (`gemini-3.8-live`, free tier):

- Live models are only listed on the **v1beta** API; the SDK default (v1) lists none. Audio must be
  streamed in small chunks as it is recorded, followed by silence; one big block is never answered.
- It transcribed an English test sentence exactly in 9/9 runs. The model also answers on its own, so it is told
  to reply "OK" and that reply is never played. Our `SAY: <text>` was read back word for word (25/25 words),
  first audio ~0.5 s after sending (`gemini-3.1-flash-live-preview` ~0.8 s, `gemini-2.5-flash-native-audio`
  ~1.5 s). The model is set with `GEMINI_VOICE_MODEL` (default `gemini-3.8-live`, with
  `gemini-3.1-flash-live-preview` as the fallback).
- The server ends a turn only when the sentence would have finished playing. New input during a turn
  is a barge-in: it sends `interrupted` and an end-of-turn for the old sentence within ~0.3 s. So after an
  interruption the next sentence is sent at once (0.5 s to first audio, instead of waiting ~9 s) and the
  extra end-of-turn is counted.
- The player (`PcmPlayer`) plays the 24 kHz voice through winmm `waveOut` from memory; `stop()` clears
  6 s of queued audio in 0.02 s. The microphone streams 100 ms chunks (`WinmmRecorder(on_chunk=...)`)
  and keeps nothing.

Sinhala and Tamil (public recordings: OpenSLR 30 Sinhala, OpenSLR 65 Tamil; in memory only):

| | Hearing, language not told (10 clips) | Hearing, language told (used) | Speaking our replies |
| --- | --- | --- | --- |
| Tamil | CER 5%, 100% Tamil script | CER 6% (8 clips) | exact (CER 1%) |
| Sinhala | CER 24%, 84% Sinhala script | CER 11% (5 clips) | short replies exact; the long fix reply round-trips at CER 10 to 15% |
| English | fine | fine | exact |

Not done yet: real room noise over a long session, and the session limit of Live (it reconnects only when
you tap the orb).

## Speak replies (Windows voices)

"Speak replies" (assistant header menu or Settings) reads Unstuck's replies to **typed** messages aloud with
an installed Windows voice for the conversation language, through SAPI. This needs the optional `comtypes`
package; without it, the app says so. While Voice mode is open, Gemini Live speaks every reply instead.

- **English:** works with the voices Windows ships (David, Zira, Mark).
- **Sinhala:** no free local Sinhala voice exists, so replies are text only, and Unstuck says so once. It never
  pretends audio was produced. (Voice mode can speak Sinhala through Gemini Live.)
- **Tamil:** works only if a Tamil Windows voice is installed (Windows Settings → Time & language → Speech).
- A strip above the text box shows "Speaking with <voice>" with a Stop button.

## Conversation

| Employee | Unstuck |
| --- | --- |
| "My laptop is very slow." (typed) | "I'll check your device performance." Then the evidence-based diagnosis, in the conversation language. |
| "My laptop is very slow." (in Voice mode) | A "Voice message" bubble, then the same text replies. Unstuck says "I'll check your device performance." and, after the diagnosis, a short spoken summary. |
| Sinhala or Tamil chosen in the language menu | The same, in that language. Replies carry an English caption: the same rules rendered in English, never machine-translated, so the numbers are identical. |
| "Fix it" / "හදන්න" / "சரி செய்" | Brings the suggested fix's dry-run card back into view (with a fresh dry run if the old one is about to expire): "Press APPROVE FIX. Nothing runs until you do." It **never** approves. With no pending fix, it asks what's wrong. |

Conversation history (diagnostic sessions) stores the user's original words, in the original language,
including spoken ones. They stay on the laptop and are not shown in the chat.

## Setup

Voice mode needs only a Gemini API key (`GEMINI_API_KEY`) and no extra package. For "Speak replies":

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-voice.txt
```

| Variable | Default | Meaning |
| --- | --- | --- |
| `GEMINI_VOICE_MODE_ENABLED` | `false` | Allow Voice mode (it streams your voice to Google while open) |
| `GEMINI_VOICE_MODEL` | `gemini-3.8-live` | The Gemini Live model for Voice mode |
| `UNSTUCK_SPEAK_REPLIES` | `false` | Read replies to typed messages aloud when a Windows voice exists |

Settings saved by earlier versions (`UNSTUCK_VOICE_MODEL`, `GEMINI_LIVE_*`, `GEMINI_STT_ENABLED`) are ignored.
