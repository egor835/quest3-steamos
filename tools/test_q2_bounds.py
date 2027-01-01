#!/usr/bin/env python3
"""PC check of q2hmd's production room-calibration safety, with the experimental path kept separate:
  python tools/test_q2_bounds.py [driver_q2hmd.cpp]                    # default: production path only
  python tools/test_q2_bounds.py --experimental [driver_q2hmd.cpp]     # compile-time-gated experiment only

Default (production) compiles driver_q2hmd.cpp with the normal production build flags (no experimental define),
mocks shared memory, files, properties and logs, and checks that with a valid-looking /dev/shm/q2room file present:
- no q2room/q2room.session file is opened, read, mmap'd, truncated or written (no runtime activation via files);
- no driver-provided Chaperone/collision geometry or universe property is set or erased, even after Meta/fallback
  pose changes;
- no calibration is claimed (walls come only from the play area chosen in the settings, and with PC VR);
- the compiled production driver object and quest3/prebuilt/driver_q2hmd.so contain no experimental
  q2room strings, and PC VR still gets its frame rate and the plain play area it needs before it connects.

The experimental block is compiled out of production because it is not production-safe (inconsistent standing/setup
transforms, unverified floor, no trustworthy producer, missed relocalisation).  Its old harness runs only with
--experimental, compiling with -DQ2HMD_EXPERIMENTAL_ROOM_CALIBRATION=1 (the gate cannot be enabled by files/env):
- with no valid current-session room calibration the driver publishes no Chaperone JSON and logs "uncalibrated";
- a calibration is accepted only on the current-session token while Meta 6DoF tracking is active;
- the generated chaperone_info JSON has play_area, standing/seated/setup_standing2 transforms and rotated walls;
- malformed, oversized, non-finite, out-of-range and stale calibrations are rejected;
- a Meta pose-stream restart and a switch to the 3DoF fallback invalidate an applied calibration and remove the
  property; writing a new calibration with the new session token recovers; removing the file makes it uncalibrated.
"""
import json, math, os, re, shutil, subprocess, sys, tempfile
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXPERIMENTAL = '--experimental' in sys.argv[1:]
ARGS = [a for a in sys.argv[1:] if a != '--experimental']
DRV = ARGS[0] if ARGS else 'image/src/hmd/driver_q2hmd.cpp'
clang = shutil.which('clang++') or shutil.which('g++') or sys.exit('needs clang++ or g++')

