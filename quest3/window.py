import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools"))
import q3s_remote as remote

import boot

remote.q3s_serve.HEADSET = boot.ADDRESS


class Window(remote.Remote):
    def __init__(self):
        super().__init__()
        title = self.window.title
        self.window.title = lambda text: title(text.replace("Quest 3S", "Quest 3"))
        self.window.title("Quest 3 - waiting for the desktop")


if __name__ == "__main__":
    Window().window.mainloop()
