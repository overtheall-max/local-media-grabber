"""Build an arm64, self-contained Mac bundle from the locked local environment.

No runtime downloads. Audit every Mach-O dependency before replacing the product.
"""
from pathlib import Path
import hashlib
import importlib.metadata
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
from sign_app import require_signing_identity, sign

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / 'runtime/standalone-build/夜之主的工具箱.app'
CONTENTS = STAGE / 'Contents'
MAGICS = {b'\xcf\xfa\xed\xfe', b'\xce\xfa\xed\xfe', b'\xca\xfe\xba\xbe', b'\xbe\xba\xfe\xca'}


def run(*args):
    if args[0] == 'otool' and '(' in str(args[-1]):
        # otool-classic treats terminal parentheses as an archive member selector.
        with tempfile.TemporaryDirectory(prefix='media-macho-') as directory:
            alias = Path(directory) / 'binary'
            alias.symlink_to(Path(args[-1]).resolve())
            return subprocess.check_output([str(a) for a in (*args[:-1], alias)], text=True, stderr=subprocess.PIPE)
    return subprocess.check_output([str(a) for a in args], text=True, stderr=subprocess.PIPE)


def macho(path):
    with path.open('rb') as f:
        return f.read(4) in MAGICS


def dependencies(path):
    return list(dict.fromkeys(re.findall(r'^\s+(.+?) \(compatibility version', run('otool', '-L', path), re.M)))


def rpaths(path):
    return re.findall(r'cmd LC_RPATH\n.*?\n\s+path (.*?) \(offset', run('otool', '-l', path))


def system(path):
    return path.startswith(('/usr/lib/', '/System/Library/'))