if not EXPERIMENTAL:
    PROD_MOCK = r'''
#include <stddef.h>
extern "C" int strcmp(const char *, const char *);
extern "C" int printf(const char *, ...);
static unsigned char pose_shm[4096], session_shm[4096], room_buf[4096];
static int room_len, room_pos; static bool room_present;
static long long vt = 1000000000000LL;
static const long long RT = 1798545600LL;
static int opens_room, opens_session, opens_pcvr, writes_room, writes_session;
static int reads_room, mmaps_session, truncates_session;
static int prop_writes, prop_chap_sets, prop_chap_erases, prop_uni_sets, prop_uni_erases, prop_rate_sets;
static float prop_rate_value = -1.0f;
extern "C" {
int t_open(const char *p, int flags, ...) {
	if (!strcmp(p, "/dev/shm/q2pose")) return 5;
	if (!strcmp(p, "/dev/shm/q2room")) { opens_room++; if (flags & 3) writes_room++; if (!room_present) return -1; room_pos = 0; return 6; }
	if (!strcmp(p, "/dev/shm/q2room.session")) { opens_session++; if (flags & 3) writes_session++; return 7; }
	if (!strcmp(p, "/var/lib/q2/pcvr")) { opens_pcvr++; return 8; }
	return -1;
}
int t_close(int) { return 0; }
long long t_read(int fd, void *b, unsigned long long n) {
	if (fd == 6) { reads_room++; int left = room_len - room_pos; if (left <= 0) { room_pos = room_len; return 0; }
		int take = (int)n < left ? (int)n : left; for (int i = 0; i < take; i++) ((char *)b)[i] = (char)room_buf[room_pos + i]; room_pos += take; return take; }
	return -1;
}
void *t_mmap(void *, size_t, int, int, int fd, long long) {
	if (fd == 5) return pose_shm;
	if (fd == 7) { mmaps_session++; return session_shm; }
	return (void *)-1;
}
int t_ftruncate(int fd, long long) { if (fd == 7) truncates_session++; return 0; }
int t_nanosleep(const q2ts *t, q2ts *) { vt += t->tv_sec * 1000000000LL + t->tv_nsec; return 0; }
int t_clock(int which, q2ts *t) {
	if (which == 0) { t->tv_sec = RT; t->tv_nsec = 0; }
	else { t->tv_sec = vt / 1000000000LL; t->tv_nsec = vt % 1000000000LL; }
	return 0;
}
int t_pthread(q2thread *, const void *, void *(*)(void *), void *) { return 0; }
int t_sched(int, int, const q2sched *) { return 0; }
}
struct Props : IVRProperties {
	ETrackedPropertyError ReadPropertyBatch(PropertyContainerHandle_t, PropertyRead_t *, uint32_t) override { return TrackedProp_Success; }
	ETrackedPropertyError WritePropertyBatch(PropertyContainerHandle_t, PropertyWrite_t *b, uint32_t n) override {
		for (uint32_t i = 0; i < n; i++) {
			prop_writes++;
			if (b[i].prop == Prop_DriverProvidedChaperoneJson_String) {
				if (b[i].writeType == PropertyWrite_Set) prop_chap_sets++;
				else if (b[i].writeType == PropertyWrite_Erase) prop_chap_erases++;
			} else if (b[i].prop == Prop_CurrentUniverseId_Uint64) {
				if (b[i].writeType == PropertyWrite_Set) prop_uni_sets++;
				else if (b[i].writeType == PropertyWrite_Erase) prop_uni_erases++;
			} else if (b[i].prop == Prop_DisplayAvailableFrameRates_Float_Array && b[i].writeType == PropertyWrite_Set) {
				prop_rate_sets++; if (b[i].pvBuffer) prop_rate_value = *(const float *)b[i].pvBuffer;
			}
		}
		return TrackedProp_Success;
	}
	const char *GetPropErrorNameFromEnum(ETrackedPropertyError) override { return ""; }
	PropertyContainerHandle_t TrackedDeviceToPropertyContainer(TrackedDeviceIndex_t) override { return 1; }
};
static Props props;
struct LogSink : IVRDriverLog { void Log(const char *s) override { printf("LOG|%s", s); } };
static LogSink logsink;
static void put_pose(bool meta, uint32_t ctr, double t) {
	static uint32_t seq = 2;
	volatile uint32_t *s = (volatile uint32_t *)pose_shm;
	seq += 2; *s = seq;
	double *d = (double *)(pose_shm + 8);
	d[0] = 1; d[1] = d[2] = d[3] = 0; d[4] = t; d[5] = d[6] = d[7] = 0;
	double *mp = (double *)(pose_shm + 72); mp[0] = 0.1; mp[1] = 1.6; mp[2] = -0.2;
	double *mv = (double *)(pose_shm + 112); mv[0] = mv[1] = mv[2] = 0;
	*(uint32_t *)(pose_shm + 96) = meta ? 0x4154454d : 0;
	*(uint32_t *)(pose_shm + 100) = ctr;
	*(double *)(pose_shm + 104) = t;
	*(uint32_t *)(pose_shm + 256) = 0; *(uint32_t *)(pose_shm + 384) = 0;
}
static void put_room(const char *s) {
	int n = 0; while (s[n] && n < (int)sizeof room_buf) { room_buf[n] = (unsigned char)s[n]; n++; }
	room_len = n; room_present = true;
}
'''
    PROD_MAIN = r'''
int main() {
	g_log = &logsink; g_props = &props;
	Q2Hmd hm; hm.id = 0; hm.cont = 1;
	// A tempting valid-looking experimental calibration file is present the whole time.
	put_room("q2room 1\nsession 0123456789abcdef\ncenter 0.5 -0.25\nsize 4.2 3.6\nyaw_deg -30\nfloor -0.1\nheight 2.2\nend\n");
	printf("STEP init\n");
	;
	int base_prop = prop_writes;
	put_pose(true, 100, vt * 1e-9); hm.GetPose();
	printf("STEP meta\n"); ;
	put_pose(true, 1, vt * 1e-9); hm.GetPose();
	printf("STEP restart\n"); ;
	put_pose(false, 0, vt * 1e-9); hm.GetPose();
	printf("STEP fallback\n"); ;
	put_pose(true, 50, vt * 1e-9); hm.GetPose();
	printf("STEP meta_again\n"); ;
	printf("COUNTS room_open=%d room_write=%d room_read=%d session_open=%d session_write=%d session_mmap=%d session_trunc=%d\n",
	       opens_room, writes_room, reads_room, opens_session, writes_session, mmaps_session, truncates_session);
	printf("PROPS delta=%d chap_set=%d chap_erase=%d uni_set=%d uni_erase=%d\n",
	       prop_writes - base_prop, prop_chap_sets, prop_chap_erases, prop_uni_sets, prop_uni_erases);
	int pre_pcvr = prop_writes;
	printf("STEP pcvr\n");
	hm.pcvr_props(1);
	printf("PCVR open=%d rate_sets=%d rate=%.3f writes=%d\n", opens_pcvr, prop_rate_sets, prop_rate_value, prop_writes - pre_pcvr);
	return 0;
}
'''
    drv = open(DRV, encoding='utf-8').read()
    if '#if Q2HMD_EXPERIMENTAL_ROOM_CALIBRATION' not in drv:
        sys.exit('driver changed: compile-time room calibration gate not found in ' + DRV)
    if 'ROOM("10.0")' in drv or '4 x 4 m for PC VR' in drv:
        sys.exit('driver still fabricates a room')
    drv = re.sub(r'void \*operator new.*?\n(void operator delete.*?\n)+', '', drv).replace('extern "C" void __cxa_pure_virtual() {}', '')
    drv = re.sub(r'\blong\b(?! long)(?<!long long)', 'long long', drv)
    for a, b in {'open': 't_open', 'close': 't_close', 'read': 't_read', 'mmap': 't_mmap', 'ftruncate': 't_ftruncate',
                 'nanosleep': 't_nanosleep', 'clock_gettime': 't_clock', 'pthread_create': 't_pthread',
                 'sched_setscheduler': 't_sched'}.items():
        drv = re.sub(r'\b%s\(' % a, b + '(', drv)
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, 'bounds_prod.cpp')
        drv_only = os.path.join(d, 'driver_prod_only.cpp')
        obj = os.path.join(d, 'driver_prod_only.o')
        exe = os.path.join(d, 'bounds_prod' + ('.exe' if os.name == 'nt' else ''))
        open(drv_only, 'w', encoding='utf-8').write(drv)
        open(src, 'w', encoding='utf-8').write(drv + '\n' + PROD_MOCK + '\n' + PROD_MAIN)
        # Same production compile: no Q2HMD_EXPERIMENTAL_ROOM_CALIBRATION define.
        subprocess.run([clang, '-O2', '-w', '-std=c++17', '-Iimage/src/hmd', '-c', drv_only, '-o', obj], check=True)
        driver_bytes = open(obj, 'rb').read()
        args = [clang, '-O2', '-w', '-std=c++17', '-Iimage/src/hmd', src, '-o', exe]
        if os.name != 'nt': args.append('-lm')
        subprocess.run(args, check=True)
        r = subprocess.run([exe], capture_output=True, text=True, timeout=60)
        out = r.stdout
    if r.returncode != 0:
        sys.exit((out + r.stderr).strip() or 'production bounds test failed')
    logs, counts, props, pcvr = [], {}, {}, {}
    for line in out.splitlines():
        if line.startswith('LOG|'): logs.append(line[4:])
        elif line.startswith('COUNTS '): counts = dict(kv.split('=') for kv in line.split()[1:])
        elif line.startswith('PROPS '): props = dict(kv.split('=') for kv in line.split()[1:])
        elif line.startswith('PCVR '): pcvr = dict(kv.split('=') for kv in line.split()[1:])
    for k in ('room_open', 'room_write', 'room_read', 'session_open', 'session_write', 'session_mmap', 'session_trunc'):
        assert k in counts and int(counts[k]) == 0, ('production touched q2room/session files', k, counts, out)
    for k in ('delta', 'chap_set', 'chap_erase', 'uni_set', 'uni_erase'):
        assert k in props and int(props[k]) == 0, ('production wrote room/Chaperone properties', k, props, out)
    assert all('calibrated session' not in l for l in logs), logs
    assert all('Guardian' not in l for l in logs), logs
    assert int(pcvr.get('open', 0)) == 1 and int(pcvr.get('rate_sets', 0)) == 1 and abs(float(pcvr.get('rate', -1)) - 72.0) < 1e-3 and int(pcvr.get('writes', 0)) == 3, (pcvr, out)
    needles = (b'q2room', b'q2room_session', b'setup_standing2')   # the play area chosen in the settings and PC VR's box are not from there
    for n in needles:
        assert n not in driver_bytes, ('production driver object contains experimental string', n)
    prebuilt = 'quest3/prebuilt/driver_q2hmd.so'
    if os.path.exists(prebuilt):
        pb = open(prebuilt, 'rb').read()
        for n in needles:
            assert n not in pb, ('production prebuilt contains experimental string', n)
    print('ok: production path ignores /dev/shm/q2room, publishes no walls by itself, PC VR gets its frame rate and play area')
    sys.exit(0)

