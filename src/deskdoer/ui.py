"""The panel's look: colours, buttons, switches, cards. Teal for what is on or can be clicked, amber only for "needs you"."""

from __future__ import annotations

from typing import Callable

from AppKit import (
    NSAppearanceNameAqua,
    NSAppearanceNameDarkAqua,
    NSAttributedString,
    NSBezierPath,
    NSBox,
    NSButton,
    NSColor,
    NSFont,
    NSGradient,
    NSImage,
    NSImageSymbolConfiguration,
    NSImageView,
    NSStackView,
    NSTextField,
    NSView,
)
from Foundation import NSMakeRect, NSMakeSize

WIDTH, PAD = 372, 14
CARD_W = WIDTH - 2 * PAD
ROW_PAD = 12
H, V = 0, 1
LEADING, CENTER_X, CENTER_Y = 5, 9, 10
STATUS_SYMBOL = "point.3.connected.trianglepath.dotted"


def _shades(light: tuple, dark: tuple):
    def pick(ap):
        c = dark if ap.bestMatchFromAppearancesWithNames_([NSAppearanceNameAqua, NSAppearanceNameDarkAqua]) == NSAppearanceNameDarkAqua else light
        return NSColor.colorWithSRGBRed_green_blue_alpha_(*c, 1)

    return NSColor.colorWithName_dynamicProvider_(None, pick)


ACCENT = _shades((0.10, 0.48, 0.46), (0.35, 0.78, 0.74))  # icons and links
FILL = _shades((0.12, 0.49, 0.47), (0.13, 0.50, 0.48))  # behind white text
WARN = _shades((0.70, 0.31, 0.00), (1.00, 0.66, 0.26))  # needs you
TEXT, GREY = NSColor.labelColor(), NSColor.secondaryLabelColor()


def symbol(name: str, size: float, weight: float = 0.0, color=None):
    img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None) \
        or NSImage.imageWithSystemSymbolName_accessibilityDescription_("circle", None)
    cfg = NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, weight)
    if color is not None:
        cfg = cfg.configurationByApplyingConfiguration_(NSImageSymbolConfiguration.configurationWithPaletteColors_([color]))
    return img.imageWithSymbolConfiguration_(cfg)


def logo(size: float):
    """The app's mark: the menu bar symbol in white on a teal rounded square."""
    def draw(rect):
        path = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(rect, size * 0.24, size * 0.24)
        top = NSColor.colorWithSRGBRed_green_blue_alpha_(0.24, 0.70, 0.66, 1)
        bottom = NSColor.colorWithSRGBRed_green_blue_alpha_(0.08, 0.38, 0.40, 1)
        NSGradient.alloc().initWithStartingColor_endingColor_(bottom, top).drawInBezierPath_angle_(path, 90)
        s = symbol(STATUS_SYMBOL, size * 0.5, 0.3, NSColor.whiteColor())
        w, h = s.size().width, s.size().height
        s.drawInRect_(NSMakeRect((size - w) / 2, (size - h) / 2, w, h))
        return True

    return NSImage.imageWithSize_flipped_drawingHandler_(NSMakeSize(size, size), False, draw)


def _switch(on: bool):
    w, h = 30.0, 18.0

    def draw(_rect):
        (FILL if on else NSColor.tertiaryLabelColor()).set()
        NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(0, 0, w, h), h / 2, h / 2).fill()
        NSColor.whiteColor().set()
        NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(w - h + 2 if on else 2, 2, h - 4, h - 4)).fill()
        return True

    return NSImage.imageWithSize_flipped_drawingHandler_(NSMakeSize(w, h), False, draw)


class Pill(NSButton):
    """A small filled button."""

    def drawRect_(self, _rect):
        FILL.set()
        b = self.bounds()
        NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(b, 6, 6).fill()
        if self.isHighlighted():
            NSColor.colorWithWhite_alpha_(0, 0.18).set()
            NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(b, 6, 6).fill()
        t = self.attributedTitle()
        s = t.size()
        t.drawInRect_(NSMakeRect((b.size.width - s.width) / 2, (b.size.height - s.height) / 2, s.width, s.height))

    def drawFocusRingMask(self):
        NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(self.bounds(), 6, 6).fill()

    def focusRingMaskBounds(self):
        return self.bounds()


class Flipped(NSView):
    def isFlipped(self):
        return True


def label(text: str, size: float = 13, weight: float = 0.0, color=None, wrap: float | None = None):
    f = NSTextField.labelWithString_(text)
    f.setFont_(NSFont.systemFontOfSize_weight_(size, weight))
    f.setTextColor_(color if color is not None else TEXT)
    if wrap:
        f.setLineBreakMode_(0)
        f.setMaximumNumberOfLines_(0)
        f.setPreferredMaxLayoutWidth_(wrap)
    else:
        f.setLineBreakMode_(4)
        f.setContentCompressionResistancePriority_forOrientation_(250, H)
    return f


