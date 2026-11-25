# Dependencies

These versions were verified together on Windows 11 (build 26200) with Python 3.14.7 on 2026-11-24.
Every package listed is free and open source.

| Package | Version | Licence | Why |
| --- | --- | --- | --- |
| PySide6-Essentials | 6.12.0 | LGPLv3 | Desktop UI (Qt 6). Essentials only: Unstuck needs Core/Gui/Widgets, and the full `PySide6` meta-package adds WebEngine/Addons, which would bloat the PyInstaller build by hundreds of MB. |
| pyqtgraph | 0.14.0 | MIT | Fast live performance charts (pulls in numpy) |
| qtawesome | 1.4.2 | MIT | Professional icon set (Phosphor icons, MIT), so we don't hand-draw SVGs. Pulls in qtpy 2.4.3 (MIT). Added in Phase 1. |
| psutil | 7.2.2 | BSD-3 | CPU, memory, disk, process and network metrics |
| pydantic | 2.14.4 | MIT | Typed, validated models and settings |
| python-dotenv | 1.2.4 | BSD-3 | Loads the optional `.env` file |
| google-genai | 3.6.1 | Apache-2.0 | Official Google Gen AI SDK for the optional Gemini provider |
| httpx | 0.28.1 | BSD-3 | HTTP client for Ollama (and health probes) |
| pytest | 9.2.0 | MIT | Tests |
| pytest-qt | 4.5.0 | MIT | Qt widget tests (run with the `offscreen` platform) |

## Optional: voice (`requirements-voice.txt`, Phase 6)

Not required: without these packages, voice input and spoken replies explain that they are
unavailable, and everything else works. Microphone capture needs no package (Windows `winmm`).

| Package | Version | Licence | Why |
| --- | --- | --- | --- |
| faster-whisper | 1.2.1 | MIT | Whisper speech-to-text on the CPU, locally. The only free local engine with any Sinhala/Tamil support (experimental quality); see [VOICE.md](VOICE.md). Pulls in ctranslate2 (MIT), onnxruntime (MIT), tokenizers (Apache-2.0), huggingface-hub (Apache-2.0), av (BSD). |
| comtypes | 1.5.0 | MIT | Drives Windows SAPI so installed Windows voices can read replies aloud |

These have Python 3.14 Windows wheels, but they have not been installed together in this project
yet: installing them was not permitted in the session that built Phase 6.

Rejected: Vosk (no Sinhala or Tamil models); openai-whisper (pulls in PyTorch, ~2 GB);
QtMultimedia/QtTextToSpeech (PySide6 Addons, hundreds of MB); sounddevice (not needed with winmm).

Planned for later phases (not installed yet): PyInstaller for packaging.

## Notes

- If you install the full `PySide6` meta-package and later uninstall its extras, Qt's
  shared DLLs are removed with them. Repair it with
  `pip install --force-reinstall --no-deps PySide6-Essentials==6.12.0 shiboken6==6.12.0`.
- If pip stalls on the large Qt wheels, add `--timeout 60` to the install command.