MOCK = r'''
#include <stddef.h>
extern "C" int strcmp(const char *, const char *);
extern "C" int printf(const char *, ...);
static unsigned char pose_shm[4096], session_shm[4096], room_buf[4096];
static int room_len, room_pos; static bool room_present;
static long long vt = 1000000000000LL;                  // simulated CLOCK_MONOTONIC ns
static const long long RT = 1798545600LL;               // simulated CLOCK_REALTIME s
extern "C" {
int t_open(const char *p, int, ...) {
	if (!strcmp(p, "/dev/shm/q2pose")) return 5;
	if (!strcmp(p, "/dev/shm/q2room")) { if (!room_present) return -1; room_pos = 0; return 6; }
	if (!strcmp(p, "/dev/shm/q2room.session")) return 7;
	return -1;
}
int t_close(int) { return 0; }
long long t_read(int fd, void *b, unsigned long long n) {
	if (fd != 6) return -1;
	int left = room_len - room_pos; if (left <= 0) { room_pos = room_len; return 0; }
	int take = (int)n < left ? (int)n : left;
	for (int i = 0; i < take; i++) ((char *)b)[i] = (char)room_buf[room_pos + i];
	room_pos += take; return take;
}
void *t_mmap(void *, size_t, int, int, int fd, long long) {
	if (fd == 5) return pose_shm;
	if (fd == 7) return session_shm;
	return (void *)-1;
}
int t_ftruncate(int, long long) { return 0; }
int t_nanosleep(const q2ts *t, q2ts *) { vt += t->tv_sec * 1000000000LL + t->tv_nsec; return 0; }
int t_clock(int which, q2ts *t) {
	if (which == 0) { t->tv_sec = RT; t->tv_nsec = 0; }
	else { t->tv_sec = vt / 1000000000LL; t->tv_nsec = vt % 1000000000LL; }
	return 0;
}
int t_pthread(q2thread *, const void *, void *(*)(void *), void *) { return 0; }
int t_sched(int, int, const q2sched *) { return 0; }
}
static char prop_json[8192]; static bool prop_json_set, prop_universe_set;
static int prop_json_sets, prop_json_erases; static uint64_t prop_universe;
struct Props : IVRProperties {
	ETrackedPropertyError ReadPropertyBatch(PropertyContainerHandle_t, PropertyRead_t *, uint32_t) override { return TrackedProp_Success; }
	ETrackedPropertyError WritePropertyBatch(PropertyContainerHandle_t, PropertyWrite_t *b, uint32_t n) override {
		for (uint32_t i = 0; i < n; i++) {
			if (b[i].prop == Prop_DriverProvidedChaperoneJson_String) {
				if (b[i].writeType == PropertyWrite_Set) {
					const char *s = (const char *)b[i].pvBuffer; int k = 0;
					while (s && s[k] && k < (int)sizeof prop_json - 1) { prop_json[k] = s[k]; k++; }
					prop_json[k] = 0; prop_json_set = true; prop_json_sets++;
					printf("SET_JSON %s\n", prop_json);
				} else if (b[i].writeType == PropertyWrite_Erase) {
					prop_json_set = false; prop_json[0] = 0; prop_json_erases++;
				}
			} else if (b[i].prop == Prop_CurrentUniverseId_Uint64) {
				if (b[i].writeType == PropertyWrite_Set) { prop_universe = *(uint64_t *)b[i].pvBuffer; prop_universe_set = true; }
				else if (b[i].writeType == PropertyWrite_Erase) prop_universe_set = false;
			}
		}
		return TrackedProp_Success;
	}
	const char *GetPropErrorNameFromEnum(ETrackedPropertyError) override { return ""; }
	PropertyContainerHandle_t TrackedDeviceToPropertyContainer(TrackedDeviceIndex_t) override { return 1; }
};
static Props props;
struct LogSink : IVRDriverLog { void Log(const char *s) override { printf("LOG|%s", s); } };
static LogSink logsink;

static void put_pose(bool meta, uint32_t ctr, double t) {
	static uint32_t seq = 2;
	volatile uint32_t *s = (volatile uint32_t *)pose_shm;
	seq += 2; *s = seq;                                  // stable even sequence
	double *d = (double *)(pose_shm + 8);
	d[0] = 1; d[1] = d[2] = d[3] = 0; d[4] = t; d[5] = d[6] = d[7] = 0;
	double *mp = (double *)(pose_shm + 72); mp[0] = 0.1; mp[1] = 1.6; mp[2] = -0.2;
	double *mv = (double *)(pose_shm + 112); mv[0] = mv[1] = mv[2] = 0;
	*(uint32_t *)(pose_shm + 96) = meta ? 0x4154454d : 0;   // 'META'
	*(uint32_t *)(pose_shm + 100) = ctr;
	*(double *)(pose_shm + 104) = t;
	*(uint32_t *)(pose_shm + 256) = 0; *(uint32_t *)(pose_shm + 384) = 0;
}
static void put_room(const char *s, int n = -1) {
	if (n < 0) { n = 0; while (s[n]) n++; }
	if (n > (int)sizeof room_buf) n = (int)sizeof room_buf;
	for (int i = 0; i < n; i++) room_buf[i] = (unsigned char)s[i];
	room_len = n; room_present = true;
}
static void room_parts(const char *tok, const char *cx, const char *cz, const char *w, const char *d,
                       const char *yaw, const char *floor, const char *h) {
	char s[1024];
	snprintf(s, sizeof s, "q2room 1\nsession %s\ncenter %s %s\nsize %s %s\nyaw_deg %s\nfloor %s\nheight %s\nend\n",
	         tok, cx, cz, w, d, yaw, floor, h);
	put_room(s);
}
static void clear_room() { room_present = false; room_len = 0; }
static void get_session(char *tok, int tcap, char *src, int scap) {
	tok[0] = 0; src[0] = 0;
	const char *p = (const char *)session_shm;
	while (*p) {
		if (!strncmp(p, "session ", 8) || !strncmp(p, "source ", 7)) {
			bool is_tok = !strncmp(p, "session ", 8);
			const char *q = p + (is_tok ? 8 : 7);
			int k = 0, cap = is_tok ? tcap : scap;
			char *o = is_tok ? tok : src;
			while (*q && *q != '\n' && *q != '\r' && k < cap - 1) o[k++] = *q++;
			o[k] = 0;
		}
		while (*p && *p != '\n') p++;
		if (*p == '\n') p++;
	}
}
static void print_session(const char *tag) {
	char tok[32], src[32]; get_session(tok, sizeof tok, src, sizeof src);
	printf("SESSION %s %s %s\n", tag, src[0] ? src : "?", tok[0] ? tok : "?");
}
static void check(Q2Hmd &hm, const char *tag) {
	hm.RoomPoll();
	printf("CHECK %s set=%d universe=%d reason=%s\n", tag, prop_json_set ? 1 : 0, prop_universe_set ? 1 : 0, hm.room_reason);
	if (prop_json_set) printf("JSON %s %s\n", tag, prop_json);
}
'''
# strncmp is used in the harness only; host libc provides it and snprintf is already declared by the driver.
MOCK = MOCK.replace('#include <stddef.h>', '#include <stddef.h>\nextern "C" int strncmp(const char *, const char *, size_t);')

