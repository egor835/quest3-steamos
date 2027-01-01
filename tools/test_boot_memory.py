#!/usr/bin/env python3
"""Checks the memory and boot-time changes of desk-440 on a PC, with the real text out of src/init/init:
  q2kmsd      only the scanout buffers of whoever has the panel stay, never frees one that may still be shown, log is bounded;
              the loading picture (desk-457) stays until SteamVR's first picture, or gives way to the desktop
  q2gpuwarp   lets go of every imported desktop buffer when SteamVR takes the panel
  init        unpacks the module archives once per image, and again when anything is missing or different (needs sh)
Nothing is deleted: rm, tar and sync are only written down."""
import contextlib, ctypes, io, os, shutil, struct, subprocess, sys, tempfile, types
from pathlib import Path
INIT = (Path(__file__).resolve().parent.parent / 'image/src/init/init').read_text(encoding='utf-8')
heredoc = lambda tag: INIT.split("<<'%s'\n" % tag, 1)[1].split('\n%s\n' % tag, 1)[0] + '\n'


def cut(s, a, b):
    assert s.count(a) == 1, (s.count(a), a)
    i = s.index(a); return s[i:s.index(b, i)]


def kms(loading=False):
    src = heredoc('Q2KMS_EOF')
    turn = cut(src, '            rl = [srv,', '        except Exception as e:\n            import traceback\n            P(\'kmsd: loop')
    body = (cut(src, '    def mkfb(w, h):', '    # nothing may write the splash') + '    if load: h, _, _, b = mkfb(W, H); load = [h, b, -1]; atomic(fd, {0: [(\'FB_ID\', b)]}, 0)\n'
            + cut(src, '    def pair_req(', '    scale_pair = None\n') + '    scale_pair = (4, 5)\n'
            + cut(src, '    vbufs = {}', "    vsp = '/run") + cut(src, "    vcl = None; vbuf = b''; pending", '    blanked = False   # q2sleep'))
    live, fbs, fds, shown, fail = set(), {}, set(), set(), {'prime': 0, 'atomic': False}
    calls, there, clock, ready = [], set(), [0], [[], b'']
    ids = iter(range(100, 10**6))

    def ioctl(fd, req, buf):
        nr = req & 0xff; b = bytearray(buf)
        if nr == 0xB2: h = next(ids); live.add(h); struct.pack_into('<IIQ', b, 16, h, 7680, 1 << 24)
        elif nr == 0xB8: f = next(ids); fbs[f] = struct.unpack_from('<I', b, 20)[0]; struct.pack_into('<I', b, 0, f)
        elif nr == 0x2D:
            if fail['prime'] == 1: fail['prime'] = 0; raise OSError(12, 'no memory')
            fail['prime'] -= fail['prime'] > 0
            f = next(ids); fds.add(f); struct.pack_into('<i', b, 8, f)
        elif nr == 0xAF:
            f, = struct.unpack('<I', b); assert f not in shown, 'freed a buffer that is on the panel'; del fbs[f]
        elif nr == 0xB4: live.remove(struct.unpack('<I', b)[0])
        else: raise AssertionError(hex(nr))
        return bytes(b)

    def atomic(fd, req, flags):
        if flags & 0x100: return
        if fail['atomic'] and flags == 0: raise OSError(16, 'busy')
        shown.clear(); shown.update(v for props in req.values() for p, v in props if p == 'FB_ID' and v)

    class Client:
        def __init__(s, line): s.line, s.sent = line, b''
        def recv(s, n): c, s.line = s.line[:n], s.line[n:]; return c
        def sendall(s, b): s.sent += b
        def settimeout(s, t): pass
        def close(s): pass
    props = {k: (k,) for k in ('FB_ID', 'CRTC_ID', 'SRC_X', 'SRC_Y', 'SRC_W', 'SRC_H', 'CRTC_X', 'CRTC_Y', 'CRTC_W', 'CRTC_H')}
    fbs[99] = 0   # the desktop's own full-size buffer, there from the start
    ns = dict(struct=struct, time=types.SimpleNamespace(time=lambda: 0, monotonic=lambda: clock[0]), fd=0, fmt=0, srv=1, vsrv=2, csrv=3, crtc=1, W=1920, H=3664, VRN=4, fb=99, split=(2, 3), P=lambda *a: None, save=lambda *a: None, desk_blit=lambda *a, **k: None,
              pls={i: {'props': props} for i in range(2, 6)}, ioctl=ioctl, atomic=atomic, IOWR=lambda nr, sz: nr,
              os=types.SimpleNamespace(close=fds.remove, read=lambda *a: ready[1], path=types.SimpleNamespace(exists=there.__contains__)),
              select=types.SimpleNamespace(select=lambda *a: (ready[0], [], [])), subprocess=types.SimpleNamespace(DEVNULL=0, run=lambda a, **k: calls.append(a[-1])),
              socket=types.SimpleNamespace(timeout=TimeoutError, send_fds=lambda c, m, f: c.sendall(m[0])))
    exec(compile('def make(load):\n    blanked = False; hz_req = None\n' + body + '    def turn():\n        nonlocal vcl, vbuf, pending, queued, onscreen, nflip, nskip, tstat, scan, hz_req\n        if 1:\n' + turn
                 + cut(src, '    def blank_panel():', '    while True:   # never exit') + '    return vr_connect, vr_end, flip, (lambda: vbufs), (lambda: vr), turn, (lambda: vcl), blank_panel, unblank_panel\n', 'q2kms', 'exec'), ns)
    connect, end, flip, vbufs, vr, turn, vcl, sleep, wake = ns['make'](loading)

    def step(line=b'', done=False):      # one turn of q2kmsd's loop: a message from whoever is connected, or the flip is done
        ready[:] = [([vcl()] if line else []) + ([0] if done else []), struct.pack('<II8sIII', 2, 32, b'', 0, 0, 0) + bytes(4)]
        if line: vcl().line = line
        turn()
    def arrive(c):
        ns['vsrv'] = types.SimpleNamespace(accept=lambda: (c, None)); ready[:] = [[ns['vsrv']], b'']; turn()
    return types.SimpleNamespace(**{k: v for k, v in locals().items() if k in 'Client connect arrive end flip vbufs vr step sleep wake live fbs fds shown fail calls there clock ns'.split()})


