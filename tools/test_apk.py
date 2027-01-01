#!/usr/bin/env python3
"""Exercise the APK launcher and the driver fix without a headset or Android container."""
import json
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import tarfile
import tempfile
import types
import unittest
import zipfile
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
from q2apps import apk
import make_lepton_patch


def elf(ident):
    note = struct.pack('<III', 4, len(ident), 3) + b'GNU\0' + ident
    head = b'\x7fELF\x02\x01'.ljust(32, b'\0') + struct.pack('<QQIHHH', 64, 0, 0, 64, 56, 1)
    return head.ljust(64, b'\0') + struct.pack('<IIQQQQQQ', 4, 4, 120, 0, 0, len(note), len(note), 4) + note


class Launcher(unittest.TestCase):
    def make(self, tmp, **files):
        path = Path(tmp) / 'game with spaces.apk'
        with zipfile.ZipFile(path, 'w') as z:
            for name, data in files.items():
                z.writestr({'manifest': 'AndroidManifest.xml'}.get(name, f'lib/arm64-v8a/lib{name}.so'), data)
        return path

    def test_inspect(self):
        with tempfile.TemporaryDirectory() as tmp:
            ident = bytes(range(20))
            self.assertEqual(apk.inspect_apk(self.make(tmp, manifest=b'', OVRPlugin=b'', openxr_loader=elf(ident))), (True, ident.hex()))
            self.assertEqual(apk.inspect_apk(self.make(tmp, manifest=b'', main=b'')), (False, ''))
            self.assertEqual(apk.inspect_apk(self.make(tmp, manifest=b'', openxr_loader=b'junk')), (False, ''))
            with self.assertRaises(ValueError):
                apk.inspect_apk(self.make(tmp, main=b''))
            path = Path(tmp) / 'x86.apk'
            with zipfile.ZipFile(path, 'w') as z:
                z.writestr('AndroidManifest.xml', b'')
                z.writestr('lib/x86/libmain.so', b'')
            with self.assertRaises(ValueError):
                apk.inspect_apk(path)

    def test_truncated_elf(self):
        whole = elf(bytes(20))
        self.assertEqual(apk.build_id(whole[:130]), '')

    def test_command(self):
        steam = apk.limits('Max open files            1024                 524288               files     \n'
                           'Max locked memory         8388608              unlimited            bytes     \n'
                           'Max nice priority         40                   40                   \n')
        self.assertEqual(steam, ['-p', 'LimitNICE=40', '-p', 'LimitNOFILE=524288', '-p', 'LimitMEMLOCK=infinity'])
        env = {'DISPLAY': ':2', 'LD_PRELOAD': 'x'}
        quest = apk.command(Path('/a/game.apk'), Path('/a'), 5, True, 'ab12', env, steam)
        self.assertIn('CPUAffinity=0-4 6', quest)
        self.assertIn('CPUAffinity=1-3 5', (ROOT / 'tools/q2apps/tracking-cpus.conf').read_text().splitlines())
        self.assertIn('LEPTON_Q2_XRLOADER=ab12', quest)
        self.assertIn('LEPTON_Q2_MODEL=Quest 2', quest)
        self.assertFalse([x for x in quest if 'LD_PRELOAD' in x])
        plain = apk.command(Path('/a/game.apk'), Path('/a'), 5, False, '', env, steam)
        self.assertFalse([x for x in plain if 'LEPTON_Q2' in x])

    def test_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for style, mode, want in (('', '', True), ('quest', 'match', True), ('steam', 'match', False), ('steam', '', False),
                                      ('steam', 'oculus', True), ('quest', 'steamvr', False), ('quest', 'junk', True)):
                (tmp / 'uistyle').write_text(style + '\n')
                (tmp / 'xrmode').write_text(mode + '\n')
                self.assertEqual(apk.xr_mode(tmp), want, (style, mode))
            source, target = tmp / 's', tmp / 't'
            source.mkdir()
            shipped = ROOT / 'image/src/questapk'
            (source / 'XrApiLayer_Q2_quest.json').write_bytes((shipped / 'XrApiLayer_Q2_quest.json').read_bytes())
            (source / 'libXrApiLayer_Q2_quest.so').write_bytes(b'x')
            manifest = target / 'XrApiLayer_Q2_quest.json'
            apk.install_layer(True, False, source, target)
            names = [x['name'] for x in json.loads(manifest.read_text())['api_layer']['instance_extensions']]
            code = (shipped / 'q2quest.c').read_text(encoding='utf-8')
            self.assertEqual(names, re.findall(r'"(XR_\w+)"', code.split('extras[EXTRAS] = {')[1].split('};')[0]))
            apk.install_layer(False, True, source, target)
            self.assertNotIn('instance_extensions', manifest.read_text())
            apk.install_layer(False, False, source, target)
            self.assertFalse(manifest.exists())

    def test_app_id(self):
        self.assertGreaterEqual(apk.app_id('/x/TestApk.apk'), 1 << 31)
        self.assertEqual(apk.app_id('/x/TestApk.apk'), apk.app_id('/y/TestApk.apk'))

    def test_staged_apk_keeps_its_own_data(self):
        for title in ('FirstApp', 'SecondApp'):
            number = apk.app_id(apk.HOME / 'Downloads' / (title + '.apk'))
            staged = apk.HOME / 'Applications' / f'q2-{number}' / 'game.apk'
            self.assertEqual(apk.app_id(staged), number)
        for folder in ('q2-1000000000', 'q2-4294967296', 'q2-bad'):
            self.assertEqual(apk.app_id(apk.HOME / 'Applications' / folder / 'game.apk'), apk.app_id('game.apk'))

    def test_stage_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            source, dest, cache = tmp / 'source.apk', tmp / 'game.apk', tmp / 'cache.json'
            source.write_bytes(b'one')
            calls, during_copy = [], [None]

            def run(cmd, **kwargs):
                calls.append(cmd)
                if cmd[4] == 'cmp':
                    same = dest.exists() and source.read_bytes() == dest.read_bytes()
                    return types.SimpleNamespace(returncode=0 if same else 1)
                self.assertEqual(cmd[4], 'cp')
                self.assertTrue(kwargs.get('check'))
                shutil.copyfile(source, dest)
                if during_copy[0]:
                    during_copy[0]()
                return types.SimpleNamespace(returncode=0)

            with mock.patch.object(apk.sp, 'run', side_effect=run):
                apk.stage(source, dest, cache)
                self.assertEqual((dest.read_bytes(), len(calls)), (b'one', 2))
                apk.stage(source, dest, cache)
                self.assertEqual(len(calls), 2)   # both files unchanged: no cmp/cp

                # Same-size replacement of either file invalidates the cache.
                st = source.stat()
                source.write_bytes(b'two')
                os.utime(source, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
                apk.stage(source, dest, cache)
                self.assertEqual((dest.read_bytes(), len(calls)), (b'two', 4))
                dest.write_bytes(b'bad')
                st = dest.stat()
                os.utime(dest, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
                apk.stage(source, dest, cache)
                self.assertEqual((dest.read_bytes(), len(calls)), (b'two', 6))

                # An APK modified while it is staged must not be cached.
                st = source.stat()
                source.write_bytes(b'old')
                os.utime(source, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
                def changed():
                    st = source.stat()
                    source.write_bytes(b'new')
                    os.utime(source, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
                during_copy[0] = changed
                with self.assertRaisesRegex(RuntimeError, 'changed during startup'):
                    apk.stage(source, dest, cache)
                during_copy[0] = None
                self.assertNotEqual(json.loads(cache.read_text())[0], apk.stamp(source))
                apk.stage(source, dest, cache)
                self.assertEqual(dest.read_bytes(), b'new')

    def test_pack_eyes_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            setting = Path(tmp) / 'apk-pack-eyes'
            first, second = apk.app_id('/x/First.apk'), apk.app_id('/y/Second.apk')
            loader, other_loader = apk.PACK_EYES_LOADER, '0' * len(apk.PACK_EYES_LOADER)
            self.assertFalse(apk.pack_eyes(first, loader, setting))   # off by default
            setting.write_text(f'{first}\n{second}\n')
            self.assertTrue(apk.pack_eyes(first, loader, setting))
            self.assertFalse(apk.pack_eyes(apk.app_id('/z/Third.apk'), loader, setting))  # only listed apps
            self.assertFalse(apk.pack_eyes(first, other_loader, setting))
            self.assertFalse(apk.pack_eyes(first, '', setting))
            setting.write_text(f'{second}\n')
            self.assertFalse(apk.pack_eyes(first, loader, setting))   # removing the line disables it
            self.assertTrue(apk.pack_eyes(second, loader, setting))
            setting.unlink()
            self.assertFalse(apk.pack_eyes(second, loader, setting))  # removing the file disables it

    def test_scale_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            scale = folder / 'apkscale'
            (folder / 'libXrApiLayer_Q2_quest.so').write_bytes(b'x')
            (folder / 'XrApiLayer_Q2_quest.json').write_text('{"api_layer": {}}')
            for raw, expected in [('0.7', .7), ('0.85', .85), ('1.0', 1), ('nan', .85), ('2', .85)]:
                scale.write_text(raw)
                apk.install_layer(True, True, folder, folder / 'out', apk.eye_scale(scale))
                data = json.loads((folder / 'out/XrApiLayer_Q2_quest.json').read_text())
                self.assertEqual(data['q2_eye_scale'], expected)
                self.assertIs(data['q2_pack_eyes'], False)
            apk.install_layer(True, True, folder, folder / 'out', 1.0, packed=True)
            self.assertIs(json.loads((folder / 'out/XrApiLayer_Q2_quest.json').read_text())['q2_pack_eyes'], True)

    def test_lepton_patch_matches_init(self):
        self.assertEqual((ROOT / 'tools/q2apps/lepton-patch.sh').read_text(encoding='utf-8'), make_lepton_patch.script())



if __name__ == '__main__':
    unittest.main()
