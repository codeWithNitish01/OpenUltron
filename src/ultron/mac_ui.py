"""Small AppKit helpers shared by the orb, the pill and Pilot's cursor on a Mac."""

from __future__ import annotations

import ctypes
import logging
import threading
from typing import Any

import objc
from AppKit import (
    NSBackingStoreBuffered,
    NSBitmapImageRep,
    NSColor,
    NSDeviceRGBColorSpace,
    NSImage,
    NSImageScaleAxesIndependently,
    NSImageView,
    NSPanel,
    NSScreen,
    NSWindowStyleMaskBorderless,
    NSWindowStyleMaskNonactivatingPanel,
)
from PyObjCTools import AppHelper

log = logging.getLogger("ultron.desktop")

# On every Space and over full-screen apps, and not in the window switcher.
_EVERYWHERE = (1 << 0) | (1 << 4) | (1 << 6) | (1 << 8)
FLOATING = 25  # above normal windows and the menu bar
TOPMOST = 1000  # above everything, for Pilot's cursor


def on_main(fn: Any, *args: Any) -> None:
    """Run *fn* on the main thread: AppKit crashes when touched from another one."""
    if threading.current_thread() is threading.main_thread():
        fn(*args)
    else:
        AppHelper.callAfter(_guarded, fn, *args)


def _guarded(fn: Any, *args: Any) -> None:
    """An error must not travel into AppKit: that ends the whole app."""
    try:
        fn(*args)
    except Exception:
        log.exception("macOS window update failed")


def every(seconds: float, fn: Any) -> Any:
    """Call *fn* on the main thread every *seconds*, also while a menu is open."""
    from Foundation import NSRunLoop, NSRunLoopCommonModes, NSTimer

    timer = NSTimer.timerWithTimeInterval_repeats_block_(
        seconds, True, lambda _timer: _guarded(fn)
    )
    NSRunLoop.mainRunLoop().addTimer_forMode_(timer, NSRunLoopCommonModes)
    return timer


def nsimage(img: Any, scale: float) -> NSImage:
    """A PIL picture as an NSImage; *scale* is its pixels per point."""
    img = img.convert("RGBA").convert("RGBa")  # AppKit wants premultiplied alpha
    width, height = img.size
    make = NSBitmapImageRep.alloc()
    rep = make.initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(  # noqa: E501
        None, width, height, 8, 4, True, False, NSDeviceRGBColorSpace, width * 4, 32
    )
    data = img.tobytes()
    target = (ctypes.c_char * len(data)).from_buffer(rep.bitmapData())
    target[:] = data
    out = NSImage.alloc().initWithSize_((width / scale, height / scale))
    out.addRepresentation_(rep)
    return out


def screen_scale() -> float:
    screen = NSScreen.mainScreen()
    return float(screen.backingScaleFactor()) if screen else 2.0


def main_height() -> float:
    """Height of the first screen: AppKit counts up from its bottom edge, everything
    else here counts down from its top."""
    return float(NSScreen.screens()[0].frame().size.height)


class _Panel(NSPanel):
    def canBecomeKeyWindow(self) -> bool:  # noqa: N802 - never takes the keyboard
        return False

    def constrainFrameRect_toScreen_(self, rect: Any, _screen: Any) -> Any:  # noqa: N802
        return rect  # may sit over the menu bar


def panel(width: float, height: float, *, level: int, clicks: bool, view: Any = None):  # noqa: ANN201
    """A see-through, always-on-top window without a frame. Returns (panel, view);
    *clicks* False lets the mouse go straight through."""
    style = NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
    win = _Panel.alloc().initWithContentRect_styleMask_backing_defer_(
        ((0, 0), (width, height)), style, NSBackingStoreBuffered, False
    )
    win.setOpaque_(False)
    win.setBackgroundColor_(NSColor.clearColor())
    win.setHasShadow_(False)
    win.setLevel_(level)
    win.setCollectionBehavior_(_EVERYWHERE)
    win.setHidesOnDeactivate_(False)
    win.setIgnoresMouseEvents_(not clicks)
    win.setReleasedWhenClosed_(False)
    if view is None:
        view = NSImageView.alloc().initWithFrame_(((0, 0), (width, height)))
        view.setImageScaling_(NSImageScaleAxesIndependently)
    win.setContentView_(view)
    return win, view


def pool() -> Any:
    return objc.autorelease_pool()
