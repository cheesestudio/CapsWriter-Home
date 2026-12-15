"""Place the voice indicator using only focus geometry, never field contents."""
import ctypes as C
from _ctypes import COMError
from ctypes import wintypes as W
import os
from pathlib import Path
import queue
import threading
from uuid import UUID

from .badge_art import WIDTH, HEIGHT


_preference = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'CapsWriter-Home' / 'badge-position.txt'


def follows_input():
    try:
        return _preference.read_text(encoding='utf-8').strip() != 'fixed'
    except (OSError, UnicodeError):
        return True


def save_position(follow):
    _preference.parent.mkdir(parents=True, exist_ok=True)
    tmp = _preference.with_suffix('.tmp')
    tmp.write_text('input' if follow else 'fixed', encoding='utf-8')
    tmp.replace(_preference)


def choose_position(work, anchor, width, height, margin, mouse=None):
    """Physical pixels. Keep the entire shadow outside the field and work-area edges."""
    left, top, right, bottom = work
    if anchor:
        x1, y1, x2, y2 = anchor
        mid = (x1 + x2 - width) // 2
        lo, hi = left + margin, right - margin - width
        # Prefer above, then below. Shift sideways to avoid covering the pointer.
        xs = [mid]
        if mouse:
            xs += [mouse[0] - width - 3*margin, mouse[0] + 3*margin]
        for y in (y1 - height, y2 + margin):
            if top + margin <= y <= bottom - height - margin:
                for x in xs:
                    x = max(lo, min(x, hi))
                    if not mouse or not (x - margin <= mouse[0] <= x + width + margin
                                         and y - margin <= mouse[1] <= y + height + margin):
                        return x, y
                return max(lo, min(mid, hi)), y
    return (left + right - width) // 2, bottom - height - margin


P, I, U = C.c_void_p, C.c_int, C.c_uint
user = C.WinDLL('user32')
user.GetForegroundWindow.restype = P
user.MonitorFromRect.restype = P
user.MonitorFromWindow.restype = P


class _Monitor(C.Structure):
    _fields_ = [('size', U), ('screen', W.RECT), ('work', W.RECT), ('flags', U)]


class _GUIThreadInfo(C.Structure):
    _fields_ = [('size', U), ('flags', U), ('active', P), ('focus', P),
                ('capture', P), ('menu', P), ('move', P), ('caret', P), ('rc', W.RECT)]


def _rect(r):
    return r.left, r.top, r.right, r.bottom


def _scale(mon):
    dpi = U(96)
    if C.windll.shcore.GetDpiForMonitor(P(mon), 0, C.byref(dpi), C.byref(U())):
        return 1
    return max(1, dpi.value / 96)


def _compact_field(r):
    # Use logical pixels so the same input box behaves alike across monitors.
    mon = user.MonitorFromRect(C.byref(r), 0)
    return mon and r.right > r.left and 0 < r.bottom - r.top <= 240 * _scale(mon)


def _native_anchor():
    info = _GUIThreadInfo()
    info.size = C.sizeof(info)
    if not user.GetGUIThreadInfo(0, C.byref(info)):
        return None
    if info.focus:
        name = C.create_unicode_buffer(80)
        user.GetClassNameW(P(info.focus), name, len(name))
        if name.value.lower().startswith(('edit', 'richedit')):
            r = W.RECT()
            if user.GetWindowRect(P(info.focus), C.byref(r)) and _compact_field(r):
                return _rect(r)
    if info.caret and info.rc.bottom > info.rc.top:
        user.MapWindowPoints(P(info.caret), None, C.byref(info.rc), 2)
        return _rect(info.rc)


# COM slots from UIAutomationClient.h. The bundled runtime includes ctypes,
# but no COM wrappers. Use a separate MTA thread so a slow app cannot stall
# audio capture, rendering, or text insertion.
def _method(slot, name, *args):
    return C.WINFUNCTYPE(C.HRESULT, *args)(slot, name)


_release = C.WINFUNCTYPE(U)(2, 'Release')
_focus = _method(8, 'GetFocusedElement', P)
_raw_walker = _method(16, 'get_RawViewWalker', P)
_parent = _method(3, 'GetParentElement', P, P)
_control = _method(21, 'get_CurrentControlType', P)
_bounds = _method(43, 'get_CurrentBoundingRectangle', P)
_pattern = _method(14, 'GetCurrentPatternAs', I, P, P)
_caret_range = _method(10, 'GetCaretRange', P, P)
_rectangles = _method(10, 'GetBoundingRectangles', P)
_text2 = UUID('506a921a-fcc9-409f-b23b-37eb74106872').bytes_le


def _editor_caret(element):
    pattern, span, array = P(), P(), P()
    try:
        _pattern(element, 10024, _text2, C.byref(pattern))
        active = I()
        if pattern:
            _caret_range(pattern, C.byref(active), C.byref(span))
        if not span or not active.value:
            return None
        _rectangles(span, C.byref(array))
        if not array:
            return None
        values = []
        for n in range(4):
            value = C.c_double()
            C.oledll.oleaut32.SafeArrayGetElement(array, C.byref(I(n)), C.byref(value))
            values.append(round(value.value))
        x, y, w, h = values
        if h > 0:
            return x, y, x+w, y+h
    finally:
        if array:
            C.oledll.oleaut32.SafeArrayDestroy(array)
        if span:
            _release(span)
        if pattern:
            _release(pattern)


