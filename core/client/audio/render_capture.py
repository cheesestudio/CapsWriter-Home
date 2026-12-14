"""WASAPI shared-mode render loopback. COM objects live only on the capture thread."""
import ctypes as C
import struct
import time
import uuid
import numpy as np

P, U, I, Q = C.c_void_p, C.c_uint32, C.c_int32, C.c_uint64
ref = C.byref
ole = C.OleDLL('ole32')
ole.CoCreateInstance.argtypes = (P, P, U, P, P)
ole.CoInitializeEx.argtypes = (P, U)
ole.CoTaskMemFree.restype = None
ole.CoTaskMemFree.argtypes = (P,)
ole.CoUninitialize.restype = None

def iid(s):
    return C.create_string_buffer(uuid.UUID(s).bytes_le)

ENUM = iid('bcde0395-e52f-467c-8e3d-c4579291692e')
I_ENUM = iid('a95664d2-9614-4f35-a746-de8db63617e6')
I_AUDIO = iid('1cb9ad4c-dbfa-4c32-b178-c2f568a703b2')
I_CAPTURE = iid('c8adbd64-e71e-48a0-a4de-185c395cd317')

def method(ptr, idx, *args):
    address = C.cast(ptr, C.POINTER(C.POINTER(P))).contents[idx]
    return C.WINFUNCTYPE(I, P, *args)(address)

def check(hr):
    if hr < 0:
        raise OSError('WASAPI 0x%08x' % (hr & 0xffffffff))

def release(p):
    if p:
        method(p, 2)(p)
        p.value = None

class Render:
    def __init__(self, device):
        self.audio, self.reader = a, r = P(), P()
        fmt = P()
        try:
            check(method(device, 3, P,U,P,P)(device,I_AUDIO,23,None,ref(a)))
            check(method(a, 8, P)(a,ref(fmt)))
            tag, self.channels, self.rate, _, self.stride, bits, extra = struct.unpack(
                '<HHIIHHH', C.string_at(fmt,18))
            if tag == 0xfffe and extra >= 22:
                tag = U.from_address(fmt.value + 24).value
            self.dtype = {(3,32):'<f4', (1,16):'<i2', (1,32):'<i4'}.get((tag,bits))
            if not self.dtype or self.channels < 1 or not 8000 <= self.rate <= 384000:
                raise OSError('Unsupported output format')
            self.factor = 1 if tag == 3 else 1.0 / (1 << (bits-1))
            # AUDCLNT_SHAREMODE_SHARED, AUDCLNT_STREAMFLAGS_LOOPBACK
            check(method(a,3,U,U,Q,Q,P,P)(a,0,0x20000,2000000,0,fmt,None))
            check(method(a,14,P,P)(a,I_CAPTURE,ref(r)))
            self.fetch = method(r,3,P,P,P,P,P)
            self.done = method(r,4,U)
            check(method(a,10)(a))
        except Exception:
            self.close()
            raise
        finally:
            if fmt:
                ole.CoTaskMemFree(fmt)
        self.kernel = None
        if self.rate > 16000:
            t = np.arange(-23,24)
            h = np.sinc(t * 14500 / self.rate) * np.hamming(47)
            self.kernel = (h/h.sum()).astype('f')

    def packets(self):
        data, n, flags, stamp = P(), U(), U(), Q()
        while True:
            hr = self.fetch(self.reader,ref(data),ref(n),ref(flags),None,ref(stamp))
            check(hr)
            if hr == 0x08890001 or n.value == 0:
                return
            try:
                raw = None if flags.value & 2 or not data else C.string_at(data,self.stride*n.value)
            finally:
                check(self.done(self.reader,n))
            if not raw:
                continue
            mono = np.frombuffer(raw,self.dtype).reshape(-1,self.channels).mean(axis=1,dtype='f')
            if not mono.any():
                continue
            mono *= self.factor
            if self.kernel is not None and len(mono) >= len(self.kernel):
                mono = np.convolve(mono,self.kernel,'same')
            if self.rate == 48000:
                mono = mono[::3]
            elif self.rate != 16000:
                x = np.arange(round(len(mono)*16000/self.rate))*(self.rate/16000)
                mono = np.interp(x,np.arange(len(mono)),mono).astype('f')
            ts = stamp.value/1e7
            if flags.value & 4 or abs(ts-time.perf_counter()) > 1:
                ts = time.perf_counter()-n.value/self.rate
            yield ts, mono

    def close(self):
        if self.audio:
            method(self.audio,11)(self.audio)
        release(self.reader)
        release(self.audio)

def open_outputs(outputs):
    enum, devices, count = P(), P(), U()
    try:
        ole.CoCreateInstance(ENUM,None,1,I_ENUM,ref(enum))
        # eRender only. Never enumerate or open microphone endpoints.
        check(method(enum,3,U,U,P)(enum,0,1,ref(devices)))
        check(method(devices,3,P)(devices,ref(count)))
        for i in range(count.value):
            dev = P()
            try:
                check(method(devices,4,U,P)(devices,i,ref(dev)))
                outputs.append(Render(dev))
            except OSError:
                pass
            finally:
                release(dev)
    finally:
        release(devices)
        release(enum)
    return count.value

def capture(stop, emit, opened):
    """Mix endpoint packets by QPC time and return 16 kHz mono blocks."""
    ole.CoInitializeEx(None,0)
    outputs = []
    origin = time.perf_counter()
    try:
        total = open_outputs(outputs)
        if not outputs:
            raise OSError('No shared render endpoint')
        opened(len(outputs),total)
        cursor = 0
        buf = np.zeros(16000,'f')
        while True:
            ending = stop.is_set()
            for device in outputs[:]:
                try:
                    for ts, samples in device.packets():
                        pos = round((ts-origin)*16000)-cursor
                        if pos < 0:
                            samples = samples[-pos:]
                            pos = 0
                        end = pos+len(samples)
                        if end > len(buf):
                            buf = np.pad(buf,(0,end-len(buf)))
                        buf[pos:end] += samples
                except OSError:
                    outputs.remove(device)
                    device.close()
            if not outputs:
                raise OSError('Render devices disconnected')
            # Leave some slack for endpoints with different driver latencies.
            target = round((time.perf_counter()-origin)*16000) - (0 if ending else 1600)
            if ending or target-cursor >= 800:
                size = max(0, min(target-cursor,len(buf)))
                if size:
                    emit(buf[:size].clip(-1,1).copy())
                    buf[:-size] = buf[size:]
                    buf[-size:] = 0
                    cursor += size
            if ending:
                break
            stop.wait(.012)
    finally:
        for device in outputs:
            device.close()
        ole.CoUninitialize()
