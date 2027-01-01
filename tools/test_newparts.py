#!/usr/bin/env python3
"""desk-455: what is new in the image, with make-believe hardware: q2update, the bundle and SteamVR's settings page (everywhere);
the driver's side of that page and vibration (Linux with clang)."""
import contextlib, gzip, importlib.util, io, json, os, re, shutil, struct, subprocess, sys, tarfile, tempfile, time, zipfile
from pathlib import Path
R = Path(__file__).resolve().parent.parent; init = (R / 'image/src/init/init').read_text(encoding='utf-8')
def load(f):
    s = importlib.util.spec_from_file_location(Path(f).stem, f); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
tmp = tempfile.TemporaryDirectory(); T = Path(tmp.name)
def put(p, b): p = T / p; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b if isinstance(b, bytes) else b.encode()); return p

# --- the bundle: the same bytes every time; every program a service starts is in it
B = load(R / 'tools/q2apps_bundle.py'); b = B.bundle(); assert b == B.bundle(); names = {}
with tarfile.open(fileobj=io.BytesIO(b)) as t:
    for m in t: names[m.name] = t.extractfile(m).read() if m.isfile() else b''
units = [u for u in re.search(r'for u in (q2-panel.*?); do', init)[1].split()]
for u in units:
    for f in re.findall(r'/usr/lib/(q2apps/\S+)', names['q2apps/' + u].decode().replace('/opt/q2apps', '/usr/lib/q2apps')): assert f in names, (u, f)
assert {'q2apps/q2haptics', 'q2apps/q2haptics-run.sh', 'q2apps/q2update.py', 'q2apps/libq2tex.so'} <= set(names)
print('ok: the bundle has everything its services start')

# --- q2update
def image(kernel=b'K' * 5000, cmd=b'q2_rootdev=userdata', body=b'one', rd=None):
    r = rd or gzip.compress(b'070701 init switch_root usr/share/q2vr/q2apps.tar.gz ' + body + b' TRAILER!!!'); pad = lambda x: x + b'\0' * (-len(x) % 4096)
    h = bytearray(4096); h[:8] = b'ANDROID!'; struct.pack_into('<6I', h, 8, len(kernel), 0, len(r), 0, 0, 0); struct.pack_into('<II', h, 36, 4096, 2); h[64:64 + len(cmd)] = cmd
    struct.pack_into('<I', h, 1648, 100); return bytes(h) + pad(kernel) + pad(r) + pad(b'D' * 100)
