"""Run functional source tests without the obsolete installer fixture suite."""
from pathlib import Path
import os, subprocess, sys, tempfile
root = Path(__file__).resolve().parents[1]
source = root / 'broncode'
with tempfile.TemporaryDirectory(prefix='abel-pdf-tests-') as profile:
    env = dict(os.environ, APPDATA=profile, LOCALAPPDATA=profile)
    env['PATH'] = str(source / 'ocr') + os.pathsep + env.get('PATH', '')
    env['TESSERACT_CMD'] = str(source / 'ocr/tesseract.exe')
    modules = ['test_forms56', 'test_page_text56', 'test_private_copy', 'test_selected_edit', 'test_heading_links56', 'test_store56', 'test_v5']
    subprocess.run([sys.executable, '-m', 'unittest', '-v', *modules], cwd=source / 'tests', env=dict(env, PYTHONPATH=str(source)), check=True, timeout=300)
