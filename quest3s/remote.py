#!/usr/bin/python3
"""/opt/q3s/remote (q3s-remote.service): the desktop's picture to tools/q3s_remote.py on the PC, its mouse and keys back.

On the USB cable only. No password: whoever holds the cable has the root shell on the serial port anyway.
From the PC, lines: "f" = one more picture, "m x y", "b button down", "k keysym down".
To the PC: width and height of the desktop, then for every "f", as soon as something was drawn: length, JPEG of half that size.

/opt/q3s/remote 65 measures the desktop for 65 s instead: pictures per second, longest wait, CPU, GPU, battery and heat.
Its last picture is left in /run/q3s-fps.jpg. The warp to the panel writes its own numbers every 30 s, they are shown too.
"""
import ctypes
import glob
import mmap
import os
import select
import socket
import struct
import sys
import threading
import time
import zlib
from ctypes import byref, c_int, c_long, c_ulong, c_void_p

PICTURE = '/tmp/q3sfb/Xvfb_screen0'   # an XWD file: header, colours, then the pixels (BGRX)
SCALE = 2
QUALITY = 85         # 50 to 90 kB for a desktop; the cable carries 14 MB/s, the disk included
SHORTEST = 1 / 62    # seconds between two pictures


def library(name, **functions):
    """A C library with (result, *arguments) of the functions that take or give pointers."""
    lib = ctypes.CDLL(name)
    for function, (result, *arguments) in functions.items():
        getattr(lib, function).restype, getattr(lib, function).argtypes = result, arguments
    return lib


def due(last, now):
    """When the next picture may be taken: SHORTEST after the last one was due, but a break is not caught up on."""
    return max(last + SHORTEST, now - SHORTEST)


class Desktop:
    """The desktop as JPEG. pixman and libjpeg-turbo do the work, both with NEON."""
    def __init__(self):
        with open(PICTURE, 'r+b') as f:
            head = struct.unpack('>25I', f.read(100))
            self.start, self.width, self.height, self.pitch = head[0] + head[19] * 12, head[4], head[5], head[12]
            self.map = mmap.mmap(f.fileno(), 0)
        self.w, self.h = self.width // SCALE, self.height // SCALE
        self.pixman = library('libpixman-1.so.0',
                              pixman_image_create_bits=(c_void_p, c_int, c_int, c_int, c_void_p, c_int),
                              pixman_image_set_transform=(c_int, c_void_p, c_void_p),
                              pixman_image_set_filter=(c_int, c_void_p, c_int, c_void_p, c_int),
                              pixman_image_composite32=(None, c_int, c_void_p, c_void_p, c_void_p, *[c_int] * 8))
        self.jpeg = library('libturbojpeg.so.0',
                            tjInitCompress=(c_void_p,),
                            tjBufSize=(c_ulong, c_int, c_int, c_int),
                            tjCompress2=(c_int, c_void_p, c_void_p, c_int, c_int, c_int, c_int, c_void_p, c_void_p, c_int, c_int, c_int))
        self.small = ctypes.create_string_buffer(self.w * self.h * 4)
        self.out = ctypes.create_string_buffer(self.jpeg.tjBufSize(self.w, self.h, 1))
        self.encoder = self.jpeg.tjInitCompress()
        x8r8g8b8, bilinear, one = 0x20020888, 4, 1 << 16
        self.source = self.pixman.pixman_image_create_bits(x8r8g8b8, self.width, self.height,
                                                           ctypes.addressof(ctypes.c_char.from_buffer(self.map, self.start)), self.pitch)
        self.target = self.pixman.pixman_image_create_bits(x8r8g8b8, self.w, self.h, self.small, self.w * 4)
        self.pixman.pixman_image_set_transform(self.source, (c_int * 9)(SCALE * one, 0, 0, 0, SCALE * one, 0, 0, 0, one))
        self.pixman.pixman_image_set_filter(self.source, bilinear, None, 0)   # right between the pixels: the mean of 2 x 2

    def picture(self):
        src, bgrx, s422, fixed_buffer = 1, 3, 1, 1024
        self.pixman.pixman_image_composite32(src, self.source, None, self.target, 0, 0, 0, 0, 0, 0, self.w, self.h)
        out, size = c_void_p(ctypes.addressof(self.out)), c_ulong(len(self.out))
        if self.jpeg.tjCompress2(self.encoder, self.small, self.w, self.w * 4, self.h, bgrx, byref(out), byref(size), s422, QUALITY, fixed_buffer):
            raise OSError('no JPEG')
        return ctypes.string_at(self.out, size.value)

    def sample(self):
        """Every 8th row, to tell one picture from the next."""
        return b''.join(self.map[at:at + self.pitch] for at in range(self.start, self.start + self.height * self.pitch, 8 * self.pitch))