old, new = image(), image(body=b'two'); SIZE = 1 << 16; part = put('dev/sda9', old.ljust(SIZE, b'\xee')); other = put('dev/sda8', b'B' * 4096)
put('sys/class/block/sda9/uevent', 'DEVNAME=sda9\nPARTNAME=boot_a\n'); put('sys/class/block/sda9/size', str(SIZE // 512)); put('sys/class/block/sda8/uevent', 'DEVNAME=sda8\nPARTNAME=boot_b\n')
put('sys/class/power_supply/bq27z561-0/capacity', '80\n'); (T / 'lib').mkdir(); os.environ.update(Q2_SYS=str(T / 'sys'), Q2_DEV=str(T / 'dev'), Q2_LIB=str(T / 'lib'))
U = load(R / 'image/src/prof/q2update.py'); os.sync = getattr(os, 'sync', lambda: 0)
for n in ('posix_fadvise', 'POSIX_FADV_DONTNEED'): hasattr(os, n) or setattr(os, n, lambda *a: 0)          # Windows
if not hasattr(U.signal, 'SIGHUP'): U.signal.SIGHUP = U.signal.SIGTERM
os.geteuid = getattr(os, 'geteuid', lambda: 0)
def up(*a):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try: U.main([str(x) for x in a]); return 0, out.getvalue()
        except SystemExit as e: return 1, str(e)
        except (ValueError, OSError) as e: return 1, 'Nothing was changed: %s' % e
def same(want): assert part.read_bytes() == want.ljust(SIZE, b'\xee') if len(want) == len(old) else part.read_bytes().startswith(want); assert other.read_bytes() == b'B' * 4096
for f, why in ((image(kernel=b'X' * 5000), 'another kernel'), (image(cmd=b'q2_ram=1'), 'another way'), (new[:9000], 'not complete'), (b'hello', 'not a boot image'),
               (image(rd=gzip.compress(b'TRAILER!!!')), 'SteamOS'), (new[:12288] + bytes([new[12288] ^ 1]) + new[12289:], 'damaged'), (new[:12310] + bytes([new[12310] ^ 255]) + new[12311:], 'damaged')):
    r = up(put('a.img', f)); assert r[0] and why in r[1], (why, r); same(old)
put('sys/class/power_supply/bq27z561-0/capacity', '12\n'); r = up(put('n.img', new)); assert r[0] and 'charge' in r[1]; same(old)
put('sys/class/power_supply/usb/online', '1\n'); assert up('undo') == (1, 'There is no earlier image yet.')
z = T / 'boot-images.zip'
with zipfile.ZipFile(z, 'w') as f: f.writestr('q1.img', image(cmd=b'x')); f.writestr('main_210_boot_steamos.img', new); f.writestr('SHA256SUMS', 'x')
r = up(z); assert r[0] == 0 and 'main_210' in r[1], r; same(new); assert (T / 'lib/boot_a.before').read_bytes() == old
assert up(z)[1].startswith('This image is already'); assert up('undo')[0] == 0; same(old)
real = U.write; calls = []
def bad(d, x): calls.append(1); real(d, x if len(calls) > 1 else x[:-1] + b'?'); return len(calls) > 1
U.write = bad; r = up(T / 'n.img'); assert r[0] and 'old image is back' in r[1] and len(calls) == 2, r; same(old); U.write = real
for n in (U.signal.SIGINT, U.signal.SIGTERM, U.signal.SIGHUP): U.signal.signal(n, U.signal.SIG_DFL)   # q2update ignores them while it writes
print('ok: q2update takes only a fitting image, writes only boot_a, and goes back')

# --- SteamVR's settings page
body = re.search(r"<<'Q2PAGE_EOF'.*?\n(.*?)\nQ2PAGE_EOF\n", init, re.S)[1]; res = T / 'res'; first = [{'title': 'General', 'controller': 'x'}, {'title': 'Video'}]
f = put('res/settingsschema.vrsettings', b'\xef\xbb\xbf' + json.dumps(first).encode())
for rates in ('60 72 90', '60 72 90', '60 72 90 120'):
    r = subprocess.run([sys.executable, '-c', body, str(res)], env=dict(os.environ, Q2VR_RATES=rates), capture_output=True, text=True); assert not r.returncode, r.stderr
    p = json.loads(f.read_text(encoding='utf-8')); assert [x['title'] for x in p] == ['General', 'Quest 2', 'Video']
    assert [o['value'] for o in p[1]['values'][0]['options']] == [int(x) for x in rates.split()] and ('no 120 Hz' in p[1]['values'][0]['text']) == ('120' not in rates)
assert json.loads(Path(str(f) + '.q2orig').read_text(encoding='utf-8-sig')) == first
keys = {v['name'].rsplit('/', 1)[1] for v in p[1]['values']}; given = json.loads(re.search(r'\{ "driver_q2hmd": .*? \} \}', init)[0])['driver_q2hmd']
assert keys | {'enable'} == set(given) and given['refreshRate'] == 72 and given['menuStyle'] == 'steam'         # every choice has a default
print("ok: the page in SteamVR's settings")
if not shutil.which('clang'): print('no clang here: the driver and vibration were not tested'); sys.exit(0)

# --- the driver's side of it
def cc(out, *a): subprocess.run(['clang' if '-x' not in a else 'clang++', '-w', '-o', str(T / out), *map(str, a)], check=True, cwd=R)
put('empty.c', 'int main(void) { return 0; }'); san = ['-fsanitize=address,undefined']      # finds memory errors, where clang has the library for it
if subprocess.run(['clang', *san, '-o', T / 'empty', T / 'empty.c'], capture_output=True).returncode: san = []
cc('drv', '-O1', '-g', *san, '-fno-exceptions', '-fno-rtti', '-std=c++17', '-isystem', 'image/src/hmd/stub', '-Iimage/src/hmd', '-x', 'c++', 'tools/test_newparts.cpp')
put('sys/class/power_supply/battery/temp', '361\n'); put('sys/class/power_supply/battery/status', 'Charging\n'); put('sys/class/power_supply/bq27z561-0/capacity', '83\n'); (T / 'run/user/1000').mkdir(parents=True); (T / 'dev/shm').mkdir()
os.mkfifo(T / 'dev/shm/q2haptic'); pipe = os.open(T / 'dev/shm/q2haptic', os.O_RDWR | os.O_NONBLOCK)
r = subprocess.run([T / 'drv'], env=dict(os.environ, T=str(T), Q2VR_HZ='72', ASAN_OPTIONS='detect_leaks=0'), capture_output=True, text=True); assert not r.returncode, r.stdout + r.stderr
got = {k: v.strip().splitlines() for k, v in re.findall(r'== (.*)\n((?:(?!==).*\n)*)', r.stdout)}
assert 'set status Battery 83 %, charging, 36 °C, running at 72 Hz' in got['start'] and 'asked' not in got['start'], got['start']
assert got['90 Hz'] == ['asked'] and got['quest'] == ['asked'] and got['restart'] == ['set restartNow 0', 'asked'] and not got['quiet'], got
assert (T / 'run/user/1000/q2-set').read_text() == 'restart now\n'
for k, half, size in (('area', 1.5, 3), ('area off', 10, 1)):
    text, uni = got[k]; assert text.startswith('prop 2095 ') and uni.startswith('prop 2004 '), got[k]
    j = json.loads(text[10:])['universes'][0]; assert j['universeID'] == uni[10:] and j['play_area'] == [size, size] and len(j['collision_bounds']) == 4
    xz = {(p[0], p[2]) for w in j['collision_bounds'] for p in w}; assert xz == {(a, c) for a in (-half, half) for c in (-half, half)}, xz
    assert all(w[2][0] == n[0][0] and w[2][2] == n[0][2] for w, n in zip(j['collision_bounds'], j['collision_bounds'][1:] + j['collision_bounds'][:1]))   # closed
now = int(got['now'][0][4:]); m = os.read(pipe, 999); assert len(m) == 32; (h1, a1, u1), (h2, a2, u2) = struct.iter_unpack('<ifq', m)
assert (h1, a1, h2, a2) == (1, 1, 0, .5) and 0 < u1 - now + 5e8 < 5.3e8 and 1.5e9 < u2 - now <= 2e9, (u1 - now, u2 - now)
print("ok: the driver passes the page's choices on, draws the walls, tells the battery, sends vibration")

# --- vibration: Meta's library replaced by one that writes down what it is told
put('fake.c', r'''#include <string.h>
int dprintf(int, const char *, ...); long time(long *);
static int set(void *o, unsigned long id, float a) { dprintf(1, "%lx %.2f\n", id, a); return 1; }
static void *vt[1] = { set }, *obj[1] = { vt }; static void *create(long v) { return obj; } static void none(void) {}
void *dlopen(const char *n, int f) { return (void *)1; } char *dlerror(void) { return ""; }
void *dlsym(void *h, const char *n) { return !strncmp(n, "AB", 2) ? (void *)none : !strcmp(n, "createHapticsFbs") ? (void *)create : 0; }''')
cc('hap', '-Dq2main=main', 'image/src/island/haptics.c', T / 'fake.c')
p = subprocess.Popen([T / 'hap', 'ab12', '0'], stdin=subprocess.PIPE, stdout=subprocess.PIPE); t = time.monotonic_ns()
p.stdin.write(struct.pack('<ifq', 0, .5, t + 300_000_000) + struct.pack('<ifq', 1, 1, t + 300_000_000)); p.stdin.flush(); time.sleep(.6); p.stdin.close(); out = p.stdout.read().decode().splitlines()
sent = [x for x in out if x.startswith('ab12')]; assert sent[-1] == 'ab12 0.00' and 4 <= sent.count('ab12 0.50') <= 10 and not any(x.startswith('0 ') for x in out), out
# its keeper: starts it for the tracker with the controllers' ids, starts it again for a new tracker, ends with a signal
bin_ = T / 'bin'; bin_.mkdir(); put('bin/nsenter', '#!/bin/sh\nshift 3; [ "$1" = cp ] && exit 0; [ "$1" = /usr/bin/env ] && shift 2; while case "$1" in *=*) ;; *) false;; esac; do echo "env $1"; shift; done; echo "run $4 $5"; exec sleep 60\n').chmod(0o755)
for n in ('501', '502'): put('proc/%s/comm' % n, 'binder:%s_7\n' % n); put('proc/%s/cmdline' % n, b'/odm/bin/trackingservice\0'); put('proc/%s/environ' % n, b'A=1\0LD_LIBRARY_PATH=/x:/q2/tracklib:/y\0')
put('run2/tracking.pid', '501'); put('ids', 'left 1A2b:SER:1\nright 77:S:1\n'); (T / 'shm').mkdir()
with open(T / 'keep.txt', 'w') as log:
    p = subprocess.Popen(['sh', R / 'image/src/island/q2haptics-run.sh'], stdout=log, stderr=log, env=dict(os.environ, PATH='%s:%s' % (bin_, os.environ['PATH']), Q2SHM=str(T / 'shm'), Q2RUN=str(T / 'run2'), Q2IDS=str(T / 'ids'), Q2PROC=str(T / 'proc'), Q2WAIT='0.2'))
    time.sleep(1); shutil.rmtree(T / 'proc/501'); put('run2/tracking.pid', '502'); time.sleep(3.5); p.terminate(); assert p.wait(5) == 0
t = (T / 'keep.txt').read_text(); assert t.count('run 1A2b 77') == 2 and 'tracker 501' in t and 'tracker 502' in t and 'env LD_LIBRARY_PATH=/x\n' in t, t
print('ok: vibration ends in time and follows the tracker')