def loading():
    for size in (b'1440 2748', b'1920 3664'):
        k = kms(True); lb, = k.shown; d = k.Client(b'SIZE 1920 3664 DESKTOP\n'); k.connect(d); k.step(b'F 0\n'); k.step(b'F 1\n')
        assert k.shown == {lb} and d.sent.endswith(b'S 0\n')                                # the desktop waits behind it, with its newest picture
        k.connect(k.Client(b'SIZE %s\n' % size)); k.step(); assert k.shown == {lb} and len(k.live) == 5  # SteamVR connected: still there
        k.step(b'F 2\n'); k.step(); new = {k.vr()['fbs'][2]}; assert k.shown == new and lb in k.fbs and not k.calls    # its first picture is on the way
        k.step(done=True); k.step(); assert k.calls == ['q2logo'] and lb not in k.fbs and k.shown == new and len(k.live) == 4
        k.end('test'); assert k.shown == {99}
    for why in ('time', 'asked', 'nothing drawn', 'refused'):
        k = kms(True); lb, = k.shown; k.connect(k.Client(b'SIZE 1920 3664 DESKTOP\n')); k.step(b'F 3\n'); want = {k.vr()['fbs'][3]}; k.clock[0] = 179
        if why == 'asked': k.there.add('/run/q2loaded')
        elif why != 'time':
            k.clock[0] = 5; k.connect(k.Client(b'SIZE 1440 2748\n' if why[0] == 'n' else b'SIZE 1 1\n')); k.clock[0] = 24; want = {99} if why[0] == 'n' else want
        if why != 'asked': k.step(); assert k.shown == {lb}; k.clock[0] += 3
        k.fail['atomic'] = True; k.step(); assert k.shown == {lb} and lb in k.fbs and not k.calls; k.fail['atomic'] = False; k.clock[0] += 6   # refused once
        k.step(); assert k.shown == want and lb not in k.fbs and k.calls == ['q2logo'], (why, k.shown, want, k.calls)
    k = kms(True); k.there.add('/run/q2loaded'); k.step(); k.step(); assert k.shown == {99} and k.calls == ['q2logo'] and not k.live   # nobody connected
    k = kms(True); k.shown.clear(); k.sleep(); k.step(); assert not k.shown and k.calls == ['q2logo'] and not k.live     # asleep: all planes stay off
    print("ok: the loading picture stays until SteamVR's first picture; the desktop comes when that takes too long or is not wanted")


