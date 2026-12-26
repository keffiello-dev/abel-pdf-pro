"""Build from checked-out source and check the resulting executable offline."""
from pathlib import Path
import hashlib, json, os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
cfg = json.loads((ROOT / 'build-config.json').read_text())
assert sys.platform == 'win32' and sys.version_info[:2] == (3, 12)
pdf = cfg['project'] == 'abel-pdf-pro'
title = cfg['title']
version = tuple(map(int, cfg['version'].split('.')))
build = ROOT / 'build'
build.mkdir(exist_ok=True)
resource = build / 'version.txt'
resource.write_text("VSVersionInfo(ffi=FixedFileInfo(filevers=" + repr(version) + ",prodvers=" + repr(version) + ",mask=0x3f,flags=0,OS=0x40004,fileType=1,subtype=0,date=(0,0)),kids=[StringFileInfo([StringTable('040904b0',[StringStruct('CompanyName','Abel Tjoelker'),StringStruct('ProductName'," + repr(title) + "),StringStruct('FileDescription'," + repr(title) + "),StringStruct('FileVersion'," + repr(cfg['version']) + "),StringStruct('ProductVersion'," + repr(cfg['version']) + ")])]),VarFileInfo([VarStruct('Translation',[1033,1200])])])", encoding='utf-8')
args = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--windowed', '--onedir', '--name', title, '--version-file', str(resource), '--specpath', str(build), '--workpath', str(build / 'pyinstaller'), '--distpath', str(ROOT / 'dist')]
if pdf:
    source = ROOT / 'broncode'
    assert (source / 'ocr/tesseract.exe').exists(), 'Run scripts/prepare_ocr.py first'
    args += ['--paths', str(source), '--icon', str(source / 'abel_pdf_pro.ico')]
    for name in ['abel_pdf_pro.ico', 'abel_pdf_pro.png', 'LICENSE.txt', 'THIRD-PARTY-NOTICES.txt', 'ocr']:
        args += ['--add-data', str(source / name) + ';' + ('.' if name != 'ocr' else 'ocr')]
    args += [str(source / 'app.py')]
else:
    args += ['--icon', str(ROOT / 'abel_ftp/assets/abel-ftp.ico'), '--add-data', str(ROOT / 'abel_ftp/assets') + ';abel_ftp/assets', '--add-data', str(ROOT / 'abel_ftp/sectigo-intermediate.pem') + ';abel_ftp', '--collect-submodules', 'paramiko', str(ROOT / 'launcher.py')]
subprocess.run(args, check=True)
app = ROOT / 'dist' / title
for name in ['LICENSE.txt', 'PRIVACY.md', 'CODE_SIGNING_POLICY.md', 'THIRD-PARTY-NOTICES.txt', 'THIRD-PARTY-NOTICES.md']:
    if (ROOT / name).exists(): shutil.copyfile(ROOT / name, app / name)
licenses = app / 'dependency-licenses'
licenses.mkdir(exist_ok=True)
import importlib.metadata
for dist in importlib.metadata.distributions():
    for f in dist.files or []:
        if any(s in str(f).lower() for s in ['license', 'copying', 'notice']) and f.name.lower().endswith(('.txt', '.md', 'license', 'copying', 'notice')):
            src = Path(dist.locate_file(f))
            if src.is_file():
                dest = licenses / dist.metadata['Name'] / f.name
                dest.parent.mkdir(exist_ok=True)
                shutil.copyfile(src, dest)
exe = app / (title + '.exe')
with tempfile.TemporaryDirectory(prefix='abel-build-smoke-') as profile:
    env = dict(os.environ, APPDATA=profile, LOCALAPPDATA=profile)
    subprocess.run([str(exe), '--self-test' if pdf else '--ci-smoke-test'], check=True, env=env, timeout=90)
    if pdf:
        report = Path(profile) / 'ocr-self-test.txt'
        subprocess.run([str(exe), '--v5-test', str(report)], check=True, env=env, timeout=240)
        assert report.exists(), 'Compiled app did not create an OCR smoke report'
        shutil.copyfile(report, app / 'OCR-SELF-TEST.txt')
provenance = {'project': cfg['project'], 'version': cfg['version'], 'source_commit': os.environ.get('SOURCE_COMMIT', 'local-uncommitted'), 'unsigned': True, 'python': sys.version, 'files': {}}
for f in sorted(app.rglob('*')):
    if f.is_file(): provenance['files'][f.relative_to(app).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
release = ROOT / 'release'
release.mkdir(exist_ok=True)
manifest = release / 'build-provenance.json'
manifest.write_text(json.dumps(provenance, indent=2), encoding='utf-8')
zip_path = Path(shutil.make_archive(str(release / (cfg['project'] + '-' + cfg['version'] + '-windows-x64-unsigned')), 'zip', app.parent, title))
(release / 'SHA256SUMS.txt').write_text(hashlib.sha256(zip_path.read_bytes()).hexdigest() + '  ' + zip_path.name + '\n', encoding='utf-8')
print('Built and smoke-tested:', zip_path)
