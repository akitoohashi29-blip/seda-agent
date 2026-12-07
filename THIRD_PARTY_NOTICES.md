# Third-party notices

Seda Agent bundles the following third-party components. It builds on the
original [Seda](https://github.com/akitoohashi29-blip/seda) dictation app.

## tinyasr

- **Files:** `tinyasr.dll`, `models/en-fa.tzf`
- **Project:** https://github.com/dkaraush/tinyasr
- **License:** GNU General Public License v3.0

`tinyasr.dll` is a Windows build of the tinyasr engine. The `en-fa.tzf` model is
the Persian + English model published with the tinyasr project. The
corresponding tinyasr source is available from the project above. Seda Agent is
therefore also distributed under GPL-3.0 (see `LICENSE`).

## Silero VAD

- **File:** `models/silero_vad.onnx`
- **Project:** https://github.com/snakers4/silero-vad
- **License:** MIT

## Inter

- **Files:** `fonts/Inter-*.ttf`
- **Project:** https://github.com/rsms/inter
- **License:** SIL Open Font License 1.1 (see `fonts/INTER-LICENSE.txt`)

## Vazirmatn

- **Files:** `fonts/Vazirmatn-*.ttf`
- **Project:** https://github.com/rastikerdar/vazirmatn
- **License:** SIL Open Font License 1.1 (see `fonts/VAZIRMATN-LICENSE.txt`)

## Windows SAPI

Text-to-speech uses the `System.Speech` API built into Windows. No speech
engine, voice, or audio data is bundled with Seda Agent, and nothing is sent to
a network service for synthesis.

## Python packages

The runtime dependencies in `requirements.txt` are distributed under their
respective licenses.
