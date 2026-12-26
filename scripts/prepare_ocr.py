"""Download pinned upstream OCR files; extract without installing software."""
from pathlib import Path
import hashlib, json, shutil, subprocess, urllib.request

ROOT = Path(__file__).resolve().parents[1]
URL = 'https://github.com/tesseract-ocr/tesseract/releases/download/5.5.3/tesseract-ocr-w64-setup-5.5.3.20260724.exe'
DIGEST = 'bee9e3434bd94fd65387d9be28cd467a41f61b1275383b55b0f59a1331270ae4'
COMMIT = '87416418657359cb625c412a48b6e1d6d41c29bd'

def main():
    cache = ROOT / 'build' / 'upstream-ocr'
    cache.mkdir(parents=True, exist_ok=True)
    installer = cache / 'tesseract.exe'
    if not installer.exists():
        urllib.request.urlretrieve(URL, installer)
    assert hashlib.sha256(installer.read_bytes()).hexdigest() == DIGEST, 'OCR installer checksum mismatch'
    seven = shutil.which('7z') or str(Path('C:/Program Files/7-Zip/7z.exe'))
    extracted = cache / 'extracted'
    subprocess.run([seven, 'x', str(installer), '-o' + str(extracted), '-y'], check=True, stdout=subprocess.DEVNULL)
    target = ROOT / 'broncode' / 'ocr'
    target.mkdir(exist_ok=True)
    for f in extracted.iterdir():
        if f.is_file() and (f.suffix.lower() in {'.dll', '.txt'} or f.name == 'tesseract.exe'):
            shutil.copyfile(f, target / f.name)
        if f.is_dir() and f.name.lower() in {'doc', 'licenses'}:
            shutil.copytree(f, target / f.name, dirs_exist_ok=True)
    assert (target / 'tesseract.exe').exists(), 'Unexpected upstream archive layout'
    data = target / 'tessdata'
    data.mkdir(exist_ok=True)
    # Tesseract needs its config files (including 'tsv'), not just language models.
    upstream_data = extracted / 'tessdata'
    for folder in ['configs', 'tessconfigs']:
        if (upstream_data / folder).exists():
            shutil.copytree(upstream_data / folder, data / folder, dirs_exist_ok=True)
    records = {'installer': {'url': URL, 'sha256': DIGEST}, 'language_commit': COMMIT, 'languages': {}}
    for lang in ['eng', 'nld', 'osd']:
        url = f'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/{COMMIT}/{lang}.traineddata'
        dest = data / (lang + '.traineddata')
        urllib.request.urlretrieve(url, dest)
        records['languages'][lang] = {'url': url, 'sha256': hashlib.sha256(dest.read_bytes()).hexdigest()}
    urllib.request.urlretrieve(f'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/{COMMIT}/LICENSE', data / 'LICENSE.txt')
    (target / 'UPSTREAM.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
    result = subprocess.run([str(target / 'tesseract.exe'), '--list-langs', '--tessdata-dir', str(data)], check=True, capture_output=True, text=True)
    assert all(lang in result.stdout.split() for lang in ['eng', 'nld', 'osd'])
    print(result.stdout)

if __name__ == '__main__':
    main()
