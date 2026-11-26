"""Dial one existing Windows VPN with its saved RAS parameters; never log credentials."""
import ctypes as C
from ctypes import wintypes as W
import json
import os
import sys
import threading
import time


class DialParams(C.Structure):
    _pack_ = 4
    _fields_ = [
        ('dwSize', W.DWORD), ('szEntryName', W.WCHAR * 257),
        ('szPhoneNumber', W.WCHAR * 129), ('szCallbackNumber', W.WCHAR * 129),
        ('szUserName', W.WCHAR * 257), ('szPassword', W.WCHAR * 257),
        ('szDomain', W.WCHAR * 16), ('dwSubEntry', W.DWORD),
        ('dwCallbackId', C.c_size_t), ('dwIfIndex', W.DWORD),
        ('szEncPassword', C.c_void_p),
    ]


def emit(**kw):
    print(json.dumps(kw), flush=True)


def main():
    ras = C.WinDLL('rasapi32')
    ras.RasGetEntryDialParamsW.argtypes = [W.LPCWSTR, C.POINTER(DialParams), C.POINTER(W.BOOL)]
    ras.RasGetEntryDialParamsW.restype = W.DWORD
    ras.RasDialW.argtypes = [C.c_void_p, W.LPCWSTR, C.POINTER(DialParams), W.DWORD, C.c_void_p, C.POINTER(W.HANDLE)]
    ras.RasDialW.restype = W.DWORD
    ras.RasHangUpW.argtypes = [W.HANDLE]
    ras.RasHangUpW.restype = W.DWORD
    ras.RasGetErrorStringW.argtypes = [W.UINT, W.LPWSTR, W.DWORD]
    ras.RasGetErrorStringW.restype = W.DWORD
    entry = sys.argv[1]
    timeout = min(90, max(1, int(sys.argv[2]))) if len(sys.argv) > 2 else 60
    pbk = os.path.join(os.environ['APPDATA'], 'Microsoft', 'Network', 'Connections', 'Pbk', 'rasphone.pbk')
    p = DialParams()
    p.dwSize = C.sizeof(p)
    p.szEntryName = entry
    has_password = W.BOOL()
    handle = W.HANDLE()
    done = threading.Event()
    connected = False
    last_state = None
    error_code = None
    start = time.monotonic()

    @C.WINFUNCTYPE(None, W.UINT, W.DWORD, W.DWORD)
    def callback(message, state, error):
        nonlocal connected, last_state, error_code
        if state != last_state or error:
            emit(state=int(state), error=int(error), elapsed=round(time.monotonic()-start, 2))
            last_state = state
        if error:
            error_code = int(error)
            done.set()
        elif state == 8192:
            connected = True
            done.set()
        elif state & 4096:
            emit(user_interaction_required=True)
            done.set()
        elif state == 8193:
            done.set()

    try:
        result = ras.RasGetEntryDialParamsW(pbk, C.byref(p), C.byref(has_password))
        emit(read_saved_params_code=int(result), saved_password=bool(has_password.value),
             saved_username_present=bool(p.szUserName), structure_size=C.sizeof(p))
        if result or not has_password.value or not p.szUserName:
            return 2
        result = ras.RasDialW(None, pbk, C.byref(p), 0, C.cast(callback, C.c_void_p), C.byref(handle))
        emit(dial_start_code=int(result))
        if result:
            error_code = int(result)
        elif not done.wait(timeout):
            emit(test_timeout_seconds=timeout)
        if error_code:
            msg = C.create_unicode_buffer(512)
            ras.RasGetErrorStringW(error_code, msg, len(msg))
            emit(final_error=error_code, message=msg.value)
        emit(connected=connected, elapsed=round(time.monotonic()-start, 2))
        return 0 if connected else 1
    finally:
        if handle.value and not connected:
            emit(hangup_code=int(ras.RasHangUpW(handle)))
            # RAS teardown is asynchronous; keep callback and parameter memory alive.
            time.sleep(2)
        C.memset(C.byref(p), 0, C.sizeof(p))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
