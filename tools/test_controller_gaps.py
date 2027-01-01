#!/usr/bin/env python3
import os, re, shutil, subprocess, sys, tempfile
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
clang = shutil.which('clang++') or sys.exit('needs clang++')

BEFORE = r'''
extern "C" int printf(const char *, ...); extern "C" int strcmp(const char *, const char *);
static double vt = 100; static unsigned char memory[0x4000], *page[2] = { memory + 0x1000, memory + 0x3000 };
static int mapsread, handsread, asked, broken[2], gone[2];
static void putf(unsigned char *p, float f) { for (int i = 0; i < 4; i++) p[i] = ((unsigned char *)&f)[i]; }
static void put32(unsigned char *p, unsigned v) { for (int i = 0; i < 4; i++) p[i] = ((unsigned char *)&v)[i]; }
static void fill() {
	static unsigned n; n++;
	for (int h = 0; h < 2; h++) {
		unsigned char *r = page[h]; put32(r, n); put32(r + 4, n); put32(r + 8, gone[h] ? 0 : 1); put32(r + 12, broken[h] ? 0x83 : 0x8f);
		putf(r + 0x1c, 1); putf(r + 0x20, h ? 0.3f : -0.3f); putf(r + 0x24, 1);
		long long ns = (long long)(vt * 1e9); for (int i = 0; i < 8; i++) r[0x60 + i] = ((unsigned char *)&ns)[i];
	}
}
static long long text(const char *s, int *done, long long to) { if (*done) return 0; *done = 1; int i = 0; for (; s[i]; i++) ((char *)to)[i] = s[i]; return i; }
static long long fsys(long long n, long long a, long long b, long long c, long long d) {
	switch (n) {
	case 113: { long long *t = (long long *)b; t[0] = (long long)vt; t[1] = (long long)((vt - t[0]) * 1e9); return 0; }
	case 56: { const char *p = (const char *)b; int l = 0; while (p[l]) l++;
		if (l > 5 && !strcmp(p + l - 5, "/maps")) { mapsread = 0; return 4; }
		if (!strcmp(p, "/run/q2metactl.need")) { asked = 1; return 6; }
		if (!strcmp(p, "/run/q2metactl.hands") && asked) { handsread = 0; return 7; }
		return -2; }
	case 35: return 0;
	case 63: return a == 4 ? text("10000-14000 rw-p 00000000 00:00 0 \n", &mapsread, b) : a == 7 ? text("Left -0.3 1.0 0.0\nRight 0.3 1.0 0.0\n", &handsread, b) : 0;
	case 64: return c;
	case 67: { long long at = d - 0x10000, i = 0; for (; i < c && at + i < 0x4000; i++) ((unsigned char *)b)[i] = memory[at + i]; return i; } }
	return 0; }
'''
AFTER = r'''
static int pass() { vt += 0.001; fill(); CO[0].ok = CO[1].ok = 0; double off[3] = { 0, 0, 0 }; ctl_update_v5(5, 7, vt, off); ll = 0; return CO[0].ok | CO[1].ok << 1; }
int main() {
	for (int i = 0; i < 8000; i++) pass();
	if (pass() != 3) { printf("the controllers were not found\n"); return 1; }
	if (!(CO[0].p[0] < 0 && CO[1].p[0] > 0)) { printf("the hands are swapped\n"); return 1; }
	double search = c5scan_t; int guard = 0;
	while (vt - search < 14.99 && guard++ < 20000) if (pass() != 3) { printf("lost without a reason\n"); return 1; }
	broken[1] = 1;
	while (c5scan_t == search && guard++ < 20000) if (pass() != 1) { printf("the left hand went too\n"); return 1; }
	if (c5scan_t == search) { printf("no search while it was unreadable\n"); return 1; }
	pass(); broken[1] = 0;
	if (pass() != 3) { printf("forgotten by the search\n"); return 1; }
	if (lostn[1] != 1 || lostn[0] || lostflags[1] != 0x83 || lostvalid[1] != 1 || !(lostmax[1] > 0.001 && lostmax[1] < 1)) { printf("counted wrong: %d %x %f\n", (int)lostn[1], lostflags[1], lostmax[1]); return 1; }
	gone[0] = 1;
	for (int i = 0; i < 45000; i++) pass();
	if (c5n != 1) { printf("a controller that is gone stays: %d\n", c5n); return 1; }
	gone[0] = 0; int back = 0;
	for (int i = 0; i < 9000 && !back; i++) back = pass() == 3;
	if (!back) { printf("it did not come back\n"); return 1; }
	printf("controllers stay known through a gap\n"); return 0;
}
'''
source = open('image/src/island/metapose.c', encoding='utf-8').read()
source = re.sub(r'static long sc\(.*?\n', lambda m: 'static long sc(long n, long a, long b, long c, long d, long e, long f) { return fsys(n, a, b, c, d); }\n', source, count=1)
source = re.sub(r'__attribute__\(\(naked.*?\n', '\n', source).replace('typedef unsigned long size_t;', '')
source = re.sub(r'\blong\b(?! long)(?<!long long)', 'long long', source)
with tempfile.TemporaryDirectory() as folder:
    path, program = os.path.join(folder, 'gaps.cpp'), os.path.join(folder, 'gaps.exe')
    open(path, 'w', encoding='utf-8').write('#include <stddef.h>\n' + BEFORE + source + AFTER)
    subprocess.run([clang, '-O1', '-w', '-std=c++17', '-fpermissive', path, '-o', program], check=True)
    done = subprocess.run([program], capture_output=True, text=True, timeout=60)
print(done.stdout.strip())
if done.returncode:
    sys.exit(1)
print('ok')
