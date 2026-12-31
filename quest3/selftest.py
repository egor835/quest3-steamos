import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bundle
import image
import installer
import q3s_remote
import setup_steps
import tracking
import valve

tracking.port()
image.words("quest3-modules.txt")
_, tools = image.port.alpine(image.USB_IMAGE.read_bytes())
assert len(image.port.tools(tools)) > 20 and bundle.unzstd
view = installer.Window()
view.window.update()
assert view.main["text"] == "Prepare"
view.window.destroy()
if "--valve" in sys.argv:
    folder = HERE / "steamos"
    folder.mkdir(exist_ok=True)
    size, found = valve.index(folder)
    names = list(dict.fromkeys(name for _, _, name in found))
    assert size == setup_steps.steamos.SIZE and len(names) > 1000
    for name in names[:: len(names) // 5]:
        valve.chunk(name)
    print(size, len(found), len(names))
pathlib.Path("selftest.txt").write_text("fine")