MAIN = r'''
int main() {
	g_log = &logsink; g_props = &props;
	Q2Hmd hm; hm.id = 0; hm.cont = 1;

	printf("STEP init\n");
	hm.RoomInit();
	print_session("init");
	check(hm, "init");
	char tok0[32], src0[32]; get_session(tok0, sizeof tok0, src0, sizeof src0);
	room_parts(tok0, "0", "0", "4", "3", "0", "0", "2.4");
	check(hm, "none_source_with_token");

	printf("STEP meta\n");
	put_pose(true, 100, vt * 1e-9);
	hm.GetPose();
	check(hm, "meta_missing");
	print_session("meta1");
	char tok1[32], src1[32]; get_session(tok1, sizeof tok1, src1, sizeof src1);

	room_parts(tok1, "0", "0", "4", "3", "0", "0", "2.4");
	check(hm, "geom_axis");
	room_parts(tok1, "0", "0", "4", "3", "90", "0", "2.4");
	check(hm, "geom_rot90");
	room_parts(tok1, "0.5", "-0.25", "4.2", "3.6", "-30", "-0.1", "2.2");
	check(hm, "geom_offset");

	// ---- invalid / rejected inputs (property must be removed and never trusted) ----
	struct { const char *tag, *text; } inv[] = {
		{ "stale_token", "q2room 1\nsession 0000000000000000\ncenter 0 0\nsize 4 3\nyaw_deg 0\nfloor 0\nheight 2.4\nend\n" },
		{ "bad_header", "q2room 2\nsession TOK\ncenter 0 0\nsize 4 3\nyaw_deg 0\nfloor 0\nheight 2.4\nend\n" },
		{ "bad_token_char", "q2room 1\nsession 00000000000000zz\ncenter 0 0\nsize 4 3\nyaw_deg 0\nfloor 0\nheight 2.4\nend\n" },
		{ "missing_end", "q2room 1\nsession TOK\ncenter 0 0\nsize 4 3\nyaw_deg 0\nfloor 0\nheight 2.4\n" },
		{ "truncated", "q2room 1\nsession TOK\ncenter 0 0\nsize 4 3\nyaw_deg 0\nfloor 0\n" },
		{ "data_after_end", "q2room 1\nsession TOK\ncenter 0 0\nsize 4 3\nyaw_deg 0\nfloor 0\nheight 2.4\nend\nx\n" },
		{ "extra_field", "q2room 1\nsession TOK\ncenter 0 0\nsize 4 3\nyaw_deg 0\nfloor 0\nheight 2.4\nextra 1\nend\n" },
		{ "nan_width", "q2room 1\nsession TOK\ncenter 0 0\nsize nan 3\nyaw_deg 0\nfloor 0\nheight 2.4\nend\n" },
		{ "inf_floor", "q2room 1\nsession TOK\ncenter 0 0\nsize 4 3\nyaw_deg 0\nfloor inf\nheight 2.4\nend\n" },
		{ "exponent", "q2room 1\nsession TOK\ncenter 0 0\nsize 4 3\nyaw_deg 0\nfloor 0e0\nheight 2.4\nend\n" },
		{ "neg_width", "q2room 1\nsession TOK\ncenter 0 0\nsize -4 3\nyaw_deg 0\nfloor 0\nheight 2.4\nend\n" },
		{ "zero_depth", "q2room 1\nsession TOK\ncenter 0 0\nsize 4 0\nyaw_deg 0\nfloor 0\nheight 2.4\nend\n" },
		{ "width_high", "q2room 1\nsession TOK\ncenter 0 0\nsize 30.5 3\nyaw_deg 0\nfloor 0\nheight 2.4\nend\n" },
		{ "width_low", "q2room 1\nsession TOK\ncenter 0 0\nsize 0.49 3\nyaw_deg 0\nfloor 0\nheight 2.4\nend\n" },
		{ "depth_high", "q2room 1\nsession TOK\ncenter 0 0\nsize 4 30.5\nyaw_deg 0\nfloor 0\nheight 2.4\nend\n" },
		{ "height_low", "q2room 1\nsession TOK\ncenter 0 0\nsize 4 3\nyaw_deg 0\nfloor 0\nheight 0.4\nend\n" },
		{ "height_high", "q2room 1\nsession TOK\ncenter 0 0\nsize 4 3\nyaw_deg 0\nfloor 0\nheight 10.5\nend\n" },
		{ "floor_low", "q2room 1\nsession TOK\ncenter 0 0\nsize 4 3\nyaw_deg 0\nfloor -2.1\nheight 2.4\nend\n" },
		{ "floor_high", "q2room 1\nsession TOK\ncenter 0 0\nsize 4 3\nyaw_deg 0\nfloor 1.3\nheight 2.4\nend\n" },
		{ "yaw_high", "q2room 1\nsession TOK\ncenter 0 0\nsize 4 3\nyaw_deg 181\nfloor 0\nheight 2.4\nend\n" },
		{ "centre_high", "q2room 1\nsession TOK\ncenter 31 0\nsize 4 3\nyaw_deg 0\nfloor 0\nheight 2.4\nend\n" },
		{ "missing_yaw", "q2room 1\nsession TOK\ncenter 0 0\nsize 4 3\nfloor 0\nheight 2.4\nend\n" },
	};
	for (int i = 0; i < (int)(sizeof inv / sizeof inv[0]); i++) {
		char text[1024]; int k = 0;
		for (const char *p = inv[i].text; *p && k < (int)sizeof text - 1; p++) {
			if (p[0] == 'T' && p[1] == 'O' && p[2] == 'K') { for (int j = 0; tok1[j] && k < (int)sizeof text - 1; j++) text[k++] = tok1[j]; p += 2; }
			else text[k++] = *p;
		}
		text[k] = 0; put_room(text, k);
		char tag[64]; snprintf(tag, sizeof tag, "inv_%s", inv[i].tag);
		printf("STEP %s\n", tag);
		check(hm, tag);
	}
	// oversized file
	{
		static char big[3000]; for (int i = 0; i < 2999; i++) big[i] = 'a'; big[2999] = 0;
		put_room(big, 2999); printf("STEP inv_oversize\n"); check(hm, "inv_oversize");
	}
	// valid again
	room_parts(tok1, "0", "0", "4", "3", "0", "0", "2.4");
	printf("STEP recovered_valid\n"); check(hm, "recovered_valid");

	// ---- Meta pose-stream restart resets the tracking origin session ----
	printf("STEP meta_restart\n");
	put_pose(true, 1, vt * 1e-9);
	hm.GetPose();
	check(hm, "stale_after_meta_restart");
	print_session("meta2");
	char tok2[32], src2[32]; get_session(tok2, sizeof tok2, src2, sizeof src2);
	printf("TOKEN_CHANGED %d\n", strcmp(tok1, tok2) != 0);
	room_parts(tok1, "0", "0", "4", "3", "0", "0", "2.4");
	check(hm, "old_token_after_restart");
	room_parts(tok2, "0", "0", "4", "3", "0", "0", "2.4");
	check(hm, "recovered_new_token");

	// ---- switch to 3DoF fallback: no positional room frame, calibration invalidated ----
	printf("STEP fallback\n");
	put_pose(false, 0, vt * 1e-9);
	hm.GetPose();
	check(hm, "fallback_source");
	print_session("fallback");
	char tok3[32], src3[32]; get_session(tok3, sizeof tok3, src3, sizeof src3);
	room_parts(tok3, "0", "0", "4", "3", "0", "0", "2.4");
	check(hm, "fallback_with_token");

	// ---- back to Meta with a new stream, then remove the calibration file ----
	printf("STEP meta_again\n");
	put_pose(true, 50, vt * 1e-9);
	hm.GetPose();
	hm.RoomPoll();
	char tok4[32], src4[32]; get_session(tok4, sizeof tok4, src4, sizeof src4);
	room_parts(tok4, "0.5", "-0.25", "4.2", "3.6", "-30", "-0.1", "2.2");
	check(hm, "meta_again_valid");
	clear_room();
	printf("STEP missing_after_valid\n");
	check(hm, "missing_after_valid");
	printf("COUNTS sets=%d erases=%d\n", prop_json_sets, prop_json_erases);
	printf("FINAL_SRC %s %s\n", src0, src3);
	return 0;
}
'''
drv = open(DRV, encoding='utf-8').read()
if 'k_room_calib_path' not in drv or 'RoomPoll' not in drv: sys.exit('driver changed: room calibration code not found in ' + DRV)
if 'ROOM("10.0")' in drv or '4 x 4 m for PC VR' in drv: sys.exit('driver still fabricates a room')
drv = re.sub(r'void \*operator new.*?\n(void operator delete.*?\n)+', '', drv).replace('extern "C" void __cxa_pure_virtual() {}', '')
drv = re.sub(r'\blong\b(?! long)(?<!long long)', 'long long', drv)
for a, b in {'open': 't_open', 'close': 't_close', 'read': 't_read', 'mmap': 't_mmap', 'ftruncate': 't_ftruncate',
             'nanosleep': 't_nanosleep', 'clock_gettime': 't_clock', 'pthread_create': 't_pthread',
             'sched_setscheduler': 't_sched'}.items():
    drv = re.sub(r'\b%s\(' % a, b + '(', drv)