def stack(orientation: int, spacing: float, views=(), align: int | None = None, insets: tuple | None = None):
    s = NSStackView.stackViewWithViews_(list(views))
    s.setOrientation_(orientation)
    s.setSpacing_(spacing)
    if align is not None:
        s.setAlignment_(align)
    if insets:
        s.setEdgeInsets_(insets)
    s.setTranslatesAutoresizingMaskIntoConstraints_(False)
    return s


def fixed(view, w: float | None = None, h: float | None = None):
    view.setTranslatesAutoresizingMaskIntoConstraints_(False)
    if w is not None:
        view.widthAnchor().constraintEqualToConstant_(w).setActive_(True)
    if h is not None:
        view.heightAnchor().constraintEqualToConstant_(h).setActive_(True)
    return view


def roomy(row, inner, pad: float):
    """Stack views squeeze their insets when it suits them; this keeps the space above and below."""
    row.heightAnchor().constraintGreaterThanOrEqualToAnchor_constant_(inner.heightAnchor(), 2 * pad).setActive_(True)
    return row


def spacer():
    v = NSView.alloc().init()
    v.setTranslatesAutoresizingMaskIntoConstraints_(False)
    v.setContentHuggingPriority_forOrientation_(1, H)
    return v


def picture(image, box: float, tint=None):
    """An image that only decorates the words next to it, so VoiceOver skips it."""
    iv = fixed(NSImageView.imageViewWithImage_(image), box, box)
    if tint is not None:
        iv.setContentTintColor_(tint)
    iv.setAccessibilityElement_(False)
    iv.cell().setAccessibilityElement_(False)
    return iv


def line(width: float):
    b = NSBox.alloc().initWithFrame_(NSMakeRect(0, 0, width, 1))
    b.setBoxType_(2)
    b.setAccessibilityElement_(False)
    return fixed(b, width)


def pin(inner, outer):
    for a in ("leadingAnchor", "trailingAnchor", "topAnchor", "bottomAnchor"):
        getattr(inner, a)().constraintEqualToAnchor_(getattr(outer, a)()).setActive_(True)


def card(rows: list, divider_inset: float = ROW_PAD) -> NSBox:
    box = NSBox.alloc().initWithFrame_(NSMakeRect(0, 0, CARD_W, 40))
    box.setBoxType_(4)
    box.setTitlePosition_(0)
    box.setCornerRadius_(12)
    box.setBorderWidth_(1)
    box.setBorderColor_(NSColor.labelColor().colorWithAlphaComponent_(0.08))
    box.setFillColor_(NSColor.controlBackgroundColor())
    box.setContentViewMargins_(NSMakeSize(0, 0))
    views = []
    for i, r in enumerate(rows):
        if i:
            views.append(stack(H, 0, [line(CARD_W - divider_inset - ROW_PAD)], insets=(0, divider_inset, 0, 0)))
        views.append(r)
    inner = stack(V, 0, views, LEADING)
    box.contentView().addSubview_(inner)
    pin(inner, box.contentView())
    return fixed(box, CARD_W)


class Controls:
    """Makes controls that call Python functions through one target and their tag."""

    def __init__(self, target):
        self.target = target  # NSObject with invoke:, or None when only drawing
        self.callbacks: list[Callable] = []

    def register(self, cb: Callable) -> int:
        self.callbacks.append(cb)
        return len(self.callbacks) - 1

    def _wire(self, b, cb: Callable, says: str | None):
        b.setTarget_(self.target)
        b.setAction_("invoke:")
        b.setTag_(self.register(cb))
        if says:
            b.setAccessibilityLabel_(says)
            b.setToolTip_(says)
        return b

    def _title(self, b, title: str, size: float, color):
        b.setAttributedTitle_(NSAttributedString.alloc().initWithString_attributes_(
            title, {"NSFont": NSFont.systemFontOfSize_weight_(size, 0.3), "NSColor": color}))

    def pill(self, title: str, cb: Callable, says: str | None = None):
        b = Pill.alloc().init()
        b.setBordered_(False)
        self._title(b, title, 12, NSColor.whiteColor())
        self._wire(b, cb, says)
        return fixed(b, round(b.attributedTitle().size().width) + 20, 23)

    def link(self, title: str, cb: Callable, says: str | None = None, color=None):
        b = NSButton.buttonWithTitle_target_action_(title, None, None)
        b.setBordered_(False)
        self._title(b, title, 12, color if color is not None else ACCENT)
        return self._wire(b, cb, says)

    def icon(self, name: str, cb: Callable, says: str, size: float = 13):
        b = NSButton.buttonWithImage_target_action_(symbol(name, size, 0.3), None, None)
        b.setBordered_(False)
        b.setContentTintColor_(GREY)
        return fixed(self._wire(b, cb, says), 24, 24)

    def switch(self, on: bool, cb: Callable, says: str):
        b = NSButton.alloc().init()
        b.setButtonType_(3)  # switch, so VoiceOver reads its state
        b.setTitle_("")
        b.setImage_(_switch(False))
        b.setAlternateImage_(_switch(True))
        b.setImagePosition_(1)
        b.setState_(1 if on else 0)
        return fixed(self._wire(b, cb, says), 30, 18)

