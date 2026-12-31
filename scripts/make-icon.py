#!/usr/bin/env python3
"""Draw Deskdoer's app icon (the menu bar symbol, white on a teal macOS-style squircle) as an .icns.

Usage: make-icon.py OUT.icns [--png preview.png]
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from AppKit import (NSBezierPath, NSBitmapImageRep, NSColor, NSGradient, NSGraphicsContext, NSImage,
                    NSImageSymbolConfiguration, NSMakeRect, NSShadow, NSMakeSize)

SYMBOL = "point.3.connected.trianglepath.dotted"


def render(px: int) -> NSBitmapImageRep:
    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, px, px, 8, 4, True, False, "NSCalibratedRGBColorSpace", 0, 0)
    rep.setSize_(NSMakeSize(px, px))
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
    s = px / 1024.0
    # Big Sur grid: 824x824 body centred, ~185 corner radius, soft drop shadow
    body = NSMakeRect(100 * s, 100 * s, 824 * s, 824 * s)
    path = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(body, 185 * s, 185 * s)
    shadow = NSShadow.alloc().init()
    shadow.setShadowOffset_(NSMakeSize(0, -10 * s))
    shadow.setShadowBlurRadius_(24 * s)
    shadow.setShadowColor_(NSColor.colorWithCalibratedWhite_alpha_(0, 0.28))
    NSGraphicsContext.saveGraphicsState()
    shadow.set()
    NSColor.whiteColor().set()
    path.fill()
    NSGraphicsContext.restoreGraphicsState()
    top = NSColor.colorWithCalibratedRed_green_blue_alpha_(0.24, 0.66, 0.62, 1)
    bottom = NSColor.colorWithCalibratedRed_green_blue_alpha_(0.06, 0.38, 0.38, 1)
    NSGradient.alloc().initWithStartingColor_endingColor_(bottom, top).drawInBezierPath_angle_(path, 90)
    # symbol
    cfg = NSImageSymbolConfiguration.configurationWithPointSize_weight_(430 * s, 0.25)
    cfg = cfg.configurationByApplyingConfiguration_(
        NSImageSymbolConfiguration.configurationWithPaletteColors_([NSColor.whiteColor()]))
    sym = NSImage.imageWithSystemSymbolName_accessibilityDescription_(SYMBOL, None).imageWithSymbolConfiguration_(cfg)
    w, h = sym.size().width, sym.size().height
    sym.drawInRect_(NSMakeRect((px - w) / 2, (px - h) / 2, w, h))
    NSGraphicsContext.restoreGraphicsState()
    return rep


def main() -> None:
    out = Path(sys.argv[1])
    tmp = Path(tempfile.mkdtemp())
    iconset = tmp / "AppIcon.iconset"
    iconset.mkdir()
    for base in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            px = base * scale
            name = f"icon_{base}x{base}{'@2x' if scale == 2 else ''}.png"
            render(px).representationUsingType_properties_(4, None).writeToFile_atomically_(str(iconset / name), True)
    if "--png" in sys.argv:
        shutil.copy(iconset / "icon_512x512@2x.png", sys.argv[sys.argv.index("--png") + 1])
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(out)], check=True)
    shutil.rmtree(tmp)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
