"""Home uses its own socket and capture queue, independent of microphone input."""
import asyncio
import base64
import ctypes
import json
import re
import threading
import time
import uuid
from collections import deque
from ctypes import wintypes

import numpy as np
import websockets
from config_client import ClientConfig as Config
from core.protocol import AudioMessage
from ..ui.voice_badge import badge
from . import logger
from .render_capture import capture


class FocusInfo(ctypes.Structure):
    _fields_ = [('size',wintypes.DWORD), ('flags',wintypes.DWORD),
                ('active',wintypes.HWND), ('focus',wintypes.HWND),
                ('rest',wintypes.HWND*4), ('caret',wintypes.RECT)]


def target():
    info=FocusInfo()
    info.size=ctypes.sizeof(info)
    if ctypes.windll.user32.GetGUIThreadInfo(0,ctypes.byref(info)) and info.active:
        return info.active,info.focus


class Take:
    def __init__(self,app,start):
        self.app=app
        self.start=start
        self.stop=threading.Event()
        self.cancelled=False
        self.destination=None
        self.inbox=asyncio.Queue()
        self.uid=str(uuid.uuid4())
        self.received=0

    def capture_thread(self):
        def emit(samples):
            self.app.loop.call_soon_threadsafe(self.inbox.put_nowait,samples)
        def opened(count,total):
            if count<total:
                logger.warning('Home: %d/%d 个播放设备可用', count,total)
        try:
            capture(self.stop,emit,opened)
        except Exception:
            logger.exception('Home 播放设备采集失败')
        finally:
            if not self.app.loop.is_closed():
                self.app.loop.call_soon_threadsafe(self.inbox.put_nowait,None)

    async def send(self,ws,raw,final=False):
        msg=AudioMessage(task_id=self.uid, source='mic',
                         data=base64.b64encode(raw).decode('ascii'), is_final=final,
                         time_start=self.start, seg_duration=Config.mic_seg_duration,
                         seg_overlap=Config.mic_seg_overlap, context=Config.context,
                         language=Config.language)
        await ws.send(msg.to_json())

    async def receive(self,ws):
        async for payload in ws:
            result=json.loads(payload)
            if result.get('task_id')==self.uid and result.get('is_final'):
                return result['text']
        raise ConnectionError('Recognition service disconnected')

    async def transmit(self,ws):
        # Bound silent pre-roll and long gaps; do not recognize an empty desktop.
        pre=deque(maxlen=5)
        quiet=0
        while True:
            block=await self.inbox.get()
            if block is None:
                break
            if self.cancelled:
                return
            rms=float(np.sqrt(np.mean(block*block)))
            if not self.stop.is_set():
                badge.level=min(1.,rms*22)
            quiet=quiet+len(block) if rms<0.00012 else 0
            if (not self.received and quiet) or quiet>16000:
                pre.append(block)
                continue
            if pre:
                block=np.concatenate([*pre,block])
                pre.clear()
            self.received+=len(block)
            await self.send(ws,block.tobytes())
        if not self.cancelled and self.received:
            await self.send(ws,b'',True)

    async def output(self,text):
        from ..output.text_output import TextOutput
        from core.tools.window_detector import get_active_window_info
        if Config.hot:
            text=self.app.hotword.get_phoneme_corrector().correct(text,k=10).text
        text=TextOutput.strip_punc(text)
        if Config.hot_rule:
            text=self.app.hotword.get_rule_corrector().substitute(text)
        text=re.sub(r'[\x00-\x1f\x7f]+',' ',text).strip()
        if not text or self.cancelled:
            return False
        # Let the user recover text from the tray without typing into another app.
        self.app.state.last_recognition_text=text
        self.app.state.set_output_text(text)
        process=get_active_window_info().get('process_name','').lower()
        paste=Config.paste or process in {p.lower() for p in Config.paste_apps}
        if not self.destination or target()!=self.destination:
            return False
        await self.app.output.output(text,paste=paste)
        return True

    async def run(self,threshold):
        success=False
        listener=None
        try:
            threading.Thread(target=self.capture_thread,name='CapsWriter Home',daemon=True).start()
            await asyncio.sleep(threshold)
            if self.cancelled:
                return
            # Use a separate connection because CapsWriter buffers per socket.
            url=f'ws://{Config.addr}:{Config.port}'
            async with websockets.connect(url,subprotocols=['binary'],proxy=None,
                                          max_size=None,open_timeout=5,close_timeout=1) as ws:
                listener=asyncio.create_task(self.receive(ws))
                await self.transmit(ws)
                if not self.cancelled and self.received and self.stop.is_set():
                    text=await asyncio.wait_for(listener,timeout=90)
                    success=await self.output(text)
        except Exception:
            logger.exception('Home 转写失败')
        finally:
            self.stop.set()
            if listener:
                listener.cancel()
                await asyncio.gather(listener,return_exceptions=True)
            if not self.cancelled:
                badge.change(self.start,'home','done' if success else 'empty')


class HomeTask:
    def __init__(self,app,shortcut):
        self.app=app
        self.shortcut=shortcut
        self.is_recording=False
        self.take=None

    def launch(self):
        self.recording_start_time=time.time()
        self.is_recording=True
        self.take=Take(self.app,self.recording_start_time)
        badge.change(self.recording_start_time,'home','listen')
        self.future=asyncio.run_coroutine_threadsafe(self.take.run(self.threshold),self.app.loop)

    def cancel(self):
        self.is_recording=False
        self.take.cancelled=True
        self.take.stop.set()
        self.future.cancel()
        badge.change(self.recording_start_time,'home','cancel')

    def finish(self):
        self.is_recording=False
        self.take.destination=target()
        badge.change(self.recording_start_time,'home','busy' if not self.future.done() else 'empty')
        self.take.stop.set()
