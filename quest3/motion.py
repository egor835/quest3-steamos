import base64
import re
import sys

import numpy as np

SCALE = np.array((30000,) * 4 + (1000,) * 3 + (5000,) * 6, float)


def samples(text):
    raw = b"".join(bytes.fromhex(part) if kind == "x" else base64.b64decode(part) for kind, part in re.findall(r"quest3-motion: ([x=]) ([A-Za-z0-9+/=]+)", text))
    table = np.frombuffer(raw, np.dtype([("time", "<u2"), ("rest", "<i2", 13)]))
    clock = np.unwrap(table["time"].astype(float), period=65536) / 1000
    values = table["rest"] / SCALE
    return clock, values[:, :4], values[:, 4:7], values[:, 7:10], values[:, 10:]


def matrices(turn):
    w, x, y, z = (turn / np.linalg.norm(turn, axis=1, keepdims=True)).T
    rows = [[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)], [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)], [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]]
    return np.moveaxis(np.array(rows), 2, 0)


def product(a, b):
    w, x, y, z = a.T
    p, q, r, s = b.T
    return np.stack([w * p - x * q - y * r - z * s, w * q + x * p + y * s - z * r, w * r - x * s + y * p + z * q, w * s + x * r - y * q + z * p], 1)


def rates(clock, turn):
    step = product(turn[:-1] * [1, -1, -1, -1], turn[1:])
    step *= np.sign(step[:, :1])
    return 2 * step[:, 1:] / np.diff(clock)[:, None]


def lever(clock, turn, place, seconds=2.0, least=0.25):
    total, right, windows = np.zeros((3, 3)), np.zeros(3), 0
    rotation = matrices(turn)
    for start in np.arange(clock[0], clock[-1] - seconds, seconds):
        part = (clock >= start) & (clock < start + seconds)
        if part.sum() < 20:
            continue
        a, b = rotation[part], place[part]
        a, b = a - a.mean(0), b - b.mean(0)
        if np.sqrt((a ** 2).sum((1, 2)).mean()) < least:
            continue
        total += np.einsum("nki,nkj->ij", a, a)
        right += np.einsum("nki,nk->i", a, b)
        windows += 1
    return (np.linalg.solve(total, right) if windows else None), windows


def report(text):
    clock, turn, spin, place, speed = samples(text)
    middle = (spin[1:] + spin[:-1]) / 2
    measured = rates(clock, turn)
    near = np.diff(clock) < 0.05
    gain = (middle[near] * measured[near]).sum(0) / (middle[near] ** 2).sum(0)
    point, windows = lever(clock, turn, place)
    return {"samples": len(clock), "seconds": clock[-1] - clock[0], "fastest": np.degrees(np.linalg.norm(spin, axis=1).max()), "gain": gain, "lever": point, "windows": windows}


if __name__ == "__main__":
    for name, value in report(open(sys.argv[1], errors="replace").read()).items():
        print(name, value)
