"""Read-only UIKit window/view snapshot for the iOS development log."""

import ctypes

_objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
_objc.objc_getClass.restype = ctypes.c_void_p
_objc.objc_getClass.argtypes = [ctypes.c_char_p]
_objc.sel_registerName.restype = ctypes.c_void_p
_objc.sel_registerName.argtypes = [ctypes.c_char_p]
_objc.object_getClassName.restype = ctypes.c_char_p
_objc.object_getClassName.argtypes = [ctypes.c_void_p]
_send = ctypes.cast(_objc.objc_msgSend, ctypes.c_void_p).value


class CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class CGRect(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double),
                ("w", ctypes.c_double), ("h", ctypes.c_double)]

    def __str__(self):
        return "(%g,%g %gx%g)" % (self.x, self.y, self.w, self.h)


class UIEdgeInsets(ctypes.Structure):
    _fields_ = [("top", ctypes.c_double), ("left", ctypes.c_double),
                ("bottom", ctypes.c_double), ("right", ctypes.c_double)]


def _msg(restype, *argtypes):
    return ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes)(_send)


_obj = _msg(ctypes.c_void_p)
_obj_index = _msg(ctypes.c_void_p, ctypes.c_ulong)
_obj_hit = _msg(ctypes.c_void_p, CGPoint, ctypes.c_void_p)
_count = _msg(ctypes.c_ulong)
_bool = _msg(ctypes.c_bool)
_long = _msg(ctypes.c_long)
_rect = _msg(CGRect)
_double = _msg(ctypes.c_double)
_insets = _msg(UIEdgeInsets)


def _sel(name):
    return _objc.sel_registerName(name.encode())


_responds = _msg(ctypes.c_bool, ctypes.c_void_p)


def _call(function, target, name, *args):
    # An unknown selector raises an Objective-C exception and aborts the game.
    if not target or not _responds(target, _sel("respondsToSelector:"), _sel(name)):
        return None
    return function(target, _sel(name), *args)


def _name(target):
    return _objc.object_getClassName(target).decode() if target else "nil"


def _view(view):
    return "%s frame=%s bounds=%s interaction=%s hidden=%s" % (
        _name(view), _call(_rect, view, "frame"), _call(_rect, view, "bounds"),
        _call(_bool, view, "isUserInteractionEnabled"), _call(_bool, view, "isHidden"))


def describe():
    application = _call(_obj, _objc.objc_getClass(b"UIApplication"), "sharedApplication")
    lines = ["uikit state=%s" % _call(_long, application, "applicationState")]
    windows = _call(_obj, application, "windows")
    for index in range(_call(_count, windows, "count") or 0):
        window = _call(_obj_index, windows, "objectAtIndex:", index)
        controller = _call(_obj, window, "rootViewController")
        root = _call(_obj, controller, "view") if controller else None
        lines.append("window[%d] %s key=%s level=%s" % (
            index, _view(window), _call(_bool, window, "isKeyWindow"),
            _call(_double, window, "windowLevel")))
        if root:
            lines.append("  root %s superview=%s" % (_view(root), _name(_call(_obj, root, "superview"))))
        subviews = _call(_obj, window, "subviews")
        for sub in range(_call(_count, subviews, "count") or 0):
            lines.append("  subview[%d] %s" % (sub, _view(_call(_obj_index, subviews, "objectAtIndex:", sub))))
        bounds = _call(_rect, window, "bounds") or CGRect()
        hits = []
        for fx, fy in ((0.1, 0.9), (0.5, 0.5), (0.9, 0.9), (0.9, 0.1)):
            point = CGPoint(bounds.x + bounds.w * fx, bounds.y + bounds.h * fy)
            hits.append("(%g,%g)->%s" % (point.x, point.y, _name(_call(_obj_hit, window, "hitTest:withEvent:", point, None))))
        lines.append("  hits " + " ".join(hits))
    return "\n".join(lines)


def edge_fractions(insets, bounds):
    """Insets as (top, left, bottom, right) fractions of the window bounds."""
    if insets is None or bounds is None or bounds.w <= 0 or bounds.h <= 0:
        return None
    return (insets.top / bounds.h, insets.left / bounds.w,
            insets.bottom / bounds.h, insets.right / bounds.w)


def safe_area_fractions():
    """Key window safe-area insets as edge fractions, or None if unavailable."""
    application = _call(_obj, _objc.objc_getClass(b"UIApplication"), "sharedApplication")
    windows = _call(_obj, application, "windows")
    chosen = None
    for index in range(_call(_count, windows, "count") or 0):
        window = _call(_obj_index, windows, "objectAtIndex:", index)
        if chosen is None or _call(_bool, window, "isKeyWindow"):
            chosen = window
    if not chosen:
        return None
    return edge_fractions(_call(_insets, chosen, "safeAreaInsets"), _call(_rect, chosen, "bounds"))