def kmsd():
    src = heredoc('Q2KMS_EOF'); k = kms(); Client, connect, end, flip, vbufs, vr = k.Client, k.connect, k.end, k.flip, k.vbufs, k.vr; live, fbs, fds, shown, fail, ns = k.live, k.fbs, k.fds, k.shown, k.fail, k.ns

    def join(line, n):
        c = Client(line); connect(c); assert c.sent.startswith(b'VRBUF'), c.sent
        assert flip(0) and shown == {vr()['fbs'][0]}
        assert len(live) == len(fds) == len(fbs) - 1 == n, (len(live), len(fds), len(fbs), n)
    for _ in range(5):                                     # desktop, VR, another VR size, desktop again ...
        join(b'SIZE 1920 3664 DESKTOP\n', 4); join(b'SIZE 1440 2748\n', 4); join(b'SIZE 1600 3052\n', 4); end('test')
    assert shown == {99}
    fail['prime'] = 3; c = Client(b'SIZE 1200 2000\n'); connect(c)   # out of memory at the third buffer
    assert c.sent == b'NOVR\n' and len(live) == len(fds) == 4 and list(vbufs()) == [(1600, 3052)]
    join(b'SIZE 1600 3052\n', 4)
    fail['atomic'] = True; old = set(shown); end('test')   # the way back to the desktop buffer fails: panel still shows VR's
    assert shown == old
    c = Client(b'SIZE 1440 2748\n'); connect(c); assert len(live) == 8 and old <= set(fbs)
    assert flip(0); fail['atomic'] = False; end('test'); join(b'SIZE 1920 3664 DESKTOP\n', 4)   # and all freed later
    assert ns['make'] and not shown - set(fbs)

    log = dict(sys=types.SimpleNamespace(argv=['q2kms']))
    exec(cut(src, 'OUT = []', 'LOGF = '), log)
    with contextlib.redirect_stdout(io.StringIO()):
        for i in range(50000): log['P'](i)
    assert len(log['OUT']) <= 4000 and log['OUT'][0] == 0 and log['OUT'][-1] == 49999
    print('ok: q2kmsd keeps one set of display buffers, and never frees one that is shown')


def asleep():
    k = kms(); d = k.Client(b'SIZE 1920 3664 DESKTOP\n'); k.arrive(d); k.step(b'F 0\n'); k.step(done=True)
    assert k.sleep() == 'OK blanked' and not k.shown
    c = k.Client(b'SIZE 1440 2748\n'); k.arrive(c); assert c.sent.startswith(b'VRBUF'), c.sent
    k.step(b'F 1\n'); assert c.sent.endswith(b'S 1\n') and not k.shown
    assert k.wake() == 'OK unblanked' and k.shown == {99}
    k.step(b'F 2\n'); assert k.shown == {k.vr()['fbs'][2]}
    k.step(done=True); assert b'D 2 ' in c.sent
    k.sleep(); k.end('test'); assert not k.shown and k.wake() == 'OK unblanked' and k.shown == {99}
    print('ok: SteamVR that starts while the screens are asleep has its picture after waking')