def main():
    assert sys.version_info >= (3, 12), 'Build with project .venv/bin/python'
    pyver = f'python{sys.version_info.major}.{sys.version_info.minor}'
    require_signing_identity()
    assert run('uname', '-m').strip() == 'arm64'
    if STAGE.exists():
        shutil.rmtree(STAGE)  # Only the deterministic disposable build stage.
    bins, libs = CONTENTS / 'MacOS', CONTENTS / 'Frameworks'
    resources = CONTENTS / 'Resources'
    pyhome = resources / 'python'
    for p in (bins, libs, pyhome / 'lib', resources / 'app'):
        p.mkdir(parents=True, exist_ok=True)
    base = Path(sys.base_prefix)
    ignore = shutil.ignore_patterns('__pycache__', '*.pyc', 'site-packages', 'sitecustomize.py', 'test', 'tests',
                                   'idlelib', 'tkinter', 'turtledemo', 'ensurepip', 'config-*', '_tkinter*')
    shutil.copytree(base / 'lib' / pyver, pyhome / 'lib' / pyver, ignore=ignore)
    site = Path(sys.prefix) / 'lib' / pyver / 'site-packages'
    target_site = pyhome / 'lib' / pyver / 'site-packages'
    target_site.mkdir()
    excluded = ('pip', 'setuptools', '_distutils', 'pkg_resources', 'pytest', '_pytest', 'pygments',
                'pluggy', 'iniconfig', '__editable__', 'local_media_grabber', 'wheel')
    for p in site.iterdir():
        if p.name.lower().startswith(excluded) or p.name.endswith(('.pth', '.pyc')) or p.name == '__pycache__':
            continue
        if p.is_dir():
            shutil.copytree(p, target_site / p.name, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        else:
            shutil.copy2(p, target_site / p.name)
    shutil.copytree(ROOT / 'src/media_grabber', resources / 'app/media_grabber', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    # Canonical originals are retained in a manifest, never consulted at runtime.
    sources = {}
    for name, src in [('python3', base / 'Resources/Python.app/Contents/MacOS/Python'), ('ffmpeg', Path(shutil.which('ffmpeg'))), ('ffprobe', Path(shutil.which('ffprobe')))]:
        dest = bins / name
        shutil.copy2(src.resolve(), dest)
        sources[dest] = src.resolve()
    for dest in resources.rglob('*'):
        if dest.is_file() and macho(dest):
            if dest.is_relative_to(target_site):
                sources[dest] = (site / dest.relative_to(target_site)).resolve()
            else:
                sources[dest] = (base / 'lib' / pyver / dest.relative_to(pyhome / 'lib' / pyver)).resolve()
    resolved = {src: dst for dst, src in sources.items()}
    pending = list(sources)
    edges = {}
    while pending:
        dest = pending.pop()
        src = sources[dest]
        links = []
        install_ids = set(run('otool', '-D', src).splitlines()[1:])
        for dep in dependencies(src):
            if system(dep) or dep in install_ids:
                continue
            path = dep.replace('@loader_path', str(src.parent)).replace('@executable_path', str(base / 'bin'))
            if path.startswith('@rpath/'):
                found = []
                for rp in rpaths(src):
                    candidate = Path(rp.replace('@loader_path', str(src.parent))) / path[7:]
                    if candidate.exists():
                        found.append(candidate)
                if not found:
                    raise RuntimeError(f'Unresolved {src}: {dep}')
                path = str(found[0])
            origin = Path(path).resolve(strict=True)
            if origin == src:  # dylib install id, not a dependency
                continue
            if origin not in resolved:
                key = hashlib.sha256(str(origin).encode()).hexdigest()[:12]
                bundled = libs / (key + '-' + origin.name)
                shutil.copy2(origin, bundled)
                sources[bundled] = origin
                resolved[origin] = bundled
                pending.append(bundled)
            links.append((dep, resolved[origin]))
        edges[dest] = links
    min_os = (14, 0)
    manifest = []
    for dest, src in sources.items():
        archs = run('lipo', '-archs', dest).strip().split()
        if 'arm64' not in archs:
            raise RuntimeError(f'No arm64 slice: {src}')
        if len(archs) > 1:
            thin = dest.with_name(dest.name + '.thin')
            run('lipo', dest, '-thin', 'arm64', '-output', thin)
            thin.replace(dest)
        # Relink all external dependencies to this bundle, including Python's framework.
        args = ['install_name_tool']
        for old, target in edges[dest]:
            args += ['-change', old, '@loader_path/' + os.path.relpath(target, dest.parent)]
        for rp in rpaths(dest):
            args += ['-delete_rpath', rp]
        if dest.parent == libs or any(line.startswith(('/', '@')) for line in run('otool', '-D', dest).splitlines()[1:]):
            args += ['-id', '@loader_path/' + dest.name]
        if len(args) > 1:
            run(*args, dest)
        versions = re.findall(r'\b(?:minos|version) (\d+\.\d+(?:\.\d+)?)', run('otool', '-l', dest))
        # Only deployment load commands, not arbitrary dylib versions.
        load = run('otool', '-l', dest)
        versions = re.findall(r'cmd LC_BUILD_VERSION\n.*?\n.*?\n\s+minos ([\d.]+)', load)
        versions += re.findall(r'cmd LC_VERSION_MIN_MACOSX\n.*?\n\s+version ([\d.]+)', load)
        for v in versions:
            min_os = max(min_os, tuple(map(int, v.split('.'))))
        run('codesign', '--force', '--sign', '-', dest)
        manifest.append({'path': str(dest.relative_to(CONTENTS)), 'source': str(src),
                         'source_sha256': hashlib.sha256(src.read_bytes()).hexdigest()})
    info = {'CFBundleExecutable': 'MediaGrabber', 'CFBundleIdentifier': 'local.media.grabber',
            'CFBundleName': '夜之主的工具箱', 'CFBundleDisplayName': '夜之主的工具箱', 'CFBundleVersion': '30',
            'CFBundleShortVersionString': '0.8.4', 'CFBundlePackageType': 'APPL',
            'LSMinimumSystemVersion': '.'.join(map(str, min_os)), 'LSArchitecturePriority': ['arm64'],
            'CFBundleIconFile': 'NightLordsIcon', 'NSHighResolutionCapable': True, 'NSAppTransportSecurity': {'NSAllowsLocalNetworking': True},
            'NSPrincipalClass': 'NSApplication', 'NSMicrophoneUsageDescription': '仅在您点击开始听写后采集麦克风，在本机识别文字，不上传录音。', 'NSDocumentsFolderUsageDescription': '读取您选择的媒体或旧历史文件。',
            'NSDownloadsFolderUsageDescription': '保存您下载和转换的媒体。'}
    shutil.copy2(ROOT / 'desktop/assets/AppIcon.icns', resources / 'AppIcon.icns')
    shutil.copy2(ROOT / 'desktop/assets/NightLordsIcon.icns', resources / 'NightLordsIcon.icns')
    (CONTENTS / 'Info.plist').write_bytes(plistlib.dumps(info))
    run('swiftc', '-O', '-target', 'arm64-apple-macos' + info['LSMinimumSystemVersion'],
        '-module-cache-path', ROOT / 'runtime/swift-cache', ROOT / 'desktop/Main.swift', ROOT / 'desktop/Browser.swift', ROOT / 'desktop/AudioCapture.swift',
        '-o', bins / 'MediaGrabber', '-framework', 'Cocoa', '-framework', 'WebKit', '-framework', 'ScreenCaptureKit', '-framework', 'AVFoundation')
    # Include installed upstream license notices and local source/build provenance.
    notices = resources / 'Licenses'; notices.mkdir()
    for name, original in [('Python', base / 'LICENSE.txt')]:
        if original.exists(): shutil.copy2(original, notices / (name + '.txt'))
    for dest, original in sources.items():
        if '/Cellar/' not in str(original): continue
        parts = original.parts; ix = parts.index('Cellar'); keg = Path(*parts[:ix + 3])
        out = notices / parts[ix + 1]
        if out.exists(): continue
        out.mkdir()
        for f in keg.rglob('*'):
            if f.is_file() and (f.name.upper().startswith(('COPYING', 'LICENSE', 'AUTHORS', 'NOTICE')) or f.name == 'INSTALL_RECEIPT.json'):
                rel = f.relative_to(keg); (out / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, out / rel)
    (resources / 'build-manifest.json').write_text(json.dumps({'architecture': 'arm64',
        'minimum_macos': info['LSMinimumSystemVersion'], 'python': sys.version,
        'dependencies': sorted((d.metadata['Name'], d.version) for d in importlib.metadata.distributions(path=[str(target_site)])),
        'binaries': manifest}, ensure_ascii=False, indent=2))
    (notices / 'README.txt').write_text('Bundled Python and Python distributions retain their license metadata. FFmpeg/Homebrew notices and build receipts are included. This is a local development build signed with the existing certificate-pinned identity; no Developer ID notarization. Source references: https://www.python.org/ https://ffmpeg.org/ https://github.com/Homebrew/homebrew-core .\n')
    shutil.copy2(ROOT / 'desktop/MediaObserver.js', resources / 'MediaObserver.js')
    browser_cache = ROOT / 'runtime/browsers'
    if not list(browser_cache.glob('chromium-*')):
        raise RuntimeError('Install locked Playwright Chromium into runtime/browsers before building')
    shutil.copytree(browser_cache, resources / 'browsers', symlinks=True,
                    ignore=shutil.ignore_patterns('.links', 'chromium_headless_shell-*'))
    browser_manifest=[]
    for p in (resources / 'browsers').rglob('*'):
        if p.is_file() and not p.is_symlink():
            browser_manifest.append({'path':str(p.relative_to(resources)), 'upstream_sha256_before_signing':hashlib.sha256(p.read_bytes()).hexdigest()})
    (resources/'browser-manifest.json').write_text(json.dumps(browser_manifest,indent=2))
    audit(STAGE)
    run('codesign', '--force', '--deep', '--sign', '-', STAGE)
    sign(STAGE)
    run('codesign', '--verify', '--deep', '--strict', STAGE)
    product = ROOT / '夜之主的工具箱.app'
    previous = STAGE.parent / 'replacing.app'
    if previous.exists():
        raise RuntimeError('存在未完成替换的 App，请先检查 runtime/standalone-build/replacing.app')
    if product.exists():
        product.rename(previous)
    try:
        STAGE.rename(product)
    except Exception:
        if previous.exists(): previous.rename(product)
        raise
    if previous.exists(): shutil.rmtree(previous)
    print(json.dumps({'app': str(product), 'minimum_macos': info['LSMinimumSystemVersion'], 'binaries': len(sources)}, ensure_ascii=False))


def audit(app):
    for p in app.rglob('*'):
        if p.is_symlink() and not p.resolve().is_relative_to(app.resolve()):
            raise RuntimeError(f'External symlink: {p}')
        if p.is_file() and macho(p):
            for dep in dependencies(p):
                if system(dep): continue
                if p.is_relative_to(app / 'Contents/Resources/browsers'):
                    ids=set(run('otool','-D',p).splitlines()[1:])
                    if dep in ids: continue
                    executable_dir=next((parent/'Contents/MacOS' for parent in p.parents if parent.suffix=='.app'),None)
                    raw=dep.replace('@loader_path',str(p.parent)).replace('@executable_path',str(executable_dir))
                    if raw.startswith('@rpath/'):
                        candidates=[Path(rp.replace('@loader_path',str(p.parent)).replace('@executable_path',str(executable_dir)))/raw[7:] for rp in rpaths(p)]
                    else: candidates=[Path(raw),Path(dep.replace('@loader_path',str(p.parent)).replace('@executable_path',str(p.parent)))]
                    if not any(c.exists() and c.resolve().is_relative_to(app.resolve()) for c in candidates):
                        raise RuntimeError(f'External browser dependency: {p}: {dep}')
                    continue
                if not dep.startswith('@loader_path/'):

                    raise RuntimeError(f'External dylib: {p}: {dep}')
                target = (p.parent / dep.removeprefix('@loader_path/')).resolve()
                if not target.is_relative_to(app.resolve()) or not target.exists():
                    raise RuntimeError(f'Broken dylib: {p}: {dep}')
    print('BUNDLE_DEPENDENCY_AUDIT=PASS')


if __name__ == '__main__':
    main()
