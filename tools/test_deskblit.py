#!/usr/bin/env python3
"""The desktop blitter rests while SteamVR has the panel: q2kms in the init."""
import importlib.util, os, pathlib, signal, tempfile
for n, v in (('SIGSTOP', 19), ('SIGCONT', 18)):
    if not hasattr(signal, n): setattr(signal, n, v)      # Windows
root = pathlib.Path(__file__).resolve().parent.parent
s = (root / 'image/src/init/init').read_text(encoding='utf-8')
q = s.split("cat > $NR/usr/bin/q2kms <<'Q2KMS_EOF'\n", 1)[1].split('\nQ2KMS_EOF\n', 1)[0]
compile(q, 'q2kms', 'exec')
ns = {'os': os}; exec(q[q.index('def desk_blit('):q.index('\ndef main():')], ns)
with tempfile.TemporaryDirectory() as t:
    t = pathlib.Path(t)
    for pid, cmd, st in ((10, ['/usr/bin/q2blit', '-m', '1', '-K', '/run/q2kms.sock', 'x'], 'S'),
                         (11, ['/usr/bin/q2blit', '-G', '/dev/shm/q2warp', '-K', '/run/q2kms.sock'], 'S'),
                         (12, ['/usr/bin/grep', 'q2blit', '-K'], 'S'), (13, ['/usr/bin/q2blit', '-1', 'x'], 'S')):
        d = t / str(pid); d.mkdir()
        (d / 'cmdline').write_bytes('\0'.join(cmd).encode() + b'\0'); (d / 'stat').write_text('%d (a b) %s 1' % (pid, st))
    (t / 'self').mkdir(); (t / '14').mkdir()                 # not a pid; gone meanwhile
    got = []; k = lambda p, sg: got.append((p, int(sg)))
    assert ns['desk_blit'](True, str(t), k) == 1 and ns['desk_blit'](False, str(t), k) == 1
    assert got == [(10, 19), (10, 18)], got
    got.clear(); assert ns['desk_blit'](True, str(t), k, some=['11', '12', 'self', '99']) == 0 and ns['desk_blit'](True, str(t), k, some=['10']) == 1
    assert got == [(10, 19)], got                            # desk-450: only these programs, gone ones do no harm
assert q.count('desk_blit(True)') == 1 and q.count('desk_blit(False)') == 2   # VR ended; q2kmsd started again
# desk-450: the look for a new one, once a minute, takes a few programs per turn of the flip loop, and ends with VR
part = q[q.index('            if scan:'):]; part = part[:part.index('del scan[-8:]') + len('del scan[-8:]')]
import textwrap; part = compile(textwrap.dedent(part), 'part', 'exec')
for vr, want in (({'kind': 'vr'}, 650), ({'kind': 'desktop'}, 0), (None, 0)):
    seen = []; n = dict(scan=[str(i) for i in range(650)], vr=vr, desk_blit=lambda stop, some: (seen.extend(some), len(some) <= 8 or 1 / 0)); turns = 0
    while n['scan']: exec(part, n); turns += 1
    assert len(set(seen)) == len(seen) == want and turns == 82, (len(seen), turns)
print('deskblit: ok')
