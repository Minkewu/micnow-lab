"""macOS MicNow 1.9.0. Default connection is a bounded read, without subscriptions."""
import contextlib
import os
import re
import secrets
import select
import stat
import subprocess
import sys
import time

# Allow only the fixed 8793 status requests, including table 0, indices 0..3.
REQUESTS = {
    **{(d, 1, b''): 5 for d in (0, 1)},
    **{(d, 2, b''): 4 for d in (0, 1)},
    **{(d, 3, b'\x0f'): 17 for d in (0, 1)},
    (0, 0x33, b''): 12, (1, 0x41, b''): 1,
    **{(1, 0x51, bytes([0, i])): 4 for i in range(4)},
}


class Stop(Exception):
    pass


def request_size(dst, cmd, payload, mode='read'):
    if (dst,cmd,payload) in REQUESTS:
        return REQUESTS[dst,cmd,payload]
    if dst==1 and mode in ('front_abc','front_restore'):
        rows=((0,4),(0,5),(0,6)) if mode=='front_abc' else ((1,40),(9,0),(0,40))
        if cmd==0x52 and payload in tuple(bytes([0,i,*row]) for i,row in enumerate(rows,1)):
            return 4
        if cmd in (5,0x53) and not payload:
            return 0
        mode='speak_check'
    if dst == 1 and mode in ('speak_check','speak_apply','speak_retention','speak_compare','sw4_shift_save','sw4_option_restore','sw4_saved_observe'):
        if mode in ('sw4_shift_save','sw4_option_restore'):
            mod=32 if mode=='sw4_shift_save' else 64
            if cmd==0x52 and payload==bytes([0,0,mod,0]):
                return 4
            if cmd in (5,0x53) and not payload:
                return 0
        # RAM-only SW4 test. No SAVE, reboot or arbitrary key in this mode.
        if mode=='speak_compare' and cmd==0x52 and payload in (bytes([0,0,32,0]),bytes([0,0,64,0])):
            return 4
        if mode == 'speak_retention' and cmd == 5 and not payload:
            return 0
        if cmd == 0xD3 and not payload:
            return 6
        if cmd == 4 and payload in (bytes(4),bytes([1,0,0,0])):
            return 4
        if mode == 'speak_apply':
            # Deliberately no arbitrary payloads, profiles, other keys or reset.
            if cmd == 0x52 and payload in (bytes([0,0,0,42]),bytes([0,0,64,0])):
                return 4
            if cmd == 0x53 and not payload:
                return 0
    raise Stop('command_not_allowed')


def crc8(data):
    value = 0
    for b in data:
        value ^= b
        for _ in range(8):
            value = (value << 1 ^ (7 if value & 128 else 0)) & 255
    return value


def frame(dest, cmd, payload, seq, mode='read'):
    request_size(dest,cmd,payload,mode)
    body = bytes([dest, 15, 16, cmd, seq, len(payload)]) + payload
    return b'\xff' + body + bytes([crc8(body)])


def packets(buf, chunk):
    buf.extend(chunk)
    while buf:
        start = buf.find(b'\xff')
        if start < 0:
            buf.clear()
            return
        del buf[:start]
        if len(buf) < 7:
            return
        size = buf[6] + 8
        if buf[3] != 16 or size > 32:
            del buf[0]
            continue
        if len(buf) < size:
            return
        if crc8(buf[1:size-1]) != buf[size-1]:
            del buf[0]
            continue
        data = bytes(buf[:size])
        del buf[:size]
        yield data


def decode(raw, dst, cmd, seq, length, via_receiver):
    dest, src, _, kind, sequence = raw[1:6]
    data = raw[7:-1]
    if dest != 15 or sequence != seq or kind not in (14, 15) or data[:1] != bytes([cmd]):
        return None
    if src != dst and not (kind == 15 and via_receiver and src == 0):
        return None
    if len(data) < 3 or data[1] != 25:
        raise Stop('protocol_mismatch')
    if kind == 15:
        if len(data) != 4:
            raise Stop('bad_nack')
        raise Stop('link_not_ready' if data[2:] == b'\x05\x04' else 'nack_' + data[2:].hex())
    if len(data) != length + 3 or data[2]:
        raise Stop('invalid_ack')
    return data[3:]


def exchange(fd, wireless, *, mode='read', on_event=None):
    seq = secrets.randbelow(256)
    buf = bytearray()
    total = time.monotonic() + (20 if mode == 'read' else 510 if mode in ('speak_compare','sw4_saved_observe') else 210)

    def ask(dst, cmd, payload=b''):
        nonlocal seq
        seq = (seq + 1) % 256
        size = request_size(dst,cmd,payload,mode)
        msg = frame(dst, cmd, payload, seq,mode)
        until = min(total, time.monotonic() + 2.5)
        if time.monotonic() >= until or os.write(fd, msg) != len(msg):
            raise Stop('transport_error')
        while time.monotonic() < until:
            if not select.select([fd], [], [], max(0, until - time.monotonic()))[0]:
                break
            chunk = os.read(fd, 4096)
            if not chunk:
                raise Stop('disconnected')
            response = None
            for raw in packets(buf, chunk):
                if on_event and raw[1:5] == bytes([15,1,16,0x21]):
                    on_event(raw[7:-1])
                reply = decode(raw, dst, cmd, seq, size, wireless)
                if reply is not None and response is None:
                    response = reply
            if response is not None:
                return response
        raise Stop('timeout_%s_%02x' % ('tx' if dst else 'receiver', cmd))
    return ask