with tempfile.TemporaryDirectory() as d:
    src = os.path.join(d, 'bounds.cpp')
    exe = os.path.join(d, 'bounds' + ('.exe' if os.name == 'nt' else ''))
    open(src, 'w', encoding='utf-8').write(drv + '\n' + MOCK + '\n' + MAIN)
    args = [clang, '-O1', '-w', '-std=c++17', '-DQ2HMD_EXPERIMENTAL_ROOM_CALIBRATION=1', '-Iimage/src/hmd', src, '-o', exe]
    if os.name != 'nt': args.append('-lm')
    subprocess.run(args, check=True)
    r = subprocess.run([exe], capture_output=True, text=True, timeout=60)
out = r.stdout
if r.returncode != 0:
    sys.exit((out + r.stderr).strip() or 'bounds test failed')

checks, jsons, logs, sessions = {}, {}, [], {}
for line in out.splitlines():
    if line.startswith('STEP '):
        pass
    elif line.startswith('SESSION '):
        f = line.split(); sessions[f[1]] = (f[2], f[3])
    elif line.startswith('CHECK '):
        tag = line.split()[1]; setv = 'set=1' in line and 'universe=1' in line
        checks[tag] = (setv, line)
    elif line.startswith('JSON '):
        f = line.split(' ', 2); jsons[f[1]] = f[2]
    elif line.startswith('LOG|'):
        logs.append(line[4:])
    elif line.startswith('COUNTS '):
        counts = dict(kv.split('=') for kv in line.split()[1:])
    elif line.startswith('TOKEN_CHANGED '):
        token_changed = line.split()[1] == '1'
    elif line.startswith('FINAL_SRC '):
        final_src = line.split()[1:]

