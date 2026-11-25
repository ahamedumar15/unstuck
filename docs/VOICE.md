# Voice assistant (English, Sinhala, Tamil)

Voice is an extra way in and out of the same conversation. Typing, diagnosis and fixes never
depend on it, and every voice failure ends with an explanation and the text interface still
working. Recordings exist only in memory and are discarded right after transcription.

Code: `app/voice/` (models, microphone, stt, tts, gemini_live, service, conversation), UI in
`app/ui/voice_controller.py` and `app/ui/components/voice_bar.py`, strings in
`app/i18n/voice_catalog.py`.

## What actually supports Sinhala and Tamil (investigated, not assumed)

| Engine | English | Sinhala | Tamil | Notes |
| --- | --- | --- | --- | --- |
| Windows speech recognition (SAPI / OneCore) | ✅ | ❌ | ❌ | Recognisers exist only for a few languages; this laptop has en-US only. |
| Vosk (offline) | ✅ | ❌ | ❌ | The official model list has no Sinhala or Tamil model (checked 2026-11-25). |
| **Whisper** (`faster-whisper`, local) | ✅ | ⚠️ experimental | ⚠️ experimental | Trained on both, but accuracy is low, especially with laptop-sized models. **Used by Unstuck.** |
| Gemini Live (cloud, optional) | depends on key | depends on key | depends on key | The test key had **no** Live-capable model (`bidiGenerateContent`) on 2026-11-25. |
| Windows voices (speech output) | ✅ David, Zira, Mark | ❌ none exists | ⚠️ "Microsoft Valluvar" if the Tamil speech feature is added | Detected at runtime from the registry. |

Consequences:

- **English:** speech input (Whisper) and spoken replies (installed Windows voice).
- **Sinhala and Tamil speech input** are labelled *experimental*. Every transcript is shown in an editable preview before it is sent. If the text doesn't come back in the expected script (for example Sinhala speech returned in Latin letters), it is flagged. Low engine confidence is flagged too.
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
3. The preview shows the recognised text, which you can edit, with an English caption for Sinhala/Tamil and any caveats. You then choose **Send**, **Retry** or **Discard**. The caption comes from Whisper's own speech-to-English translation; if you edit the text, the caption is removed because it no longer matches.
4. Every error is explained, with **Retry**, **Type instead** and, for privacy blocks, **Open microphone settings**. The error cases are:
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

"Speak replies" (assistant header or Settings) reads Unstuck's replies aloud. It reads exactly the
text on screen: the acknowledgement, the diagnosis explanation and the fix prompts. It uses an
installed Windows voice for the conversation language, through SAPI. This needs the optional
`comtypes` package; without it, the app says so. Unstuck never talks over you: speech output is
skipped while you are recording or reviewing a transcript, and it can be stopped at any time.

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
| "My laptop is very slow." (spoken or typed) | "I'll check your device performance." Then the evidence-based diagnosis, in the conversation language. |
| Speaks in Sinhala or Tamil | The transcript keeps the original words, with an English caption. Replies are in Sinhala or Tamil, each with an English caption: the same rules rendered in English, never machine-translated, so the numbers are identical. |
| "Fix it" / "හදන්න" / "சரி செய்" | Brings the suggested fix's dry-run card back into view (with a fresh dry run if the old one is about to expire): "Press APPROVE FIX. Nothing runs until you do." It **never** approves. With no pending fix, it asks what's wrong. |

Conversation history (diagnostic sessions) stores the user's original words, in the original
language.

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
