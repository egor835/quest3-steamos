#!/usr/bin/env python3
"""The boot-image q2apps bundle: deterministic, complete for its services, and importable after clean staging."""
import importlib.util, io, os, re, shutil, subprocess, sys, tarfile, tempfile
from pathlib import Path

R = Path(__file__).resolve().parent.parent
s = importlib.util.spec_from_file_location('q2apps_bundle', R / 'tools/q2apps_bundle.py')
B = importlib.util.module_from_spec(s); s.loader.exec_module(B)
raw = B.bundle(); assert raw == B.bundle(), 'bundle is not deterministic'

names = {}; modes = {}
with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as t:
    for m in t:
        assert not m.name.startswith('/') and '..' not in Path(m.name).parts
        names[m.name] = t.extractfile(m).read() if m.isfile() else b''
        modes[m.name] = m.mode

required = {
    'q2apps/panel.py', 'q2apps/questui.py', 'q2apps/camera.py', 'q2apps/capture_bindings.py',
    'q2apps/pose_wait.py', 'q2apps/q2-vr-pose-wait.conf',
    'q2apps/q2-panel.service', 'q2apps/q2-touch-tools.service', 'q2apps/q2-scanout.service',
    'q2apps/q2-settings.path', 'q2apps/q2-settings.service', 'q2apps/q2-apk.path', 'q2apps/q2-apk.service',
    'q2apps/libq2tex.so', 'q2apps/libXrApiLayer_Q2_quest.so', 'q2apps/XrApiLayer_Q2_quest.json',
}
assert required <= set(names), sorted(required - set(names))
assert modes['q2apps/pose_wait.py'] == 0o755 and modes['q2apps/q2-vr-pose-wait.conf'] == 0o644

# Every service in the bundle must have all its /usr/lib/q2apps (formerly /opt/q2apps) paths in the bundle.
for name, data in names.items():
    if name.endswith(('.service', '.path')):
        text = data.decode().replace('/opt/q2apps', '/usr/lib/q2apps')
        for f in re.findall(r'/usr/lib/q2apps/([A-Za-z0-9_.-]+)', text):
            assert 'q2apps/' + f in names, (name, f)

init = (R / 'image/src/init/init').read_text(encoding='utf-8')
assert 'A=$NR/usr/lib/q2apps' in init
capture_units = ('q2-panel.service', 'q2-touch-tools.service', 'q2-scanout.service')
assert "sed 's#/opt/q2apps#/usr/lib/q2apps#g'" in init and '[ ! -e $NR/opt/q2apps/panel.py ]' in init
steam_run = init.split('cat > /tmp/q2steam-run.sh <<RUN\n', 1)[1].split('\nRUN\n', 1)[0]
assert 'W=60; [ ! -e /var/lib/q2/posewait ] || W=90' in steam_run and 'w -lt \\$W' in steam_run and 'w -lt 240' in steam_run

