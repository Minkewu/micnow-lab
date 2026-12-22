"""Inspect process and input object identity on macOS. Never create an audio stream."""
from typeless_route import inspect


def measure(ids, text, clients):
    def scalar(obj,key):
        data = ids(obj,key)
        return data[0] if len(data)==1 else None

    roles, names = {}, []
    for dev in ids(1,'dev#'):
        if not ids(dev,'stm#','inpt') or scalar(dev,'livn') != 1:
            continue
        transport = scalar(dev,'tran')
        name = text(dev,'lnam')
        if name == 'USBAudio1.0':
            names.append(dev)
        if transport == int.from_bytes(b'usb ','big'):
            model = (text(dev,'muid') or '').upper()
            if (text(dev,'uid ') or '').startswith('AppleUSBAudioEngine:'):
                if model.endswith(':3654:4F55'):
                    roles[dev] = 'dongle'
                if model.endswith(':3654:4D55'):
                    roles[dev] = 'usb'
        if transport == int.from_bytes(b'bltn','big'):
            roles[dev] = 'builtin'
    processes = ids(1,'prs#')
    active, seen, uncertain = set(), False, False
    for proc in processes:
        if text(proc,'pbid') not in clients:
            continue
        seen = True
        running = scalar(proc,'piri')
        if running == 0:
            continue
        inputs = ids(proc,'pdv#','inpt') if running == 1 else []
        if not inputs:
            uncertain = True
        active.update(inputs)
    if uncertain or len(active)>1:
        route = 'ambiguous'
    elif active:
        route = roles.get(next(iter(active)), 'other')
    else:
        route = 'idle' if seen else 'no_client' if processes else 'unknown'
    receivers = [d for d,v in roles.items() if v == 'dongle']
    default = scalar(1,'dIn ')
    return dict(active=route, default=roles.get(default,'other' if default else 'unknown'),
                unique_receiver=len(receivers)==1 and names==receivers and 'usb' not in roles.values(),
                receiver_count=len(receivers), name_count=len(names))


def read(clients):
    state=inspect(lambda ids,text: measure(ids,text,clients))
    if not isinstance(state,dict):
        return dict(active='unknown',default='unknown',unique_receiver=False)
    return state