def gpuwarp():
    live, ids, bad = set(), iter(range(1, 10**6)), []

    def gen(kind):
        def f(n, p): p._obj.value = next(ids); live.add((kind, p._obj.value))
        return f
    drop = lambda kind: lambda n, p: live.remove((kind, p._obj.value))

    def ecimg(*a): v = next(ids); live.add(('img', v)); return v
    ns = dict(C=ctypes, struct=struct, PW=1920, PH=3664, TEX2D=0xDE1, FB=0x8D40, KFB=[], KN=0, KST=[], edpy=0, ecimg=ecimg, edimg=lambda d, i: live.remove(('img', i)),
              tgt=lambda *a: None, os=types.SimpleNamespace(close=lambda f: live.remove(('fd', f))), glGetError=lambda: 0, glFinish=lambda: None,
              glGenTextures=gen('tex'), glGenFramebuffers=gen('fbo'), glDeleteTextures=drop('tex'), glDeleteFramebuffers=drop('fbo'),
              glCheckFramebufferStatus=lambda t: bad.pop() if bad else 0x8CD5,
              **{n: (lambda *a: None) for n in ('glBindTexture', 'glTexParameteri', 'glBindFramebuffer', 'glFramebufferTexture2D')})
    exec(cut(heredoc('Q2GW_EOF'), 'KIMG = []', 'def kms_giveup'), ns)
    for _ in range(3):
        live.update(('fd', f) for f in range(4)); ns['kms_import'](range(4), 7680)
        assert ns['KN'] == len(ns['KFB']) == 4 and len(live) == 12, live      # 4 x texture, framebuffer, image; no fds
        ns['kms_drop'](); assert not live and not ns['KFB'], live
    live.update(('fd', f) for f in range(4)); bad.append(0)
    try: ns['kms_import'](range(4), 7680); raise SystemExit('a broken framebuffer was accepted')
    except RuntimeError: assert not any(k == 'fd' for k, _ in live)           # the caller restarts the program
    print('ok: q2gpuwarp lets go of the desktop buffers')


def unpack():
    part = cut(INIT, '  UNP=$NR/var/lib/q2/unpacked', "  # Wi-Fi: let Steam (user steamos").replace('/usr/share/', '$SHARE/')
    with tempfile.TemporaryDirectory() as td:
        t = Path(td); share, root = t / 'share', t / 'root'; share.mkdir(); root.mkdir()
        kv = subprocess.run(['uname', '-r'], capture_output=True, text=True).stdout.strip()
        (share / 'q2modules.tar.gz').write_bytes(b'modules 1'); (share / 'q2audio.tar.gz').write_bytes(b'audio 1')

        def boot(tar_works=True):
            script = ('NR=%s SHARE=%s\nlog() { :; }\nsync() { echo sync; }\nrm() { echo "rm $*"; }\ntar() { echo "tar $*"; %s; }\n'
                      % (root.as_posix(), share.as_posix(), 'true' if tar_works else 'false') + part)
            r = subprocess.run(['sh', '-c', script], capture_output=True, text=True); assert not r.stderr, r.stderr
            return r.stdout.replace(root.as_posix(), 'ROOT').replace(share.as_posix(), 'SHARE')
        mods, audio = 'tar -xzf SHARE/q2modules.tar.gz', 'tar -xzf SHARE/q2audio.tar.gz'
        out = boot(tar_works=False); assert mods in out and audio in out
        out = boot(); assert mods in out and audio in out, 'a failed unpacking must be repeated'
        (root / 'usr/lib/modules' / kv).mkdir(parents=True)
        assert boot() == '', 'the same image again: nothing to do'
        (share / 'q2audio.tar.gz').write_bytes(b'audio 2')
        out = boot(); assert audio in out and mods not in out and 'extra/dsp' in out; assert boot() == ''
        (share / 'q2modules.tar.gz').write_bytes(b'modules 2')
        out = boot(); assert mods in out and 'rm -f ROOT/var/lib/q2/unpacked/modules ROOT/var/lib/q2/unpacked/audio' in out   # = audio again too
        (root / 'usr/lib/modules' / kv).rename(t / 'gone')         # another SteamOS, without this kernel's modules
        assert mods in boot()
        (share / 'q2audio.tar.gz').unlink(); assert 'extra/dsp' in boot(), 'an image without audio modules removes the old ones'
    print('ok: module archives are unpacked once per image')


kmsd(); loading(); asleep(); gpuwarp()
if shutil.which('sh') and os.name != 'nt': unpack()
else: print('skipped: module archives (needs Linux)')
