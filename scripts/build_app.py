"""Build the relocatable local launcher; no network or agent needed at runtime."""
from pathlib import Path
import plistlib
import subprocess

root = Path(__file__).resolve().parents[1]
app = root / '视频下载.app' / 'Contents'
(app / 'MacOS').mkdir(parents=True, exist_ok=True)
info = {'CFBundleExecutable': 'MediaGrabber', 'CFBundleIdentifier': 'local.media.grabber',
        'CFBundleName': '视频下载', 'CFBundleDisplayName': '视频下载', 'CFBundleVersion': '2',
        'CFBundleShortVersionString': '0.2.0', 'CFBundlePackageType': 'APPL',
        'LSMinimumSystemVersion': '14.0', 'NSHighResolutionCapable': True,
        'NSAppTransportSecurity': {'NSAllowsLocalNetworking': True},
        'NSPrincipalClass': 'NSApplication', 'NSDocumentsFolderUsageDescription': '读取项目运行环境及您选择的媒体文件，并保存处理结果。'}
(app / 'Info.plist').write_bytes(plistlib.dumps(info))
subprocess.run(['swiftc', '-O', '-module-cache-path', str(root / 'runtime/swift-cache'),
                str(root / 'desktop/Main.swift'), '-o', str(app / 'MacOS/MediaGrabber'),
                '-framework', 'Cocoa', '-framework', 'WebKit'], check=True)
subprocess.run(['codesign', '--force', '--sign', '-', str(app.parent)], check=True)
print(app.parent)