class Changes:
    """Says when something was drawn (X's DAMAGE extension), on a connection of its own."""
    def __init__(self, x):
        self.x, self.display = x, x.XOpenDisplay(None)
        if not self.display:
            raise OSError('no desktop')
        self.xd = library('libXdamage.so.1',
                          XDamageQueryExtension=(c_int, c_void_p, c_void_p, c_void_p),
                          XDamageCreate=(c_ulong, c_void_p, c_ulong, c_int),
                          XDamageSubtract=(None, c_void_p, c_ulong, c_ulong, c_ulong))
        self.xd.XDamageQueryExtension(self.display, byref(c_int()), byref(c_int()))
        not_empty = 3
        self.damage = self.xd.XDamageCreate(self.display, x.XDefaultRootWindow(self.display), not_empty)
        self.event = (c_long * 24)()

    def any(self, seconds):
        if not self.x.XPending(self.display):
            select.select([self.x.XConnectionNumber(self.display)], [], [], seconds)
        seen = False
        while self.x.XPending(self.display):
            self.x.XNextEvent(self.display, self.event)
            seen = True
        if seen:   # what is drawn from here on counts as new
            self.xd.XDamageSubtract(self.display, self.damage, 0, 0)
            self.x.XSync(self.display, 0)
        return seen


def pictures(link, x, desktop, wanted, state):
    """Beside the keys: a key's release that waits for a picture would make the key repeat."""
    changes, last = None, 0
    try:
        changes = Changes(x)
        while wanted.acquire() and not state['gone']:
            last = due(last, time.monotonic())
            time.sleep(max(0, last - time.monotonic()))
            while not (changes.any(0.05) or state['stale'] or state['gone']):
                pass
            state['stale'] = False
            picture = desktop.picture()
            link.sendall(struct.pack('>I', len(picture)) + picture)
    except OSError:   # the PC closed the window
        pass
    if changes:
        x.XCloseDisplay(changes.display)


def serve(link, x, xt, display):
    desktop = Desktop()
    link.sendall(struct.pack('>HH', desktop.width, desktop.height))
    wanted, state = threading.Semaphore(0), {'stale': True, 'gone': False}   # stale: X does not report a moved mouse pointer
    threading.Thread(target=pictures, args=(link, x, desktop, wanted, state), daemon=True).start()
    x.XAutoRepeatOff(display)   # the PC sends the repeats of a held key itself
    try:
        for line in link.makefile('r'):
            what, *n = line.split()
            if what == 'f':
                wanted.release()
            elif what == 'm':
                xt.XTestFakeMotionEvent(display, -1, int(n[0]), int(n[1]), 0)
                state['stale'] = True
            elif what == 'b':
                xt.XTestFakeButtonEvent(display, int(n[0]), int(n[1]), 0)
            elif what == 'k':
                name = 'comma' if n[0] == 'less' else n[0]   # X finds < on a key that US keyboards lack
                code = x.XKeysymToKeycode(display, x.XStringToKeysym(name.encode()))
                if code:
                    if n[1] == '1':
                        xt.XTestFakeKeyEvent(display, code, 0, 0)   # a repeat is a new press
                    xt.XTestFakeKeyEvent(display, code, int(n[1]), 0)
            x.XFlush(display)
    finally:
        state['gone'] = True
        wanted.release()


