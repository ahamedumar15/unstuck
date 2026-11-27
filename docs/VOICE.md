# Voice assistant (English, Sinhala, Tamil)

Voice is an extra way in and out of the same conversation. Typing, diagnosis and fixes never
depend on it, and every voice failure ends with an explanation and the text interface still
working. Recordings exist only in memory and are discarded right after transcription.

Code: `app/voice/` (models, microphone, stt, tts, gemini_live, service, conversation), UI in
`app/ui/voice_controller.py` and `app/ui/components/voice_bar.py`, strings in
`app/i18n/voice_catalog.py`. Hands-free **Voice mode** (orb, Gemini Live) is described below.

## What actually supports Sinhala and Tamil (investigated, not assumed)

| Engine | English | Sinhala | Tamil | Notes |
| --- | --- | --- | --- | --- |
| Windows speech recognition (SAPI / OneCore) | ✅ | ❌ | ❌ | Recognisers exist only for a few languages; this laptop has en-US only. |
| Vosk (offline) | ✅ | ❌ | ❌ | The official model list has no Sinhala or Tamil model (checked 2026-11-25). |
| **Whisper** (`faster-whisper`, local) | ✅ | ❌ base: 107% CER, no Sinhala script | ⚠️ experimental | Trained on both, but accuracy is low, especially with laptop-sized models. **Used by Unstuck.** |
| **Gemini** `generateContent` (cloud, optional) | (not used) | ✅ 7% CER (SLR30, 8 clips) | not measured | Off by default; sends Sinhala/Tamil recordings to Google. See below. |
| Gemini Live (cloud, optional) | depends on key | depends on key | depends on key | The test key had **no** Live-capable model (`bidiGenerateContent`) on 2026-11-25. |
| Windows voices (speech output) | ✅ David, Zira, Mark | ❌ none exists | ⚠️ "Microsoft Valluvar" if the Tamil speech feature is added | Detected at runtime from the registry. |

Consequences:

- **English:** speech input (Whisper) and spoken replies (installed Windows voice).
- **Sinhala and Tamil speech input** are labelled *experimental*. There is no review step, so if the text doesn't come back in the expected script (for example Sinhala speech returned in Latin letters), or engine confidence is low, the message is not sent and Unstuck asks the user to repeat or type.
- **Sinhala spoken replies:** no free local Sinhala voice exists, so replies are text only and Unstuck says so once. It never pretends audio was produced.
- **Tamil spoken replies:** these work only if a Tamil Windows voice is installed (Windows Settings → Time & language → Speech).

## Speech input

1. The mic button (or Ctrl+M) starts recording.
   - Before recording, Unstuck checks Windows' microphone privacy switches. When desktop apps are blocked, Windows opens the device anyway but delivers silence, so the check comes first.
   - Audio is recorded with Windows' own `winmm` API (16 kHz mono, in memory, no extra package).
   - The bar shows a pulsing recording dot, the elapsed time and a level meter.
   - Recording stops automatically after 30 s.
2. Stop starts transcription on a worker thread ("Turning your speech into text with Whisper base…"). These clips are rejected with a clear message:
   - too short (under 0.4 s);
   - silent (the wrong microphone may be selected);
   - entirely zero (the microphone is blocked).
3. **The transcript is sent straight away. There is no review step.** The chat shows a user bubble with a mic icon and the words **"Voice message"** (translated). The recognised words are not shown in the chat, and neither is a caption. The words are still what gets diagnosed, and they are kept in the local session history like typed text.
4. **Doubtful speech is not sent.** Without a review step, a transcript that fails the checks below is dropped. Unstuck replies in the chat, and says aloud, "Sorry, I didn't catch that. Please try again, or type it." Nothing is measured or stored. The checks (`stt.is_unclear`) apply to local Whisper transcripts only:
   - Sinhala/Tamil text where less than half the letters are in the language's script (for example, Sinhala returned in Latin letters);
   - engine confidence below 0.45.
5. Every other error is explained, with **Retry**, **Type instead** and, for privacy blocks, **Open microphone settings**. The error cases are:
   - permission blocked;
   - no microphone;
   - microphone busy;
   - recognition not installed;
   - recognition failed;
   - nothing recognised.

The audit log records that speech was transcribed: the engine, language, length in seconds and
character count. It never records the words or the audio. A static test checks that the voice
code never writes files.

## Speech output

**Voice in, voice out.** When the user's last message was spoken, Unstuck answers out loud even if
"Speak replies" is off. Typed messages are answered aloud only when "Speak replies" (assistant
header or Settings) is on. The mic never reopens by itself (push-to-talk).

What is spoken:

