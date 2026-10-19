#!/bin/bash
# Prints "locked" or "unlocked" for the console session (CGSessionCopyCurrentDictionary
# via ctypes, no PyObjC needed). Exit 0 unlocked, 1 locked, 2 unknown.
/usr/bin/python3 - <<'PY'
import ctypes, ctypes.util, sys
cg = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
cg.CGSessionCopyCurrentDictionary.restype = ctypes.c_void_p
cf.CFDictionaryGetValue.restype = ctypes.c_void_p
cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
cf.CFStringCreateWithCString.restype = ctypes.c_void_p
cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
cf.CFBooleanGetValue.restype = ctypes.c_ubyte
cf.CFBooleanGetValue.argtypes = [ctypes.c_void_p]
cf.CFNumberGetValue.restype = ctypes.c_ubyte
cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
d = cg.CGSessionCopyCurrentDictionary()
if not d:
    print("unknown"); sys.exit(2)
key = cf.CFStringCreateWithCString(None, b"CGSSessionScreenIsLocked", 0x08000100)
v = cf.CFDictionaryGetValue(d, key)
if not v:
    print("unlocked"); sys.exit(0)
val = ctypes.c_int(0)
try:
    if cf.CFNumberGetValue(v, 9, ctypes.byref(val)):
        locked = bool(val.value)
    else:
        locked = bool(cf.CFBooleanGetValue(v))
except Exception:
    locked = bool(cf.CFBooleanGetValue(v))
print("locked" if locked else "unlocked"); sys.exit(1 if locked else 0)
PY