def summary(times):
    """Pictures per second, the same over the longest 1 % of the waits, and the longest wait in ms."""
    waits = sorted(b - a for a, b in zip(times, times[1:]))
    if not waits:
        return 0, 0, 0
    worst = waits[-max(1, len(waits) // 100):]
    return len(waits) / sum(waits), len(worst) / sum(worst), waits[-1] * 1000


def cpu_times():
    """Seconds of CPU so far: of all processes together (idle left out) and by process."""
    tick, each = os.sysconf('SC_CLK_TCK'), {}
    for path in glob.glob('/proc/[0-9]*/stat'):
        try:
            with open(path) as f:
                pid, rest = f.read().split(' (', 1)
        except OSError:   # it ended
            continue
        name, fields = rest.rsplit(') ', 1)
        each[pid, name] = sum(map(int, fields.split()[11:13])) / tick
    with open('/proc/stat') as f:
        user, nice, system, _, _, irq, softirq = map(int, f.readline().split()[1:8])
    return (user + nice + system + irq + softirq) / tick, each


def number(path):
    try:
        with open(path) as f:
            return int(f.read().split()[0])
    except (OSError, ValueError, IndexError):   # some sensors sleep
        return 0


def measure(x, seconds):
    desktop, changes, log = Desktop(), Changes(x), '/tmp/q3s-gpuwarp.log'
    logged = os.path.getsize(log) if os.path.exists(log) else 0
    drawn, different, before, sensors = [], [], None, []

    def feel():   # beside the pictures: reading all the sensors takes up to 0.2 s
        while True:
            sensors.append((number('/sys/class/kgsl/kgsl-3d0/gpu_busy_percentage'), number('/sys/class/kgsl/kgsl-3d0/gpuclk') / 1e6,
                            number('/sys/class/power_supply/battery/current_now') / 1e6,
                            max(map(number, glob.glob('/sys/class/thermal/thermal_zone*/temp')), default=0) / 1000))
            time.sleep(1)
    threading.Thread(target=feel, daemon=True).start()
    cpu, each = cpu_times()
    begin = time.monotonic()
    while time.monotonic() < begin + seconds:
        if changes.any(0.05):
            drawn.append(time.monotonic())
            this = zlib.crc32(desktop.sample())
            if this != before:
                different.append(drawn[-1])
            before = this
            time.sleep(0.004)   # what one program draws in several parts is one picture
    took = time.monotonic() - begin
    cpu_after, each_after = cpu_times()
    print('desktop: %d pictures in %.0f s' % (len(drawn), took))
    for what, times in ('drawn', drawn), ('different from the one before', different):
        print('  %s: %.1f a second, slowest 1 %%: %.1f a second, longest wait %.0f ms' % (what, *summary(times)))
    print('GPU %.0f %% busy at %.0f MHz, battery %.2f A, hottest part %.0f C' % tuple(sum(v) / len(v) for v in zip(*sensors)))
    print('CPU %.2f of %d cores:' % ((cpu_after - cpu) / took, os.cpu_count()),
          ', '.join('%s %.0f %%' % (key[1], 100 * used / took) for used, key in
                    sorted(((v - each.get(key, 0), key) for key, v in each_after.items()), reverse=True)[:9]))
    if os.path.exists(log):
        with open(log) as f:
            f.seek(logged)
            print('panel:', *[line.strip() for line in f if 'frames in' in line], sep='\n  ')
    with open('/run/q3s-fps.jpg', 'wb') as f:
        f.write(desktop.picture())
    print('picture:', 'EMPTY' if len(set(desktop.sample())) < 9 else 'has content', '- /run/q3s-fps.jpg')


OPEN = '/run/q3s-pcwindow'


def notice_when_gone(link):
    link.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    for option, value in (socket.TCP_KEEPIDLE, 3), (socket.TCP_KEEPINTVL, 1), (socket.TCP_KEEPCNT, 5), (socket.TCP_USER_TIMEOUT, 8000):
        link.setsockopt(socket.IPPROTO_TCP, option, value)


def main():
    x = library('libX11.so.6', XOpenDisplay=(c_void_p, c_void_p), XCloseDisplay=(c_int, c_void_p), XStringToKeysym=(c_ulong, ctypes.c_char_p),
                XKeysymToKeycode=(ctypes.c_ubyte, c_void_p, c_ulong), XFlush=(c_int, c_void_p), XSync=(c_int, c_void_p, c_int),
                XAutoRepeatOff=(c_int, c_void_p), XPending=(c_int, c_void_p), XConnectionNumber=(c_int, c_void_p),
                XDefaultRootWindow=(c_ulong, c_void_p), XNextEvent=(c_int, c_void_p, c_void_p))
    xt = library('libXtst.so.6', XTestFakeMotionEvent=(c_int, c_void_p, c_int, c_int, c_int, c_ulong),
                 XTestFakeButtonEvent=(c_int, c_void_p, ctypes.c_uint, c_int, c_ulong),
                 XTestFakeKeyEvent=(c_int, c_void_p, ctypes.c_uint, c_int, c_ulong))
    if len(sys.argv) > 1:
        return measure(x, float(sys.argv[1]))
    if os.path.exists(OPEN):   # from a run that crashed
        os.unlink(OPEN)
    door = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    door.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b'usb0')
    door.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    door.bind(('::', 10812))   # 10811 was the older window, which knows no JPEG
    door.listen(1)
    while True:
        link, _ = door.accept()
        link.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        notice_when_gone(link)
        display = x.XOpenDisplay(None)
        with link:
            if not display:   # the desktop is not up yet; the PC tries again
                time.sleep(1)
                continue
            open(OPEN, 'w').close()   # q3sgpuwarp: gamescope has to draw into Xvfb now
            try:
                serve(link, x, xt, display)
            except (OSError, ValueError):   # the PC closed the window
                pass
            os.unlink(OPEN)
        x.XCloseDisplay(display)


if __name__ == '__main__':
    main()