def reason(tag):
    return checks[tag][1].split('reason=', 1)[1]
def assert_rejected(tag, needle):
    assert tag in checks, (tag, 'missing check')
    ok, line = checks[tag]
    assert not ok, (tag, 'property should not be set:', line)
    assert 'uncalibrated' in reason(tag), (tag, 'missing uncalibrated:', line)
    assert needle in reason(tag), (tag, 'reason missing %r:' % needle, reason(tag))

# no fabricated room / uncalibrated at start and with no valid source
for tag in ('init', 'none_source_with_token', 'meta_missing'):
    ok, line = checks[tag]
    assert not ok, (tag, line)
    assert 'uncalibrated' in reason(tag), (tag, line)
assert sessions['init'][0] == 'none', sessions
assert sessions['meta1'][0] == 'meta6dof', sessions
assert sessions['init'][1] != sessions['meta1'][1], sessions

# geometry: parse and check every generated JSON
def expected_geometry(cx, cz, w, d, yaw_deg, floor_y, h):
    th = math.radians(yaw_deg)
    co, si = math.cos(th), math.sin(th)
    local = [(-w/2, -d/2), (-w/2, d/2), (w/2, d/2), (w/2, -d/2)]
    corners = [(co*x + si*z, -si*x + co*z) for x, z in local]  # relative to room centre
    quads = []
    for i in range(4):
        a, b = corners[i], corners[(i+1) % 4]
        quads.append([[a[0], 0.0, a[1]], [a[0], h, a[1]], [b[0], h, b[1]], [b[0], 0.0, b[1]]])
    return quads