def _composer_rect(field, groups, document, client, scale):
    """Match a bottom composer with a toolbar above and a send row below."""
    x, y, right, bottom = field
    dx, dy, dr, db = document
    cx, cy, cr, cb = client
    # On mixed-DPI desktops QQ can report the wrong origin for its entire
    # web document. Translate only when it fills the actual client area.
    tolerance = 4 * scale
    if (abs((dr - dx) - (cr - cx)) > tolerance or
            abs((db - dy) - (cb - cy)) > tolerance):
        return None
    if right - x < 120 * scale or not (dy < y < bottom <= db):
        return None
    for left, top, end, base in groups:
        if (abs(left - x) <= tolerance and abs(end - right) <= tolerance
                and 16 * scale <= y - top <= 100 * scale
                and 16 * scale <= base - bottom <= 120 * scale
                and -tolerance <= db - base <= 40 * scale
                and dx <= left < end <= dr and top >= dy):
            return left - dx + cx, top - dy + cy, end - dx + cx, base - dy + cy
    return None


def _chat_anchor(automation, element, window):
    # QQ NT exposes its editable area as nested Groups, not an Edit. Inspect
    # only the focused branch, never enumerate messages or read text.
    client = W.RECT()
    if not window or not user.GetClientRect(P(window), C.byref(client)):
        return None
    user.MapWindowPoints(P(window), None, C.byref(client), 2)
    scale = _scale(user.MonitorFromWindow(P(window), 2))
    field = W.RECT()
    _bounds(element, C.byref(field))
    walker, node = P(), P()
    groups = []
    try:
        _raw_walker(automation, C.byref(walker))
        if not walker:
            return None
        for _ in range(16):
            parent = P()
            _parent(walker, node or element, C.byref(parent))
            if node:
                _release(node)
            node = parent
            if not node:
                break
            kind, r = I(), W.RECT()
            _control(node, C.byref(kind))
            if kind.value in (50026, 50030):
                _bounds(node, C.byref(r))
                if kind.value == 50030:  # Document
                    return _composer_rect(_rect(field), groups, _rect(r), _rect(client), scale)
                groups.append(_rect(r))
            elif kind.value == 50032:  # Window
                break
    finally:
        if node:
            _release(node)
        if walker:
            _release(walker)


def _focused_anchor(automation, native, window):
    element = P()
    try:
        _focus(automation, C.byref(element))
        if not element:
            return None
        kind, r = I(), W.RECT()
        _control(element, C.byref(kind))
        if kind.value == 50026:  # Group
            return _chat_anchor(automation, element, window)
        if kind.value not in (50003, 50004, 50030):  # ComboBox, Edit, Document
            return None
        _bounds(element, C.byref(r))
        if _compact_field(r):
            return _rect(r)
        return native or _editor_caret(element)
    finally:
        if element:
            _release(element)


_requests = queue.Queue(maxsize=1)


def _lookup_loop():
    user.SetThreadDpiAwarenessContext(P(-4))
    ole = C.oledll.ole32
    ole.CoInitializeEx(None, 0)
    automation = P()
    try:
        while True:
            target = _requests.get()
            try:
                if target.window != user.GetForegroundWindow():
                    continue
                if not automation:
                    cls = UUID('ff48dba4-60ef-4201-aa87-54103eef594e').bytes_le
                    iid = UUID('30cbe57d-d9d0-452a-ab13-7ac5ac4825ee').bytes_le
                    ole.CoCreateInstance(cls, None, 1, iid, C.byref(automation))
                anchor = _focused_anchor(automation, target.anchor, target.window)
                if anchor and target.window == user.GetForegroundWindow():
                    target.anchor = anchor
            except (OSError, ValueError, OverflowError, COMError):
                # UI Automation is optional, including for elevated applications.
                continue
    finally:
        if automation:
            _release(automation)
        ole.CoUninitialize()


class Placement:
    """One snapshot per dictation. Never move the badge onto a newly focused app."""
    def __init__(self):
        self.window = self.anchor = None
        if follows_input():
            self.window = user.GetForegroundWindow()
            self.anchor = _native_anchor()
            try:
                _requests.put_nowait(self)
            except queue.Full:
                pass

    def geometry(self):
        anchor = self.anchor if self.window == user.GetForegroundWindow() else None
        mon = None
        if anchor:
            r = W.RECT(*anchor)
            r.right = max(r.right, r.left + 1)
            mon = user.MonitorFromRect(C.byref(r), 0)
        if not mon:
            anchor = None
            mon = user.MonitorFromWindow(None, 1)
        info = _Monitor()
        info.size = C.sizeof(info)
        if not user.GetMonitorInfoW(P(mon), C.byref(info)):
            raise C.WinError()
        scale = _scale(mon)
        w, h = round(WIDTH * scale), round(HEIGHT * scale)
        pt = W.POINT()
        mouse = (pt.x, pt.y) if user.GetCursorPos(C.byref(pt)) else None
        x, y = choose_position(_rect(info.work), anchor, w, h, round(4*scale), mouse)
        return W.POINT(x, y), W.SIZE(w, h)


threading.Thread(target=_lookup_loop, name='CapsWriter focus', daemon=True).start()
