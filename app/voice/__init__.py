"""Optional voice input/output in English, Sinhala and Tamil (see docs/VOICE.md).

models.py        audio clips (memory only), transcripts, support levels, errors
microphone.py    Windows microphone capture (winmm) and privacy-switch check
stt.py           Whisper on this laptop (faster-whisper); script and confidence checks
tts.py           installed Windows voices (registry) spoken through SAPI (comtypes)
gemini_live.py   optional cloud transcription behind a feature flag
service.py       engine choice, fallbacks, never-stored recordings
conversation.py  "fix it" requests and spoken replies
"""
