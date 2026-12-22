"""macOS Core Audio process input metadata only. No audio stream or tap."""
import ctypes as C
import sys

TYPELESS = frozenset('now.typeless.desktop' + suffix for suffix in
                     ('', '.helper', '.helper.Renderer', '.helper.Plugin'))


def route(ids, text):
    """Only expose the type of Typeless input. No PID, device ID or other labels."""
    clients = ids(1, 'prs#')
    if not clients:
        return 'unavailable'
    active = []
    seen = unknown = False
    for client in clients:
        if text(client, 'pbid') not in TYPELESS:
            continue
        seen = True
        running = ids(client, 'piri')
        if running == [0]:
            continue
        if running != [1]:
            unknown = True
            continue
        inputs = ids(client, 'pdv#', 'inpt')
        if not inputs:
            unknown = True
            continue
        active.extend(inputs)
    if unknown or len(set(active)) > 1:
        return 'ambiguous'
    if not active:
        return 'idle' if seen else 'unavailable'
    label = text(active[0], 'lnam')
    return 'USBAudio1.0' if label == 'USBAudio1.0' else 'other' if label else 'unavailable'


def inspect(reader=None):
    if sys.platform != 'darwin':
        return 'unavailable'
    u32 = C.c_uint32
    ca = C.CDLL('/System/Library/Frameworks/CoreAudio.framework/CoreAudio')
    cf = C.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
    get = ca.AudioObjectGetPropertyData
    get.argtypes = [u32, C.POINTER(u32), u32, C.c_void_p, C.POINTER(u32), C.c_void_p]
    get.restype = C.c_int32
    cf.CFStringGetCString.argtypes = [C.c_void_p, C.c_char_p, C.c_long, u32]
    cf.CFStringGetCString.restype = C.c_ubyte
    cf.CFRelease.argtypes = [C.c_void_p]
    cf.CFRelease.restype = None

    def read(obj, key, scope, target):
        addr = (u32*3)(int.from_bytes(key.encode('ascii'), 'big'),
                       int.from_bytes(scope.encode('ascii'), 'big'), 0)
        size = u32(C.sizeof(target))
        if get(obj, addr, 0, None, C.byref(size), C.byref(target)) or size.value > C.sizeof(target):
            return 0
        return size.value

    def ids(obj, key, scope='glob'):
        # Core Audio scalar properties require an exact size on some versions of macOS.
        result = (u32*(1 if key in ('piri','dIn ','livn','tran','gone') else 512))()
        count = read(obj, key, scope, result)
        return list(result[:count//4]) if count % 4 == 0 else []

    def text(obj, key):
        ref = C.c_void_p()
        if read(obj, key, 'glob', ref) != C.sizeof(ref) or not ref.value:
            return None
        try:
            buf = C.create_string_buffer(512)
            if cf.CFStringGetCString(ref, buf, len(buf), 0x08000100):
                return buf.value.decode('utf-8', 'replace')
        finally:
            cf.CFRelease(ref)
        return None
    return (reader or route)(ids, text)


if __name__ == '__main__':
    print(inspect())