- short replies (the acknowledgement, small talk, "fix it" prompts, "didn't catch that"): the text on screen;
- after a diagnosis: **a short summary** (`conversation.spoken_reply`), not the whole explanation.
  Example: "The likely cause is Teams.exe keeping the processor busy. I suggest: Close Teams.exe.
  Press Approve on screen if you want me to do it." It is built from the rule-based factor and the
  registry action title, so names and numbers match the screen. When no safe fix exists it offers
  the IT ticket; when nothing is wrong it reads the one-sentence "nothing found" explanation.

The diagnosis card, the fix card and the APPROVE FIX / REJECT FIX buttons appear in the chat exactly
as for typed messages. Voice never approves anything.

It uses an installed Windows voice for the conversation language, through SAPI. This needs the
optional `comtypes` package; without it, the app says so. Unstuck never talks over you: speech
output is skipped while you are recording or while speech is being transcribed, and it can be
stopped at any time.

## Sinhala and Tamil speech with Gemini (optional, behind a feature flag)

Whisper can't transcribe Sinhala on this hardware, so Sinhala/Tamil recordings can be sent to the
regular Gemini API (`generateContent` with the clip as inline WAV audio). This is not the Live API.

Measured on 2026-11-26 on the first 8 clips of OpenSLR SLR30 (Sinhala studio speech, CC BY-SA 4.0).
CER ignores spaces and punctuation:

| Engine | Mean CER | Sinhala script | Time per clip |
| --- | --- | --- | --- |
| Whisper base (local) | 107% (romanised or garbled) | 0% | 3–21 s |
| Gemini `gemini-3.5-flash-lite` (free tier) | **7%** (2 of 8 exact) | 100% | 3–10 s |

This is studio speech, so real-world accuracy will be lower. Tamil has not been measured yet.

- **Off by default:** `GEMINI_STT_ENABLED=false`, or **Settings → Voice → Sinhala & Tamil speech with
  Gemini**. It's never used in offline mode or without a key.
- **Sinhala and Tamil only.** English is still transcribed on this laptop.
- **Same safeguards as local speech:** the clip lives only in memory, and the WAV header is built in
  memory (`gemini_stt.wav_bytes`). The script check is skipped: Gemini often writes
  Sinhala speech as Singlish ("mage computer eka slow"), which is how people speak and which the
  diagnosis understands ("slow", "hang", "internet"). It uses the same models, retry and fallback as the diagnosis explanations
  (`GeminiProvider.transcribe_audio`).
- **Falls back safely:** on quota, network or API errors, the same clip is transcribed locally.
- **Privacy:** when the flag is on, Sinhala/Tamil recordings are sent to Google for transcription.
  Unstuck keeps no copy, and the audit log records `local: false` but never the words.

## Voice mode: a hands-free conversation (Gemini Live; English, Sinhala, Tamil)

A ChatGPT-style voice screen inside the chat popup. In the popup the **mic icon in the text box**
(or `Ctrl+M`) opens it; there is no Whisper push-to-talk there any more (the older push-to-talk code
remains for the dashboard's assistant page). The top of the popup becomes an animated **orb** with a status line and four controls, and the chat
stays visible below it, so the diagnosis, the fix card and the **APPROVE FIX** button are always in
view. You just talk; Unstuck answers out loud; then it listens again.

- **Turn on:** Settings → Voice → "Voice mode, hands-free (Gemini Live, cloud)" (`GEMINI_VOICE_MODE_ENABLED`,
  off by default). Needs a Gemini key and offline mode off. The button explains what is missing.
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
  text it is given). Your words go into the normal assistant path: a "Voice message" bubble, the rules
  diagnose, the fix card appears. The spoken answers are the same short summaries as before. Voice never
  approves a fix.
- **Privacy:** while it is open, your voice (only while listening) and the text to be spoken are streamed
  to Google Gemini, English included. Nothing is stored; the audit log records `voice.mode` started/ended
  with `local: false`, never the words. It ends when you press end, hide the popup or quit, and is never
  used offline. The popup is kept open while it runs (pinned), then goes back.
- **Failures:** a clear message on the orb ("Tap the orb to try again"): no key or access, microphone
  blocked, connection dropped, or a reply that never finishes (60 s watchdog).

How it works (code: `app/voice/live_session.py`, `playback.py`, `app/ui/voice_mode.py`,
`components/voice_orb.py`, `components/voice_mode_panel.py`). Measured 2026-11-27 with synthetic speech
(`gemini-3.8-live`, free tier):

- Live models are only listed on the **v1beta** API; the SDK default (v1) lists none. Audio must be
  streamed in small chunks as it is recorded, followed by silence; one big block is never answered.
  This is why the older `gemini_live.py` (one clip, v1) could not work.
