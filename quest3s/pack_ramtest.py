#!/usr/bin/env python3
"""Parts of the start image that come from the port: its programs, scripts and menu with their q3s names. quest3/image.py puts them together."""
import gzip, io, os, re, sys, tarfile, zlib

# Names that stay q2, because a compiled program or a file changed on the disk earlier has them (docs/Quest3S-Drivers.md).
KEEP = rb"""
    /dev/shm/q2 | /dev/q2kgsl | /run/user/1000/q2-set | /run/q2(?: kms-vr\.sock | kms\.taken | headtrack\.pid | metactl )   # shared with programs
  | (?<![\w.])q2(?: hmd | vrdisplay | vrbsem | vr_Get | gltrace | quest | camcalib\.txt | props )   # SteamVR driver, layers, Meta's tracker
  | (?<![\w.])q2(?: -turnip | gputest | rgb | msm | _dfps_ppm )   # Mesa, a shader, the kernel
  | \bopt/q2[\w./-]*         # Mesa looks for its files here
  | (?<![a-z])/q2(?![\w.-])  # a folder in the container of Meta's tracker
  | (?<=[#]\ )q2: | (?<=')q2:   # marks in Lepton's files and fstab: without them the port takes its own version for Valve's
"""
RULE = re.compile(rb"(" + KEEP + rb") | (?<![\w.])(?: q2 | (\[q\])2 )", re.X)
TEXTS = (   # right on a Quest 2, wrong here
    (b"hostname quest2", b"hostname quest3s"),
    (b"type on the USB keyboard", b"type in the window on the PC (tools/q3s_remote.py)"),
    (b"oculus_quest2_controller_", b"oculus_quest_plus_controller_"),   # SteamVR's own model of the 3S's controllers
    (b"oculus_quest2_q2_", b"oculus_quest_plus_q3s_"),   # the copy whose sticks and buttons move (settings.py makes it)
    (b"Display (splash fb): 1920x3664 (qscreen)", b"Panel: 1920x3664"),
    # gamescope knows Steam's own windows by the program's name, "steamwebhelper". The port calls the program "steamwebhelper.q2real" and
    # puts a script in its place, so gamescope made the VR keyboard's window as big as the screen, and no beam reached the delete key.
    # Here the program keeps its name, and Valve's steamwebhelper.sh, which starts it, starts the port's script.
    (b"""if [ -f "$WH.q2real" ] && ! grep -q 'q3swrap299' "$WH" 2>/dev/null && [ "$(head -c 4 "$WH" | od -An -c | tr -d ' ')" != '177ELF' ]; then rm -f "$WH"; cp -p "$WH.q2real" "$WH"; fi""",
     b"""if [ -f "$WH.q2real" ]; then if [ "$(head -c 4 "$WH" | od -An -c | tr -d ' ')" = '177ELF' ]; then rm -f "$WH.q2real"; else mv -f "$WH.q2real" "$WH"; fi; fi"""),
    (b"""  mv -f "$WH" "$WH.q2real"\n  cat > "$WH" <<'WRAP'\n""",
     b"""  sed -i 's|/steamwebhelper "|/steamwebhelper-q3s "|' "$WH.sh"; grep -q -- '-q3s "' "$WH.sh" || L "steamwebhelper.sh is another one: Steam runs without our settings"\n  cat > "$WH-q3s" <<'WRAP'\n"""),
    (b"""  chmod 755 "$WH"; chown "$UIDN:$GIDN" "$WH"\n""", b"""  chmod 755 "$WH-q3s"; chown "$UIDN:$GIDN" "$WH-q3s"\n"""),
    (b"steamwebhelper.q2rea[l]", b"arm64/steamwebhelpe[r]"),
    (b"steamwebhelper.q2real", b"steamwebhelper"),
    (b"read(folder,'ctlstyle','match')", b"read(folder,'ctlstyle','quest')"),   # the 3S's own controllers with SteamVR's menu too
    # The user's folder is mounted after these two start watching it; they then watch the empty one below it, and no choice arrives.
    (b"[Path]\nPathExists=/run/user/1000/", b"After=user-runtime-dir@1000.service\nWants=user-runtime-dir@1000.service\n[Path]\nPathExists=/run/user/1000/"),
    (b"(name in ('qpnp_pon', 'gpio-keys') or 'pon' in name)", b"name in ('gpio-keys', 'pmic_pwrkey', 'pmic_resin')"),   # sleep mode: the buttons that end it
)

DRIVER = (   # the names SteamVR shows; compiled, so a new one can not be longer
    (b"Quest 2 Touch (Left)", b"Touch Plus (Left)"),
    (b"Quest 2 Touch (Right)", b"Touch Plus (Right)"),
    (b"Quest 2 (SteamOS)", b"Quest 3S SteamOS"),
)


def driver(data):
    for old, new in DRIVER:
        assert data.count(old + b"\0") == 1, f"driver_q2hmd.so: {old} is not there once"
        data = data.replace(old + b"\0", new.ljust(len(old) + 1, b"\0"))
    return data