def close(a, b, tol=2e-5):
    return abs(a - b) <= tol

def check_json(tag, cx, cz, w, d, yaw_deg, floor_y, h):
    assert tag in jsons, (tag, 'missing JSON')
    j = json.loads(jsons[tag])
    assert j['jsonid'] == 'chaperone_info' and j['version'] == 5, j
    assert len(j['universes']) == 1, j
    u = j['universes'][0]
    assert str(u['universeID']) == '440', u.get('universeID')
    assert re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', u['time']), u.get('time')
    assert close(u['play_area'][0], w) and close(u['play_area'][1], d), u['play_area']
    def vec(v, ex):
        assert len(v) == 3 and all(close(v[i], ex[i]) for i in range(3)), (v, ex)
    vec(u['standing']['translation'], [0.0, -floor_y, 0.0]); assert u['standing']['yaw'] == 0.0
    vec(u['seated']['translation'], [0.0, -1.6, 0.0]); assert u['seated']['yaw'] == 0.0
    vec(u['setup_standing2']['translation'], [-cx, -floor_y, -cz]); assert u['setup_standing2']['yaw'] == 0.0
    quads = expected_geometry(cx, cz, w, d, yaw_deg, floor_y, h)
    cb = u['collision_bounds']
    assert len(cb) == 4, len(cb)
    for qi, (got, want) in enumerate(zip(cb, quads)):
        assert len(got) == 4, (qi, got)
        for vi, (gv, wv) in enumerate(zip(got, want)):
            assert len(gv) == 3 and all(close(gv[k], wv[k]) for k in range(3)), (tag, qi, vi, gv, wv)
        # every wall is a vertical plane: its x/z points are collinear (two distinct corners)
        pts = {(round(v[0], 4), round(v[2], 4)) for v in got}
        assert len(pts) == 2, (tag, qi, pts)
    return j