- It transcribed the sentence exactly in 9/9 runs. The model also answers on its own, so it is told to
  reply "OK" and that reply is never played. Our `SAY: <text>` was read back word for word (25/25 words),
  first audio ~0.5 s after sending (`gemini-3.1-flash-live-preview` ~0.8 s, `gemini-2.5-flash-native-audio`
  ~1.5 s). The model is set with `GEMINI_VOICE_MODEL` (default `gemini-3.8-live`, with `gemini-3.1-flash-live-preview`
  as the fallback).
- The server ends a turn only when the sentence would have finished playing. New input during a turn
  is a barge-in: it sends `interrupted` and an end-of-turn for the old sentence within ~0.3 s. So after an
  interruption the next sentence is sent at once (0.5 s to first audio, instead of waiting ~9 s) and the
  extra end-of-turn is counted.
- The player (`PcmPlayer`) plays the 24 kHz voice through winmm `waveOut` from memory; `stop()` clears
  6 s of queued audio in 0.02 s. The microphone streams 100 ms chunks (`WinmmRecorder(on_chunk=...)`)
  and keeps nothing.

Sinhala and Tamil (measured 2026-11-27 on public recordings: OpenSLR 30 Sinhala, OpenSLR 65 Tamil; Live
`gemini-3.8-live`, in memory only):

| | Hearing, language not told (10 clips) | Hearing, language told | Speaking our replies |
| --- | --- | --- | --- |
| Tamil | CER 5%, 100% Tamil script | CER 6% (8 clips) | exact (CER 1%) |
| Sinhala | CER 24%, 84% Sinhala script | CER 11% (5 clips) | short replies exact; the long fix reply round-trips at CER 10 to 15% |
| English | fine | fine | exact |

Not done yet: real room noise over a long session, and the session limit of Live (it reconnects only when
you tap the orb).

## Gemini Live (optional, behind a feature flag)

- **Off by default:** `GEMINI_LIVE_ENABLED=false`. It is never used in offline mode or without a key.
- **Checked before use:**
  - **Check Gemini Live** (Settings) lists the key's models and looks for `bidiGenerateContent`. A missing Live model, a rejected key, free-tier quota limits (429) and model errors (404) are each explained.
  - `GEMINI_LIVE_MODEL` can pin a model. If it is empty, the first Live model available to the key is used.
- **Used for input transcription only.** The model's own reply is ignored, and diagnosis still comes from the rules.
- **Falls back safely.** On disconnection, a timeout (20 s) or any API error, the same in-memory clip is transcribed locally, with a note saying so.
- **Privacy:** the clip is streamed to Google only while the flag is on. Unstuck keeps no copy.

## Conversation

| Employee | Unstuck |
| --- | --- |
| "My laptop is very slow." (typed) | "I'll check your device performance." Then the evidence-based diagnosis, in the conversation language. |
| "My laptop is very slow." (spoken) | A "Voice message" bubble, then the same text replies. Unstuck says "I'll check your device performance." and, after the diagnosis, a short spoken summary. |
| Speaks in Sinhala or Tamil | A "Voice message" bubble in that language. Replies are in Sinhala or Tamil, each with an English caption: the same rules rendered in English, never machine-translated, so the numbers are identical. With no Windows voice for the language, replies are text only, and Unstuck says so once. |
| Speech that isn't recognised clearly | Nothing is sent. "Sorry, I didn't catch that. Please try again, or type it." |
| "Fix it" / "හදන්න" / "சரி செய்" | Brings the suggested fix's dry-run card back into view (with a fresh dry run if the old one is about to expire): "Press APPROVE FIX. Nothing runs until you do." It **never** approves. With no pending fix, it asks what's wrong. |

Conversation history (diagnostic sessions) stores the user's original words, in the original
language, including spoken ones. They stay on the laptop and are not shown in the chat.

## Setup

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-voice.txt
```

Then choose a model size in **Settings → Voice** (tiny ~75 MB, base ~145 MB, small ~480 MB; larger
models are better for Sinhala and Tamil) and press **Download speech model**, or let it download on
first use. In offline mode nothing is downloaded, and voice input is unavailable until a model is
present.

| Variable | Default | Meaning |
| --- | --- | --- |
| `UNSTUCK_VOICE_MODEL` | `base` | Whisper model: `tiny`, `base` or `small` |
| `UNSTUCK_SPEAK_REPLIES` | `false` | Read replies aloud when a voice exists |
| `GEMINI_LIVE_ENABLED` | `false` | Feature flag for Gemini Live transcription |
| `GEMINI_LIVE_MODEL` | *(empty)* | Pin a Live model; empty = first available to the key |
