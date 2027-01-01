#!/usr/bin/env python3
"""Offline mocked tests for q2-vr.service pose wait and pose_wait.py (no headset, no real /dev/shm)."""
import ast
import importlib.util
import io
import os
import struct
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
HELPER = ROOT / 'tools/q2apps/pose_wait.py'
DROPIN = ROOT / 'tools/q2apps/q2-vr-pose-wait.conf'

spec = importlib.util.spec_from_file_location('pose_wait', HELPER)
pw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pw)
sys.dont_write_bytecode = True


def pose_bytes(counter=1, ts=10.0, magic=pw.MAGIC_META, seq=2, size=4096, qw=1.0, px=0.0):
    b = bytearray(size)
    if size >= 4:
        struct.pack_into('<I', b, 0, seq)
    if size >= 8 + 32:
        struct.pack_into('<d', b, 8, qw)
    if size >= 72 + 8:
        struct.pack_into('<d', b, 72, px)
    if size >= 108:
        struct.pack_into('<I', b, 96, magic)
        struct.pack_into('<I', b, 100, counter)
        struct.pack_into('<d', b, 104, ts)
    return bytes(b)


def write_pose(path, counter=1, ts=10.0, **kw):
    Path(path).write_bytes(pose_bytes(counter=counter, ts=ts, **kw))


class Clock:
    def __init__(self, t=0.0):
        self.t = float(t)
        self.sleeps = []

    def now(self):
        return self.t

    def sleep(self, d):
        self.sleeps.append((self.t, d))
        self.t += d


def logs_collect():
    out = []
    return out, out.append


# ---- layout and real seqlock reader ----
assert (pw.OFF_SEQ, pw.OFF_MAGIC, pw.OFF_COUNTER, pw.OFF_TIME, pw.MIN_SIZE) == (0, 96, 100, 104, 128)
assert pw.MAGIC_META == struct.unpack('<I', b'META')[0]
mp = ROOT / 'image/src/island/metapose.c'
dp = ROOT / 'image/src/hmd/driver_q2hmd.cpp'
if mp.exists() and dp.exists():
    msrc, dsrc = mp.read_text(encoding='utf-8'), dp.read_text(encoding='utf-8')
    assert '*(volatile u32 *)(shm + 96) = 0x4154454d' in msrc
    assert '*(volatile u32 *)(shm + 100) = ++counter' in msrc
    assert '*(volatile double *)(shm + 104) = tn' in msrc
    assert 'age > -0.1 && age < 0.3' in dsrc
    assert '0x4154454d' in dsrc and '+ 96' in dsrc and '+ 104' in dsrc

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    p = td / 'q2pose'
    write_pose(p, counter=7, ts=123.5, seq=8, qw=1.0, px=0.25)
    snap, why = pw.read_pose(str(p))
    assert why is None and snap.seq == 8 and snap.counter == 7 and snap.timestamp == 123.5
    # Odd seqlock (writer active) is rejected, not read as a pose.
    write_pose(p, counter=8, ts=124.0, seq=9)
    snap, why = pw.read_pose(str(p))
    assert snap is None and 'seqlock busy' in why
    # No META magic (e.g. q2headtrack fallback or zeroed file) is rejected.
    write_pose(p, counter=1, ts=1.0, magic=0)
    snap, why = pw.read_pose(str(p))
    assert snap is None and 'no META magic' in why
    # Non-finite timestamp.
    write_pose(p, counter=1, ts=float('nan'))
    snap, why = pw.read_pose(str(p))
    assert snap is None and 'non-finite' in why
    # Short file and absent file never raise.
    p.write_bytes(b'\0' * 64)
    snap, why = pw.read_pose(str(p))
    assert snap is None and 'short' in why
    snap, why = pw.read_pose(str(td / 'missing'))
    assert snap is None and 'absent' in why
    # Seqlock changed between first read and seq re-read.
    p.write_bytes(pose_bytes(counter=2, ts=5.0, seq=4))

    class ChangingFile:
        def __init__(self):
            self.calls = 0

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n=-1):
            self.calls += 1
            if self.calls == 1:
                return pose_bytes(counter=2, ts=5.0, seq=4)[:n]
            return struct.pack('<I', 6)

        def seek(self, *a):
            pass

    with mock.patch('builtins.open', return_value=ChangingFile()):
        snap, why = pw.read_pose(str(p))
    assert snap is None and 'changed' in why

# ---- signed age window, same as the driver ----
for age in (-0.05, 0.0, 0.1, 0.299):
    assert pw.age_problem(age) is None, age