# Clean staging: unpack outside the repository and import the consumers with only the staged files.
with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as t:
        for m in t:
            p = td / m.name
            if m.isdir(): p.mkdir(parents=True, exist_ok=True)
            elif m.isfile():
                p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(t.extractfile(m).read())
    # The init-installed service rewrite leaves no /opt/q2apps paths and every referenced /usr/lib/q2apps file staged.
    for unit in capture_units:
        text = (td / 'q2apps' / unit).read_text(encoding='utf-8').replace('/opt/q2apps', '/usr/lib/q2apps')
        assert '/opt/q2apps' not in text, unit
        for target in re.findall(r'/usr/lib/q2apps/([A-Za-z0-9_.-]+)', text):
            assert (td / 'q2apps' / target).is_file(), (unit, target)
    (td / 'usr/lib').mkdir(parents=True)
    (td / 'q2apps').rename(td / 'usr/lib/q2apps')
    td = td / 'usr/lib/q2apps'
    stage = td
    script = r'''
import os, sys, types
stage = os.path.realpath(os.getcwd())
assert os.path.basename(stage) == 'q2apps', stage
assert not any('steam-os' in p.lower() or (p and os.path.realpath(p).startswith(os.path.dirname(stage))) and os.path.basename(p) != 'q2apps' for p in sys.path), sys.path
if 'fcntl' not in sys.modules:
    try:
        import fcntl
    except ImportError:
        sys.modules['fcntl'] = types.ModuleType('fcntl')   # Windows test host; camera.py imports it at module level
cairo = types.ModuleType('cairo')
cairo.Context = object; cairo.ImageSurface = object; cairo.FORMAT_ARGB32 = 0
sys.modules['cairo'] = cairo
import capture_bindings as cb, camera, questui, panel
for m in (cb, camera, questui, panel):
    assert os.path.dirname(os.path.realpath(m.__file__)) == stage, m.__file__
assert camera.cb is cb and questui.cb is cb and panel.camera is camera
assert hasattr(camera, 'Watcher') and hasattr(questui, 'Panel') and hasattr(panel, 'Overlay')
print('staged import ok')
'''
    env = {k: v for k, v in os.environ.items() if k not in ('PYTHONPATH', 'PYTHONHOME')}
    r = subprocess.run([sys.executable, '-B', '-c', script], cwd=stage, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert 'staged import ok' in r.stdout

# The install block from init, against a made-up root.
sh = shutil.which('sh') or next((p for p in (r'C:\Program Files\Git\bin\sh.exe', r'C:\Program Files\Git\usr\bin\sh.exe') if os.path.exists(p)), None)
block = init[init.index('# desk-455: the Quest-style menu and small programs'):init.index('# old test outputs that are no longer written')]
block = block.replace('/usr/share/q2vr/q2apps.tar.gz', 'bundle.tar.gz').replace('[ -e /usr/share', '[ -e none/usr/share').replace('[ ! -e /usr/share', '[ ! -e none/usr/share')
with tempfile.TemporaryDirectory() as td:
    root = Path(td, 'root'); A = root / 'usr/lib/q2apps'; W = root / 'etc/systemd/system'; wait = W / 'q2-vr.service.d/q2-vr-pose-wait.conf'
    for d in ('usr/bin', 'usr/lib', 'usr/share/q2vr/island', 'var/lib/q2', 'etc/systemd/system/multi-user.target.wants'): (root / d).mkdir(parents=True)
    def go():
        r = subprocess.run([sh, '-c', 'boot_text() { :; }\nlog() { echo "$*"; }\n' + block], cwd=td, env=dict(os.environ, NR='root', MSYS='winsymlinks:sys'), capture_output=True, text=True, errors='replace')
        assert r.returncode == 0, r.stdout + r.stderr
        assert not (root / 'usr/lib/.q2apps.stage').exists()
        return r.stdout
    whole = lambda: all((td_ := root / 'usr/lib' / n).read_bytes() == b for n, b in names.items() if b)
    Path(td, 'bundle.tar.gz').write_bytes(raw)
    assert 'installed /usr/lib/q2apps' in go() and whole() and 'installed' not in go()   # once per image
    for u in capture_units: assert '/usr/lib/q2apps' in (W / u).read_text() and '/opt/q2apps' not in (W / u).read_text(), u
    assert not wait.exists(), 'SteamVR waits for the tracker only when asked to'
    (root / 'var/lib/q2/posewait').touch(); go(); assert wait.read_bytes() == names['q2apps/q2-vr-pose-wait.conf']
    (root / 'var/lib/q2/posewait').unlink(); go(); assert not wait.exists()
    wait.write_text('# my own\n'); go(); assert wait.read_text() == '# my own\n'
    Path(td, 'bundle.tar.gz').write_bytes(b'broken'); assert 'FAILED' in go() and whole(), 'a broken bundle took the old one away'

print('q2apps bundle: ok')
