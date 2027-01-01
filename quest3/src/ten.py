import array
import sys

WIDE, HIGH, PICTURES = 1280, 736, 60


def picture(n):
    bright = array.array("H")
    for y in range(HIGH):
        bright.extend([(16 + (y // 8 + n * 2) % 200) * 4 + 2] * WIDE)
    for first, step in ((60, 1), (190, -1)):
        bright.extend([(first + step * (n * 2 % 120)) * 4 + 2] * (WIDE * HIGH // 4))
    return bright


def main(check):
    for n in range(PICTURES):
        want = picture(n)
        if not check:
            sys.stdout.buffer.write(want.tobytes())
            continue
        have = array.array("H", sys.stdin.buffer.read(len(want) * 2))
        if len(have) != len(want) or max(abs(a - b) for a, b in zip(have[::97], want[::97])) > 12:
            raise SystemExit(f"picture {n} is not what it should be")
    if check:
        if sys.stdin.buffer.read(1):
            raise SystemExit("too many pictures")
        print("60 pictures with 10 bits")


if __name__ == "__main__":
    main(sys.argv[1:] == ["check"])
