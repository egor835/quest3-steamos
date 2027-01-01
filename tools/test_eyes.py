#!/usr/bin/env python3
"""PC check of the eye setup: python tools/test_eyes.py
Lens offsets in the drivers and the layer against Meta's display settings, and the slider position picked in image/src/init/init."""
import os, re, shutil, subprocess, tempfile
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for f in ('image/src/hmd/driver_q2hmd.cpp', 'image/src/layer/q2vrdisplay.c'):
    s = open(f, encoding='utf-8').read()
    iad = [float(x) for x in re.search(r'iad\[3\] = \{ ([\d.]+)f, ([\d.]+)f, ([\d.]+)f \}', s).groups()]
    centre = float(re.search(r'\(([\d.]+)f - iad\[', s).group(1))
    px = [(centre - d) / 2 / (0.06018085 / 1832) for d in iad]
    assert all(abs(a - b) < 1 for a, b in zip(px, (82, 6, -70))), (f, px)      # vendor.display.cac_ipd_adjust_0..2
init = open('image/src/init/init', encoding='utf-8').read()
if shutil.which('sh'):
    fragment = init[init.index('LEFT_LOWER=0'):init.index('L "speed: render scale')]
    for path in ('/proc/cmdline', '/proc/device-tree/model', '/run/q2-left-lower', '/var/lib/q2/eyeswap', '/opt/q3s'):
        fragment = fragment.replace(path, './' + os.path.basename(path))
    with tempfile.TemporaryDirectory() as tmp:
        for hw, model, override, expected in [
            ('hollywood', 'Hollywood (DVT)', '', '1'),
            ('hollywood', 'Hollywood', '0', '0'),
            ('hollywood', 'Hollywood', '1', '1'),
            ('hollywood', 'Other', '', '0'),
            ('hollywood2', 'Hollywood', '', '0'),
            ('anorak', 'panther', '', '1'),   # Quest 3S: the last ones, its folder stays
            ('anorak', 'panther', '0', '0'),
        ]:
            if model == 'panther': os.makedirs(tmp + '/q3s', exist_ok=True)
            with open(tmp + '/cmdline', 'w') as f: f.write('androidboot.hardware=' + hw)
            with open(tmp + '/model', 'wb') as f: f.write(model.encode() + b'\0')
            with open(tmp + '/eyeswap', 'w') as f: f.write(override)
            assert subprocess.check_output(['sh', '-c', fragment + 'echo "$EYESWAP"'], cwd=tmp, text=True).strip() == expected
prog = re.search(r"IPDAUTO=.*?awk -v r=\"\$IPDRAW\" '(.*?)' IPD_MIN_ADC", init, re.S).group(1)
awk = shutil.which('awk') or r'C:\Program Files\Git\usr\bin\awk.exe'
def pos(raw, *cal):
    with tempfile.TemporaryDirectory() as d:
        n = [os.path.join(d, x) for x in ('IPD_MIN_ADC', 'IPD_MID_ADC', 'IPD_MAX_ADC')]
        for f, v in zip(n, cal): open(f, 'w').write(str(v))
        return subprocess.run([awk, '-v', 'r=%s' % raw, prog, *n], capture_output=True, text=True).stdout.strip()
up, down = (300, 512, 800), (800000, 512000, 300000)
assert [pos(r, *up) for r in (290, 405, 407, 640, 660, 810)] == ['1', '1', '2', '2', '3', '3']
assert [pos(r, *down) for r in (810000, 660000, 640000, 407000, 405000, 290000)] == ['1', '1', '2', '2', '3', '3']
assert [pos('', *up), pos('x', *up), pos(5000, *up), pos(0, *up), pos(400, 300, 512), pos(400, 300, 300, 800), pos(400)] == [''] * 7
print('ok')