for age in (-0.1, -0.15, -5.0):
    assert 'ahead' in pw.age_problem(age), age
for age in (0.3, 0.3001, 5.0):
    assert 'stale' in pw.age_problem(age), age
assert 'non-finite' in pw.age_problem(float('nan'))

# ---- delayed readiness through the real file layout: no sleep after ready ----
with tempfile.TemporaryDirectory() as td:
    p = Path(td) / 'q2pose'
    clock = Clock(0.0)
    log, append = logs_collect()

    def writer_reader(path):
        if clock.t >= 42.0:
            k = int(round((clock.t - 42.0) / 0.05)) + 1
            write_pose(p, counter=k, ts=clock.t)
        return pw.read_pose(str(p))

    ok = pw.wait_for_pose(timeout=80.0, interval=0.05, pose_path=str(p),
                          now=clock.now, sleep=clock.sleep, reader=writer_reader, logger=append)
    assert ok is True
    assert 42.0 <= clock.t <= 42.1 + 1e-6, clock.t  # two polls after readiness begins
    assert clock.sleeps and 42.0 <= clock.sleeps[-1][0] <= 42.06  # one poll to confirm advance, then returned
    assert all(abs(d - 0.05) < 1e-9 for _, d in clock.sleeps)
    assert any('fresh META 6DoF poses flowing after 42.' in s for s in log), log
    assert not any('timeout' in s for s in log), log

# ---- slightly future (signed) timestamp is fresh and accepted; too future and stale time out ----
for ts_offset, expect_ok, word in ((0.05, True, 'flowing'), (0.2, False, 'ahead'), (-0.4, False, 'stale')):
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / 'q2pose'
        clock = Clock(10.0)
        log, append = logs_collect()

        def offset_reader(path, off=ts_offset):
            k = int(round((clock.t - 10.0) / 0.05)) + 1
            write_pose(p, counter=k, ts=clock.t + off)
            return pw.read_pose(str(p))

        ok = pw.wait_for_pose(timeout=0.5, interval=0.05, pose_path=str(p),
                              now=clock.now, sleep=clock.sleep, reader=offset_reader, logger=append)
        assert ok is expect_ok, (ts_offset, log)
        assert any(word in s for s in log), (ts_offset, log)
        if not expect_ok:
            assert any('timeout after 0.5 s' in s and 'fail open' in s for s in log), log
            assert abs(clock.t - 10.5) < 1e-9, clock.t

# ---- absent file: bounded, fail open, clear timeout log ----
with tempfile.TemporaryDirectory() as td:
    p = Path(td) / 'absent'
    clock = Clock(0.0)
    log, append = logs_collect()
    ok = pw.wait_for_pose(timeout=1.0, interval=0.05, pose_path=str(p),
                          now=clock.now, sleep=clock.sleep, logger=append)
    assert ok is False
    assert abs(clock.t - 1.0) < 1e-9, clock.t
    text = '\n'.join(log)
    assert 'timeout after 1.0 s' in text and 'pose file absent' in text and 'fail open' in text, text
    assert clock.sleeps and all(d <= 0.05 for _, d in clock.sleeps)

# ---- stale prior pose and fresh-but-static prior pose are not accepted ----
with tempfile.TemporaryDirectory() as td:
    p = Path(td) / 'q2pose'
    clock = Clock(10.0)
    log, append = logs_collect()
    write_pose(p, counter=500, ts=1.0)  # old META pose left by an earlier q2metapose
    ok = pw.wait_for_pose(timeout=0.3, interval=0.05, pose_path=str(p),
                          now=clock.now, sleep=clock.sleep, logger=append)
    assert ok is False
    assert any('stale timestamp' in s and 'timeout' in s for s in log), log

    clock = Clock(10.0)
    log, append = logs_collect()
    write_pose(p, counter=500, ts=9.95)  # recent enough for age window, but frozen

    def later_restart(path):
        if clock.t >= 10.2:
            # Bridge restarts: counter resets to 1, timestamp and counter advance.
            k = 1 + int(round((clock.t - 10.2) / 0.05)) * 10
            write_pose(p, counter=k, ts=clock.t)
        return pw.read_pose(str(p))

    ok = pw.wait_for_pose(timeout=1.0, interval=0.05, pose_path=str(p),
                          now=clock.now, sleep=clock.sleep, reader=later_restart, logger=append)
    assert ok is True, log
    assert 10.2 - 1e-6 <= clock.t <= 10.25 + 1e-6, clock.t
    assert any('fresh META 6DoF poses flowing' in s for s in log), log
    # Frozen static file alone never says ready.
    clock = Clock(10.0)
    log, append = logs_collect()
    write_pose(p, counter=7, ts=10.0)
    ok = pw.wait_for_pose(timeout=0.2, interval=0.05, pose_path=str(p),
                          now=clock.now, sleep=clock.sleep, logger=append)
    assert ok is False
    assert any('not advancing' in s and 'timeout' in s for s in log), log
    # A fresh 3DoF fallback pose (no META magic, e.g. q2headtrack) is not a live 6DoF pose.
    clock = Clock(10.0)
    log, append = logs_collect()
    write_pose(p, counter=1, ts=10.0, magic=0)
    ok = pw.wait_for_pose(timeout=0.1, interval=0.05, pose_path=str(p),
                          now=clock.now, sleep=clock.sleep, logger=append)
    assert ok is False
    assert any('no META magic' in s and 'timeout' in s and 'fail open' in s for s in log), log

