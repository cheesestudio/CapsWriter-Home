"""Non-activating, click-through voice capture indicator for Windows."""
import ctypes as C
from ctypes import wintypes as W
import queue
import struct
import threading
import time
from .badge_art import WIDTH, HEIGHT, frame
from . import logger

P, I, U = C.c_void_p, C.c_int, C.c_uint
u, g = C.WinDLL('user32'), C.WinDLL('gdi32')

def bind(lib, name, result, *params):
    fn = getattr(lib, name)
    fn.argtypes, fn.restype = params, result
    return fn

create = bind(u,'CreateWindowExW',P,U,C.c_wchar_p,C.c_wchar_p,U,I,I,I,I,P,P,P,P)
front = bind(u,'GetForegroundWindow',P)
monitor = bind(u,'MonitorFromWindow',P,P,U)
monitor_info = bind(u,'GetMonitorInfoW',I,P,P)
show = bind(u,'ShowWindow',I,P,I)
destroy = bind(u,'DestroyWindow',I,P)
update = bind(u,'UpdateLayeredWindow',I,P,P,P,P,P,P,U,P,U)
create_dc = bind(g,'CreateCompatibleDC',P,P)
create_bitmap = bind(g,'CreateDIBSection',P,P,P,U,P,P,U)
select = bind(g,'SelectObject',P,P,P)
delete = bind(g,'DeleteObject',I,P)
delete_dc = bind(g,'DeleteDC',I,P)
peek = bind(u,'PeekMessageW',I,P,P,U,U,U)
dispatch = bind(u,'DispatchMessageW',C.c_ssize_t,P)

class Monitor(C.Structure):
    _fields_ = [('size',U), ('screen',W.RECT), ('work',W.RECT), ('flags',U)]

class Popup:
    def __init__(self):
        # WS_EX_LAYERED | TRANSPARENT | TOOLWINDOW | NOACTIVATE | TOPMOST
        self.hwnd = create(0x080800A8,'STATIC','CapsWriter · Voice',0x80000000,
                           0,0,1,1,None,None,None,None)
        if not self.hwnd:
            raise C.WinError()
        info=Monitor()
        info.size=C.sizeof(info)
        mon=monitor(None,1)  # primary monitor, above the taskbar
        if not monitor_info(mon,C.byref(info)):
            raise C.WinError()
        dpi=U(96)
        try:
            C.windll.shcore.GetDpiForMonitor(P(mon),0,C.byref(dpi),C.byref(U()))
        except Exception:
            pass
        s=max(1,dpi.value/96)
        w,h=round(WIDTH*s),round(HEIGHT*s)
        self.size=W.SIZE(w,h)
        self.pt=W.POINT((info.work.left+info.work.right-w)//2,info.work.bottom-h-round(4*s))
        self.dc=create_dc(None)
        header=struct.pack('<IiiHHIIiiII',40,w,-h,1,32,0,4*w*h,0,0,0,0)
        self.bits=P()
        self.bitmap=create_bitmap(self.dc,header,0,C.byref(self.bits),None,0)
        if not self.bits:
            raise C.WinError()
        self.old=select(self.dc,self.bitmap)

    def draw(self,kind,phase,t,level,alpha):
        img=frame(kind,phase,t,level,self.size.cx,self.size.cy)
        raw=img.convert('RGBa').tobytes('raw','BGRa')
        C.memmove(self.bits,raw,len(raw))
        blend=(C.c_ubyte*4)(0,0,round(255*alpha),1)
        if not update(self.hwnd,None,C.byref(self.pt),C.byref(self.size),self.dc,
                      C.byref(W.POINT()),0,blend,2):
            raise C.WinError()
        show(self.hwnd,8)
        msg=W.MSG()
        while peek(C.byref(msg),None,0,0,1):
            dispatch(C.byref(msg))

    def close(self):
        destroy(self.hwnd)
        select(self.dc,self.old)
        delete(self.bitmap)
        delete_dc(self.dc)

class Indicator:
    def __init__(self):
        self.events=queue.Queue()
        self.level=0.
        threading.Thread(target=self._run,name='CapsWriter indicator',daemon=True).start()

    def change(self,token,kind,phase):
        self.events.put((token,kind,phase))

    def _run(self):
        try:
            bind(u,'SetThreadDpiAwarenessContext',P,P)(P(-4))
        except Exception:
            pass
        window=None
        token=phase=pending=None
        level=0.0
        while True:
            try:
                try:
                    event=self.events.get(timeout=.04 if phase else None)
                except queue.Empty:
                    event=None
                if event:
                    key,source,state=event
                    if state=='listen':
                        token,kind=key,source
                        self.level=level=0.
                        pending=None
                    elif token!=key or not phase:
                        continue
                    # Keep a short sweep visible even for sub-200 ms recognition.
                    # This only delays the check mark, never text insertion.
                    if phase == 'busy' and state in ('done', 'empty'):
                        pending=state
                    else:
                        phase=state
                        start=time.monotonic()
                elapsed=time.monotonic()-start
                if phase == 'busy' and pending and elapsed >= .28:
                    phase,pending=pending,None
                    start=time.monotonic()
                    elapsed=0.
                if phase == 'listen':
                    level += (self.level-level) * (.74 if self.level > level else .26)
                if phase=='listen' and elapsed < .23:
                    continue
                end={'done':.66,'empty':1.15,'cancel':0,'busy':45}.get(phase)
                if end is not None and elapsed>=end:
                    if window: window.close()
                    window=phase=None
                    continue
                if not window: window=Popup()
                alpha=min(1,(end-elapsed)/.24) if end else min(1,(elapsed-.23)/.10)
                window.draw(kind,phase,elapsed,level,alpha)
            except Exception:
                logger.exception('Voice indicator unavailable')
                if window: window.close()
                window=phase=None

badge=Indicator()
