"""Non-activating, click-through voice capture indicator for Windows."""
import ctypes as C
from ctypes import wintypes as W
import math
import queue
import struct
import threading
import time
from PIL import Image, ImageDraw, ImageFilter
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

def frame(kind, phase, t, level, width=100, height=56):
    s = 3
    def box(*v):
        return tuple(round(x*s) for x in v)
    img = Image.new('RGBA',(100*s,56*s))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle(box(9,10,91,49),19*s,fill=(0,8,24,85))
    img = img.filter(ImageFilter.GaussianBlur(3*s))
    d = ImageDraw.Draw(img)
    ink = '#10202E'
    accent = '#57D9FF' if kind=='home' else '#60EFBB'
    if phase=='busy': accent='#C1B1FF'
    if phase=='done': accent='#60EFBB'
    if phase=='empty': accent='#FFCA78'
    d.rounded_rectangle(box(7,6,93,46),20*s,fill=ink,outline='#415565',width=2)
    def line(points,color,w):
        d.line([box(x,y) for x,y in points],fill=color,width=round(s*w),joint='curve')
        for x,y in (points[0],points[-1]):
            d.ellipse(box(x-w/2,y-w/2,x+w/2,y+w/2),fill=color)
    d.rounded_rectangle(box(24,14,32,29),4*s,fill=accent)
    d.arc(box(20,17,36,34),0,180,fill=accent,width=2*s)
    line([(28,34),(28,38)],accent,2)
    line([(24,38),(32,38)],accent,2)
    if phase=='listen':
        for i in range(7):
            amp=(.5+.5*math.sin(t*16+i*2.1))
            half=1.45+(2+level*9)*(.30+.70*amp)*[.55,.8,.9,1,.9,.8,.55][i]
            x=49+5.2*i
            d.rounded_rectangle(box(x-1.4,26-half,x+1.4,26+half),4,fill=accent)
    elif phase=='busy':
        d.ellipse(box(55,17,73,35),outline='#374057',width=2*s)
        d.arc(box(55,17,73,35),t*410,t*410+235,fill=accent,width=3*s)
    elif phase=='done':
        line([(54,26),(61,32),(74,19)],accent,3)
    else:
        line([(57,19),(71,33)],accent,2.6)
        line([(57,33),(71,19)],accent,2.6)
    return img.resize((width,height),Image.Resampling.LANCZOS)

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
        w,h=round(100*s),round(56*s)
        self.size=W.SIZE(w,h)
        self.pt=W.POINT((info.work.left+info.work.right-w)//2,info.work.bottom-h-round(10*s))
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
        token=phase=None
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
                        self.level=0.
                    elif token!=key or not phase:
                        continue
                    phase=state
                    start=time.monotonic()
                elapsed=time.monotonic()-start
                if phase=='listen' and elapsed < .23:
                    continue
                end={'done':.66,'empty':1.15,'cancel':0,'busy':45}.get(phase)
                if end is not None and elapsed>=end:
                    if window: window.close()
                    window=phase=None
                    continue
                if not window: window=Popup()
                alpha=min(1,(end-elapsed)/.24) if end else min(1,(elapsed-.23)/.10)
                window.draw(kind,phase,elapsed,self.level,alpha)
            except Exception:
                logger.exception('Voice indicator unavailable')
                if window: window.close()
                window=phase=None

badge=Indicator()