def rename(data):
    """The port's text for the Quest 3S: a word that starts with q2 starts with q3s, "Quest 2" outside comments is "Quest 3S"."""
    data = RULE.sub(lambda m: m[1] or (m[2] or b"q") + b"3s", data)
    for old, new in TEXTS:
        data = data.replace(old, new)
    return re.sub(rb'(?m)^[^#\n]+', lambda m: re.sub(rb'(?<!Meta )(?<!-q ")(Quest ?)2\b(?! CPU)', rb"\g<1>3S", m[0]), data)


def newc(name, data, mode, ino):
    nm = name.encode() + b"\0"
    out = b"070701" + b"".join(b"%08X" % v for v in (ino, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(nm), 0)) + nm
    out += b"\0" * (-len(out) % 4) + data
    return out + b"\0" * (-len(data) % 4)


def cpio(x):
    """The files of an archive that newc() made, or cpio -H newc, as (name, data, mode)."""
    i = 0
    while True:
        mode, size, nlen = (int(x[i + o:i + o + 8], 16) for o in (14, 54, 94))
        name = x[i + 110:i + 109 + nlen].decode()
        i += (110 + nlen + 3) // 4 * 4
        if name == "TRAILER!!!":
            return
        yield name, x[i:i + size], mode
        i += (size + 3) // 4 * 4


def tools(archives):
    """The port's tools with their 3S names. A later archive replaces files of the ones before it. Names inside its .tar.gz files stay."""
    out = {}
    while archives := archives.lstrip(b"\0"):
        z = zlib.decompressobj(31)
        for name, data, mode in cpio(z.decompress(archives)):
            out[rename(b"/" + name.encode())[1:].decode()] = data if b"\0" in data else rename(data), mode
        archives = z.unused_data
    return [(n, *f) for n, f in out.items()]


def built(image, modules):
    """Our kernel and its drivers as [(path, data, mode)]; they have to be from the same build."""
    kernel = open(image, "rb").read()
    with tarfile.open(modules) as t:
        ko = [("lib/modules/" + os.path.basename(m.name), t.extractfile(m).read(), 0o100644) for m in t if m.isfile() and m.name.endswith(".ko")]
    ver = re.search(rb"Linux version (\d\S+)", kernel).group(1)
    odd = [n for n, d, _ in ko if b"vermagic=" + ver + b" " not in d]
    assert ko and not odd, f"--modules: not built for {ver.decode()}: {odd[:5]}"
    return kernel, ko


def unpacked(path):
    out = []
    with tarfile.open(path) as t:
        for m in t:
            n = os.path.normpath(m.name).replace("\\", "/")
            assert not n.startswith(("/", "..")), f"--add: {m.name}"
            if m.isdir() and n != ".":
                out.append((n, b"", 0o40755))
            elif m.issym():
                out.append((n, m.linkname.encode(), 0o120777))
            elif m.isfile() or m.islnk():
                out.append((n, t.extractfile(m).read(), 0o100000 | m.mode))
    return out


def apps():
    """tools/q2apps (settings page, Quest-style menu, Android apps) with the 3S's names."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
    import q2apps_bundle
    raw = io.BytesIO()
    with tarfile.open(fileobj=io.BytesIO(q2apps_bundle.bundle())) as old, tarfile.open(fileobj=raw, mode="w", format=tarfile.USTAR_FORMAT) as new:
        for i in old:
            data = old.extractfile(i).read() if i.isfile() else b""
            if i.name.endswith("/q2update.py"):   # it writes boot_a
                data = b"#!/usr/bin/python3\nraise SystemExit('q3supdate is not for the Quest 3S: start a new image from the PC')\n"
            i.name = rename(b"/" + i.name.encode())[1:].decode()
            data = data if b"\0" in data else rename(data)
            i.size = len(data)
            new.addfile(i, io.BytesIO(data))
    return gzip.compress(raw.getvalue(), 9, mtime=0)


def steamos(q3nbd):
    here = os.path.dirname(os.path.abspath(__file__))
    port = os.path.join(here, "..", "image")
    text = lambda *f: open(os.path.join(*f), "rb").read().replace(b"\r\n", b"\n")
    return [("bin/q3nbd", open(q3nbd, "rb").read(), 0o100755), ("etc/q3s", text(here, "steamos-root.sh"), 0o100644),
            ("etc/q3s-watch", text(here, "disk-watch.sh"), 0o100755),
            ("etc/q3s-remote", text(here, "remote.py"), 0o100755),
            ("etc/q3s-check", text(here, "check.py"), 0o100755), ("etc/q3s-adb", text(here, "adb.sh"), 0o100755), ("etc/q3s-wear", text(here, "wear.py"), 0o100755),
            ("usr/share/q3svr/q3sapps.tar.gz", apps(), 0o100644), ("init.q3s", rename(text(port, "src", "init", "init")), 0o100755),
            ("usr/share/q3sgpu.tar.gz", open(os.path.join(port, "prebuilt", "q2gpu.tar.gz"), "rb").read(), 0o100644)]