# ---- skipped starts: disabled, non-live and recovery/fallback markers ----
def skip_case(setup, word):
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        setup(root)
        clock = Clock(5.0)
        log, append = logs_collect()
        reads = [0]

        def reader(path):
            reads[0] += 1
            return None, 'should not read'

        ok = pw.wait_for_pose(timeout=80.0, root=str(root), now=clock.now, sleep=clock.sleep,
                              reader=reader, logger=append)
        assert ok is True, log
        assert clock.t == 5.0 and not clock.sleeps and reads[0] == 0, (word, clock.t, clock.sleeps, reads)
        assert any('skipping pose wait' in s and word in s for s in log), log

skip_case(lambda r: (r / 'var/lib/q2').mkdir(parents=True) or (r / 'var/lib/q2/island_off').write_text(''), 'island disabled')
for mode in ('test\n', 'test', 'off\n'):
    skip_case(lambda r, m=mode: (r / 'var/lib/q2').mkdir(parents=True) or (r / 'var/lib/q2/island_mode').write_text(m),
              'not live')
for rel, word in (('run/q2island/stop', 'manual island stop'), ('run/q2-tracking-recovered', 'tracking recovery'),
                  ('home/steamos/.config/q2-hand-mode', 'hand-mode')):
    def mk(r, rel=rel):
        f = r / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text('')
    skip_case(mk, word)

with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    (root / 'var/lib/q2').mkdir(parents=True)
    for mode in ('', 'live\n', 'live', 'LIVE\n'):
        (root / 'var/lib/q2/island_mode').write_text(mode)
        assert pw.skip_reason(str(root)) is None, mode
    (root / 'var/lib/q2/island_mode').write_text('test\n')
    assert 'not live' in pw.skip_reason(str(root))
    (root / 'var/lib/q2/island_mode').unlink()

# ---- main always exits 0 (fail open) and logs exceptions ----
with tempfile.TemporaryDirectory() as td:
    out = io.StringIO()
    with mock.patch.object(pw, 'wait_for_pose', side_effect=RuntimeError('boom')), redirect_stdout(out):
        rc = pw.main(['--pose', str(Path(td) / 'x'), '--root', td, '--timeout', '0.1'])
    assert rc == 0
    assert 'q2posewait: error:' in out.getvalue() and 'fail open' in out.getvalue(), out.getvalue()

# End-to-end CLI with a missing pose file and an empty root: bounded, exit 0, timeout line.
with tempfile.TemporaryDirectory() as td:
    env = {k: v for k, v in os.environ.items() if k not in ('PYTHONPATH', 'PYTHONHOME')}
    r = subprocess.run([sys.executable, '-B', str(HELPER), '--pose', str(Path(td) / 'missing'), '--root', td,
                        '--timeout', '0.1', '--interval', '0.05'], capture_output=True, text=True, env=env, timeout=10)
    assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)
    assert 'q2posewait: timeout after' in r.stdout and 'fail open' in r.stdout, r.stdout

# ---- drop-in and helper packaging constraints ----
raw = HELPER.read_bytes()
assert b'\r' not in raw and raw.endswith(b'\n')
ast.parse(raw.decode('utf-8'))
conf = DROPIN.read_bytes()
assert b'\r' not in conf
text = conf.decode('utf-8')
assert '[Service]' in text
assert 'TimeoutStartSec=90' in text
assert 'ExecStartPre=-/usr/bin/python3 -B /usr/lib/q2apps/pose_wait.py' in text
assert 'ExecStart=' not in text and 'ExecStartPost=' not in text
assert 66.0 < pw.DEFAULT_TIMEOUT < 90.0, pw.DEFAULT_TIMEOUT
assert pw.POLL_INTERVAL <= 0.1

print('pose_wait: ok')
