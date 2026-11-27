"""Optional voice input/output in English, Sinhala and Tamil (see docs/VOICE.md).

models.py        audio clips (memory only), transcripts, support levels, errors
microphone.py    Windows microphone capture (winmm) and privacy-switch check
tts.py           installed Windows voices (registry) spoken through SAPI (comtypes): "Speak replies"
playback.py      plays the Gemini Live voice (raw PCM, in memory) through the speaker
live_session.py  one Gemini Live conversation: hears the user, speaks the text it is given (Voice mode)
service.py       spoken replies with Windows voices; never-stored audio
conversation.py  "fix it" requests and spoken replies
"""
