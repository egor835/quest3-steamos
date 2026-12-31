import os
import pathlib
import runpy
import sys
import traceback
import zipfile

HOME = pathlib.Path(sys.executable).resolve().parent / "Quest3-SteamOS"
PACKED = pathlib.Path(getattr(sys, "_MEIPASS", ".")) / "app.zip"


def unpack():
    with zipfile.ZipFile(PACKED) as archive:
        version = archive.read("version").decode()
        known = HOME / "version"
        if not known.is_file() or known.read_text() != version:
            archive.extractall(HOME)


def run(path, arguments):
    sys.argv = [str(path), *arguments]
    sys.path.insert(0, str(pathlib.Path(path).parent))
    runpy.run_path(str(path), run_name="__main__")


def main():
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w"))
    if sys.argv[1:2] == ["--run"]:
        return run(sys.argv[2], sys.argv[3:])
    try:
        unpack()
        run(HOME / "quest3" / ("selftest.py" if sys.argv[1:2] == ["--test"] else "installer.py"), sys.argv[2:])
    except Exception:
        if sys.argv[1:2] == ["--test"]:
            pathlib.Path("selftest.txt").write_text(traceback.format_exc())
            raise SystemExit(1)
        import tkinter
        from tkinter import messagebox
        tkinter.Tk().withdraw()
        messagebox.showerror("SteamOS for Quest 3", traceback.format_exc()[-1200:])


if __name__ == "__main__":
    main()
