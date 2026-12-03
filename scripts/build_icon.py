"""Package the approved icon artwork into macOS sizes; no artwork generation."""
from pathlib import Path
import subprocess
import tempfile
import argparse
ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser();parser.add_argument('--source',type=Path,default=ROOT/'desktop/assets/AppIcon.png');parser.add_argument('--name',default='AppIcon');parser.add_argument('--web-name',default='iron-warriors.png');args=parser.parse_args()
source=args.source
with tempfile.TemporaryDirectory(prefix='media-icon-') as tmp:
    # Preserve the original artwork; add transparent padding for macOS sizes.
    square=Path(tmp)/'square.png'
    packer=Path(tmp)/'pack.swift'
    packer.write_text('''import AppKit
let source = NSImage(contentsOfFile: CommandLine.arguments[1])!
let edge: CGFloat = 1024
let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 1024, pixelsHigh: 1024, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
NSGraphicsContext.current!.imageInterpolation = .high
let scale = min(edge*0.92/source.size.width, edge*0.92/source.size.height)
let size = NSSize(width: source.size.width*scale, height: source.size.height*scale)
source.draw(in: NSRect(x: (edge-size.width)/2, y: (edge-size.height)/2, width: size.width, height: size.height), from: .zero, operation: .copy, fraction: 1)
NSGraphicsContext.restoreGraphicsState()
try bitmap.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[2]))
''')
    subprocess.run(['swift','-module-cache-path',str(ROOT/'runtime/swift-cache'),str(packer),str(source),str(square)],check=True)
    subprocess.run(['sips','-z','256','256',str(square),'--out',str(ROOT/'desktop/assets'/f'{args.name}-preview.png')],check=True,stdout=subprocess.DEVNULL)
    icons=Path(tmp)/'AppIcon.iconset';icons.mkdir()
    for size in (16,32,128,256,512):
        for scale in (1,2):
            target=icons/f'icon_{size}x{size}{"@2x" if scale==2 else ""}.png'
            subprocess.run(['sips','-z',str(size*scale),str(size*scale),str(square),'--out',str(target)],check=True,stdout=subprocess.DEVNULL)
    subprocess.run(['iconutil','-c','icns',str(icons),'-o',str(ROOT/'desktop/assets'/f'{args.name}.icns')],check=True)
    subprocess.run(['sips','-z','96','96',str(square),'--out',str(ROOT/'src/media_grabber/static'/args.web_name)],check=True,stdout=subprocess.DEVNULL)
