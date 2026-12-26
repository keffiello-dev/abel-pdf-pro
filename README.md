# ABEL PDF Pro

[![Windows build](https://github.com/keffiello-dev/abel-pdf-pro/actions/workflows/windows-build.yml/badge.svg)](https://github.com/keffiello-dev/abel-pdf-pro/actions/workflows/windows-build.yml)

Windows desktop application, released as free software under GNU AGPL version 3 or later. This repository starts from the source snapshot included in the local Microsoft Store package **5.6.1.0**, matching the package name and version displayed in Partner Center. CI adds a new build path; its output is not claimed to be byte-identical to the existing Store binary.

## Download and build

Open **Actions → Windows build → a successful run → Artifacts** to download the unsigned Windows x64 build (GitHub login may be required). Extract the download and run `ABEL PDF Pro/ABEL PDF Pro.exe`. Current builds are unsigned and may trigger Windows security warnings. There is no signed public release yet.

Build locally on Windows x64 with Python 3.12.10:

```powershell
python -m pip install -r broncode/requirements.txt -r build-requirements.txt
python scripts/prepare_ocr.py
python scripts/build_windows.py
```

Tesseract OCR with Dutch and English is included in the downloadable build; users do not need a separate OCR installation. The build downloads and checks the pinned upstream installer, extracts its files without installing it, and retrieves language models from a fixed upstream commit.

## Code signing policy

See [Code signing policy](CODE_SIGNING_POLICY.md). SignPath application is being prepared; no signing service is active yet. Signing will require a reviewed build and manual approval.

## Privacy and license

See [privacy policy](PRIVACY.md), [AGPL license](LICENSE.txt), and third-party notices. Dependencies retain their own licenses. Do not upload personal documents, passwords or connection profiles to this repository.
