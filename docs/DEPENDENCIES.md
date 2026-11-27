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

Not required: without this package, spoken replies explain that they are unavailable, and everything
else works. Microphone capture and Voice mode need no package (Windows `winmm` and the Gemini API).

| Package | Version | Licence | Why |
| --- | --- | --- | --- |
| comtypes | 1.5.0 | MIT | Drives Windows SAPI so installed Windows voices can read replies aloud |

`comtypes` has a Python 3.14 Windows wheel.

Rejected: Vosk (no Sinhala or Tamil models); openai-whisper (pulls in PyTorch, ~2 GB);
faster-whisper (removed 2026-11-27: Whisper base could not transcribe Sinhala, 107% character error rate;
voice input is now Voice mode on Gemini Live);
QtMultimedia/QtTextToSpeech (PySide6 Addons, hundreds of MB); sounddevice (not needed with winmm).

Planned for later phases (not installed yet): PyInstaller for packaging.

## Notes

- If you install the full `PySide6` meta-package and later uninstall its extras, Qt's
  shared DLLs are removed with them. Repair it with
  `pip install --force-reinstall --no-deps PySide6-Essentials==6.12.0 shiboken6==6.12.0`.
- If pip stalls on the large Qt wheels, add `--timeout 60` to the install command.