def discover(tree):
    matches = []
    for node in re.split(r'^\+-o ', tree, flags=re.M):
        props = dict(re.findall(r'^\s*\|\s+"(idVendor|idProduct)" = (\d+)\s*$', node, re.M))
        pid = props.get('idProduct')
        if props.get('idVendor') != '13908' or pid not in ('20309', '19797'):
            continue
        # Ignore duplicate nested interfaces. A root block describes exactly one USB unit.
        ports = set(re.findall(r'"IOCalloutDevice" = "(/dev/cu\.usbmodem[a-zA-Z0-9]+)"', node))
        matches.append(('dongle' if pid == '20309' else 'usb', ports))
    if len(matches) != 1:
        raise Stop('multiple_devices' if matches else 'no_device')
    kind, ports = matches[0]
    if len(ports) != 1:
        raise Stop('port_unknown')
    return kind, ports.pop()


def endpoint():
    if sys.platform != 'darwin':
        raise Stop('unsupported_os')
    tree = subprocess.check_output(['/usr/sbin/ioreg','-r','-c','IOUSBHostDevice','-w0','-l'],
                                   stderr=subprocess.DEVNULL, timeout=6)
    return discover(tree.decode('utf8','replace'))


@contextlib.contextmanager
def port(kind, path):
    import array
    import copy
    import fcntl
    import termios
    import tty
    if not re.fullmatch(r'/dev/cu\.usbmodem[a-zA-Z0-9]+', path) or not stat.S_ISCHR(os.lstat(path).st_mode):
        raise Stop('invalid_port')
    check = subprocess.run(['/usr/sbin/lsof','-nP','-t',path,path.replace('cu.', 'tty.')],
                           capture_output=True, timeout=5)
    if check.stdout.strip():
        raise Stop('port_busy')
    if check.returncode != 1 or check.stderr.strip():
        raise Stop('ownership_unknown')
    fd = os.open(path, os.O_RDWR|os.O_NOCTTY|os.O_NONBLOCK|os.O_NOFOLLOW)
    old = None
    try:
        fcntl.ioctl(fd, termios.TIOCEXCL)
        if endpoint() != (kind, path) or os.fstat(fd).st_rdev != os.lstat(path).st_rdev:
            raise Stop('device_changed')
        old = termios.tcgetattr(fd)
        tty.setraw(fd, termios.TCSANOW)
        settings = copy.deepcopy(termios.tcgetattr(fd))
        settings[2] = termios.CLOCAL|termios.CREAD|termios.CS8
        settings[4] = settings[5] = termios.B115200
        settings[6][termios.VMIN] = settings[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, settings)
        fcntl.ioctl(fd, termios.TIOCMBIS, array.array('i',[termios.TIOCM_DTR]))
        yield fd
    finally:
        try:
            if old is not None:
                termios.tcsetattr(fd, termios.TCSANOW, old)
        finally:
            os.close(fd)


def snapshot(kind, ask):
    def ping(dst):
        value = ask(dst, 1)
        if value[0] != 25:
            raise Stop('protocol_mismatch')
        return int.from_bytes(value[1:], 'little')

    def version(dst):
        v = ask(dst, 2)
        caps = ask(dst, 3, b'\x0f')
        if v[3] or caps[0] != 15:
            raise Stop('protocol_mismatch')
        needs = {1:15, 3:1, 5:1, 6:3} if dst else {1:7, 3:2}
        if not all(caps[k] & mask == mask for k,mask in needs.items()):
            raise Stop('capability_mismatch')
        return '.'.join(map(str, v[:3]))

    def peer():
        value = ask(0, 0x33)
        addr = value[3:9]
        if value[0] != 1 or addr in (b'\x00'*6, b'\xff'*6):
            raise Stop('link_not_ready')
        return addr

    report = {'protocol':'1.9.0', 'transport':kind}
    if kind == 'dongle':
        ping(0)
        report['receiver'] = version(0)
        before = peer()
    uptime = ping(1)
    report['tx'] = version(1)
    if ask(1,0x41) != b'\x00':
        raise Stop('not_profile_0')
    keys = []
    for i in range(4):
        request = bytes([0,i])
        reply = ask(1,0x51,request)
        if reply[:2] != request:
            raise Stop('wrong_key_echo')
        keys.append(reply[2:].hex(' ').upper())
    if ask(1,0x41) != b'\x00' or ping(1)<uptime or (kind=='dongle' and peer()!=before):
        raise Stop('device_changed')
    return dict(report, profile=0, table0=keys, status='read_verified')


def probe():
    report = {}
    try:
        kind, path = endpoint()
        report['transport'] = kind
        with port(kind, path) as fd:
            result = snapshot(kind, exchange(fd, kind=='dongle'))
        return result
    except Stop as e:
        report['status'] = str(e)
    except PermissionError:
        report['status'] = 'permission_denied'
    except (OSError, subprocess.SubprocessError) as e:
        report.update(status='transport_unavailable', errno=getattr(e,'errno',None))
    return report
