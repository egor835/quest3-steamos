import pathlib
import queue
import sys
import threading
import time
import tkinter
from tkinter import messagebox, ttk

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import setup_steps as setup
import valve

BACK, PANEL, LINE, TEXT, SOFT, BLUE, GREEN, RED = "#12161c", "#1b212a", "#2c3541", "#e8edf3", "#93a1b1", "#2f8cff", "#3ecf8e", "#ff6b6b"
FONT = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
LATER = "Installing SteamOS on the headset itself comes next, and it needs this backup first. This program does not write to the headset yet."


class Window(setup.Phone):
    def __init__(self):
        super().__init__()
        self.jobs, self.worker, self.link, self.marks = queue.Queue(), None, None, []
        self.window = tkinter.Tk()
        self.window.title("SteamOS for Quest 3")
        self.window.configure(background=BACK)
        self.window.geometry("900x660")
        self.window.minsize(800, 600)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Blue.Horizontal.TProgressbar", troughcolor=LINE, background=BLUE, bordercolor=LINE, lightcolor=BLUE, darkcolor=BLUE)
        self.label(self.window, "SteamOS for Quest 3", 20, bold=True).pack(anchor="w", padx=24, pady=(20, 0))
        self.label(self.window, "Runs from the headset's memory. SteamOS's disk stays on this PC, and a restart brings Quest OS back.", 10, SOFT).pack(anchor="w", padx=24, pady=(2, 12))
        self.headset = self.label(self.window, "Looking for the headset ...", 10, SOFT)
        self.headset.pack(anchor="w", padx=24, pady=(0, 10))
        steps = tkinter.Frame(self.window, background=PANEL)
        steps.pack(fill="x", padx=24)
        for name, about, _, _ in setup.STEPS:
            row = tkinter.Frame(steps, background=PANEL)
            row.pack(fill="x", padx=14, pady=5)
            mark = self.label(row, "\u25cb", 13, SOFT, PANEL, width=2)
            mark.pack(side="left")
            self.label(row, name, 11, TEXT, PANEL, width=26).pack(side="left")
            self.label(row, about, 10, SOFT, PANEL).pack(side="left")
            self.marks.append(mark)
        self.now = self.label(self.window, "", 11)
        self.now.pack(anchor="w", padx=24, pady=(14, 4))
        self.bar = ttk.Progressbar(self.window, style="Blue.Horizontal.TProgressbar", maximum=1000)
        self.bar.pack(fill="x", padx=24)
        buttons = tkinter.Frame(self.window, background=BACK)
        buttons.pack(fill="x", padx=24, pady=14)
        self.main = self.button(buttons, "Prepare", BLUE, self.go)
        self.main.pack(side="left")
        self.halt = self.button(buttons, "Stop", LINE, self.end)
        self.halt.pack(side="left", padx=10)
        self.keep = self.button(buttons, "Back up Quest OS", LINE, lambda: self.go(setup.back_up))
        self.keep.pack(side="right")
        self.kept = self.label(self.window, "", 10, SOFT)
        self.kept.pack(anchor="w", padx=24, pady=(0, 8))
        self.label(self.window, LATER, 9, SOFT).pack(side="bottom", anchor="w", padx=24, pady=(0, 12))
        self.log = tkinter.Text(self.window, background="#0c0f13", foreground=SOFT, relief="flat", font=("Consolas" if sys.platform == "win32" else "DejaVu Sans Mono", 9), height=8, wrap="word", state="disabled", padx=10, pady=8)
        self.log.pack(fill="both", expand=True, padx=24, pady=(0, 10))
        self.speed = (0, 0, 0)
        self.refresh()
        self.window.after(100, self.listen)
        threading.Thread(target=self.watch, daemon=True).start()

    def label(self, parent, text, size, color=TEXT, back=BACK, bold=False, width=0):
        return tkinter.Label(parent, text=text, font=(FONT, size, "bold" if bold else "normal"), foreground=color, background=back, anchor="w", justify="left", width=width)

    def button(self, parent, text, color, action):
        return tkinter.Button(parent, text=text, command=action, font=(FONT, 11), foreground=TEXT, background=color, activebackground=color, activeforeground=TEXT, disabledforeground=SOFT, relief="flat", padx=22, pady=7, cursor="hand2")

    def later(self, action, *values):
        self.jobs.put((action, values))

    def listen(self):
        while not self.jobs.empty():
            action, values = self.jobs.get()
            action(*values)
        self.window.after(100, self.listen)

    def say(self, text):
        self.later(self.show, text)

    def show(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        if int(self.log.index("end").split(".")[0]) > 3000:
            self.log.delete("1.0", "1000.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def progress(self, done, total):
        moment = time.monotonic()
        if moment - self.speed[0] < 0.5 and done != total:
            return
        begin, first = (moment, done) if not self.speed[0] or done < self.speed[2] else self.speed[1]
        self.speed = (moment, (begin, first), done)
        rate = (done - first) / max(moment - begin, 0.1)
        left = f", {max(1, round((total - done) / rate / 60))} min left" if total and rate and moment - begin > 5 and done < total else ""
        self.later(self.draw, 1000 * done / total if total else 0, f"{done / 2**20:,.0f} of {total / 2**20:,.0f} MB{left}")

    def draw(self, share, text):
        self.bar["value"] = share
        self.now["text"] = text

    def confirm(self, text):
        answer, ready = [], threading.Event()

        def ask():
            answer.append(messagebox.askyesno("SteamOS for Quest 3", text, parent=self.window))
            ready.set()
        self.later(ask)
        ready.wait()
        return answer[0]

    def running(self, link):
        self.link = link
        self.later(self.draw, 0, "SteamOS is running. Keep this window open and the cable connected.")

    def watch(self):
        while True:
            if not self.worker:
                found, wrong = setup.headset() if setup.probe.locate("adb") else (None, "The headset is looked for once the Android tools are there.")
                if found:
                    problems, _, level = setup.check(found)
                    self.later(self.tell, *(("\n".join(problems), RED) if problems else (f"Quest 3 found, battery at {level} %, ready.", GREEN)))
                else:
                    self.later(self.tell, wrong, SOFT)
            time.sleep(4)

    def tell(self, text, color):
        self.headset.configure(text=text, foreground=color)

    def refresh(self):
        left = setup.missing()
        for mark, step in zip(self.marks, setup.STEPS):
            mark.configure(text="\u25cb" if step in left else "\u2713", foreground=SOFT if step in left else GREEN)
        self.main.configure(text="Prepare" if left else "Start SteamOS", state="normal")
        self.halt.configure(state="disabled")
        self.keep.configure(state="normal" if setup.STEPS[0] not in left and setup.STEPS[1] not in left else "disabled")
        self.kept.configure(text=setup.last_backup())
        self.draw(0, f"{len(left)} of {len(setup.STEPS)} steps are left." if left else "Everything is ready.")

    def go(self, job=None):
        self.stop.clear()
        self.main.configure(state="disabled")
        self.keep.configure(state="disabled")
        self.halt.configure(state="normal")
        self.worker = threading.Thread(target=self.work, args=(job,), daemon=True)
        self.worker.start()

    def work(self, job=None):
        try:
            if job:
                self.speed = (0, 0, 0)
                setup.run(self, job)
                return
            left = setup.missing()
            for step in left:
                self.speed = (0, 0, 0)
                self.later(self.draw, 0, f"{step[0]} ...")
                self.later(self.marks[setup.STEPS.index(step)].configure, {"text": "\u25cf", "foreground": BLUE})
                setup.run(self, step[3])
                if self.stop.is_set():
                    raise valve.Stopped
            if not left:
                setup.run(self, setup.start)
        except valve.Stopped:
            self.say("Stopped.")
        except setup.Problem as error:
            self.failed(str(error))
        except Exception as error:
            self.failed(f"{type(error).__name__}: {error}")
        finally:
            self.link = self.worker = None
            self.later(self.refresh)

    def failed(self, text):
        self.say(text)
        self.later(lambda: messagebox.showerror("SteamOS for Quest 3", text, parent=self.window))

    def end(self):
        if self.link:
            if not messagebox.askyesno("SteamOS for Quest 3", "The best way is to type  off  in SteamOS's terminal (Ctrl+Alt+T): it saves everything first.\n\nCut the connection anyway? The headset then restarts into Quest OS by itself.", parent=self.window):
                return
            self.cut()
        self.stop.set()
        self.halt.configure(state="disabled")

    def cut(self):
        link = self.link
        if link:
            try:
                link.shutdown(2)
            except OSError:
                pass

    def close(self):
        if self.link and not messagebox.askyesno("SteamOS for Quest 3", "SteamOS is still running, and its disk is on this PC. Close anyway?", parent=self.window):
            return
        self.cut()
        self.stop.set()
        self.window.destroy()


def main():
    Window().window.mainloop()


if __name__ == "__main__":
    main()