check_json('geom_axis', 0.0, 0.0, 4.0, 3.0, 0.0, 0.0, 2.4)
check_json('geom_rot90', 0.0, 0.0, 4.0, 3.0, 90.0, 0.0, 2.4)
check_json('geom_offset', 0.5, -0.25, 4.2, 3.6, -30.0, -0.1, 2.2)

# invalid inputs rejected with specific reasons and no property set
assert checks['geom_axis'][0] and checks['geom_axis'][1].find('universe=1') >= 0
for tag in ('inv_stale_token', 'inv_bad_header', 'inv_bad_token_char', 'inv_missing_end', 'inv_truncated',
            'inv_data_after_end', 'inv_extra_field', 'inv_nan_width', 'inv_inf_floor', 'inv_exponent',
            'inv_neg_width', 'inv_zero_depth', 'inv_width_high', 'inv_width_low', 'inv_depth_high',
            'inv_height_low', 'inv_height_high', 'inv_floor_low', 'inv_floor_high', 'inv_yaw_high',
            'inv_centre_high', 'inv_missing_yaw', 'inv_oversize'):
    ok, line = checks[tag]
    assert not ok, (tag, line)
    assert 'uncalibrated' in reason(tag), (tag, line)
    assert ('invalid calibration' in reason(tag) or 'stale calibration' in reason(tag) or 'too large' in reason(tag)), (tag, line)

# recovery, stale session, fallback, removal
assert checks['recovered_valid'][0], checks['recovered_valid']
check_json('recovered_valid', 0.0, 0.0, 4.0, 3.0, 0.0, 0.0, 2.4)
assert not checks['stale_after_meta_restart'][0], checks['stale_after_meta_restart']
assert 'uncalibrated' in reason('stale_after_meta_restart') and 'stale calibration session' in reason('stale_after_meta_restart'), checks['stale_after_meta_restart']
assert token_changed, 'Session token did not rotate after Meta pose-stream restart'
assert sessions['meta1'][1] != sessions['meta2'][1], sessions
assert not checks['old_token_after_restart'][0] and 'stale calibration session' in reason('old_token_after_restart')
assert checks['recovered_new_token'][0], checks['recovered_new_token']
check_json('recovered_new_token', 0.0, 0.0, 4.0, 3.0, 0.0, 0.0, 2.4)
assert not checks['fallback_source'][0] and '3DoF fallback' in reason('fallback_source') and 'uncalibrated' in reason('fallback_source'), checks['fallback_source']
assert sessions['fallback'][0] == 'fallback3dof', sessions
assert not checks['fallback_with_token'][0] and '3DoF fallback' in reason('fallback_with_token'), checks['fallback_with_token']
assert checks['meta_again_valid'][0], checks['meta_again_valid']
check_json('meta_again_valid', 0.5, -0.25, 4.2, 3.6, -30.0, -0.1, 2.2)
assert not checks['missing_after_valid'][0] and 'uncalibrated' in reason('missing_after_valid'), checks['missing_after_valid']
assert 'no current-session calibration' in reason('missing_after_valid')

# property erases actually happened when stale / invalid / missing
assert int(counts['sets']) == 6, counts
assert int(counts['erases']) >= 3, counts
# logs: explicit uncalibrated and honest Chaperone wording, never called Guardian as our boundary
assert any('uncalibrated' in l for l in logs), logs
assert any('SteamVR Chaperone' in l and 'not Meta Guardian' in l for l in logs), logs
assert any('no tracking pose yet' in l for l in logs), logs
for l in logs:
    if 'Guardian' in l: assert 'not Meta Guardian' in l, l
src_text = open(DRV, encoding='utf-8').read()
assert 'room calibration: uncalibrated' in src_text or 'uncalibrated:' in src_text
print('experimental bounds geometry ok; rejected invalid/stale/fallback inputs; uncalibrated logs and session rotation ok')
print('ok (experimental only; not production-safe)')
