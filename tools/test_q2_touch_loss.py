#!/usr/bin/env python3
"""PC check of Touch controller loss and recovery in driver_q2hmd: python tools/test_q2_touch_loss.py [driver_q2hmd.cpp]
Compiles the driver for this computer with mocked shared memory, host and input, streams live controller motion
(orientation, position and held trigger/grip/stick/A/stick-click), stops the q2ctl updates as when a controller drops
off, and checks that a held trigger survives the 0.5 s between two packets of a controller at rest and that stale
trigger/stick/buttons and held tracking are released after 2 s, then checks that a reconnected controller reports the new controls and moves again.  A second pass keeps Meta's
controller tracking live while only q2ctl (the button feed) stops, as on a headset with Meta owning tracking."""
import os, re, shutil, subprocess, sys, tempfile
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DRV = sys.argv[1] if len(sys.argv) > 1 else 'image/src/hmd/driver_q2hmd.cpp'
clang = shutil.which('clang++') or shutil.which('g++') or sys.exit('needs clang++ or g++')

MOCK = r'''
#include <stddef.h>
extern "C" int strcmp(const char *, const char *);
extern "C" int printf(const char *, ...);
extern "C" double sin(double);
extern "C" double cos(double);
static unsigned char ctlshm[4096];
static long long vt = 1000000000LL;
static unsigned ctlseq = 2;
extern "C" {
int t_open(const char *p, int, ...) { (void)p; return -1; }
int t_close(int) { return 0; }
long long t_read(int, void *, unsigned long long) { return -1; }
void *t_mmap(void *, size_t, int, int, int, long long) { return ctlshm; }
int t_ftruncate(int, long long) { return 0; }
int t_nanosleep(const q2ts *t, q2ts *) { vt += t->tv_sec * 1000000000LL + t->tv_nsec; return 0; }
int t_clock(int, q2ts *t) { t->tv_sec = vt / 1000000000LL; t->tv_nsec = vt % 1000000000LL; return 0; }
int t_pthread(q2thread *, const void *, void *(*)(void *), void *) { return 0; }
int t_sched(int, int, const q2sched *) { return 0; }
}
struct Host : IVRServerDriverHost {
	DriverPose_t last; int poses = 0;
	bool TrackedDeviceAdded(const char *, ETrackedDeviceClass, ITrackedDeviceServerDriver *) override { return true; }
	void TrackedDevicePoseUpdated(uint32_t, const DriverPose_t &p, uint32_t) override { last = p; poses++; }
	void VsyncEvent(double) override {}
	void VendorSpecificEvent(uint32_t, EVREventType, const VREvent_Data_t &, double) override {}
	bool IsExiting() override { return false; }
	bool PollNextEvent(VREvent_t *, uint32_t) override { return false; }
	void GetRawTrackedDevicePoses(float, TrackedDevicePose_t *, uint32_t) override {}
	void RequestRestart(const char *, const char *, const char *, const char *) override {}
	uint32_t GetFrameTimings(Compositor_FrameTiming *, uint32_t) override { return 0; }
	void SetDisplayEyeToHead(uint32_t, const HmdMatrix34_t &, const HmdMatrix34_t &) override {}
	void SetDisplayProjectionRaw(uint32_t, const HmdRect2_t &, const HmdRect2_t &) override {}
	void SetRecommendedRenderTargetSize(uint32_t, uint32_t, uint32_t) override {}
};
static Host host;
struct In : IVRDriverInput {
	float val[64];
	EVRInputError CreateBooleanComponent(PropertyContainerHandle_t, const char *, VRInputComponentHandle_t *) override { return VRInputError_None; }
	EVRInputError UpdateBooleanComponent(VRInputComponentHandle_t h, bool b, double) override { if (h < 64) val[h] = b ? 1.0f : 0.0f; return VRInputError_None; }
	EVRInputError CreateScalarComponent(PropertyContainerHandle_t, const char *, VRInputComponentHandle_t *, EVRScalarType, EVRScalarUnits) override { return VRInputError_None; }
	EVRInputError UpdateScalarComponent(VRInputComponentHandle_t h, float f, double) override { if (h < 64) val[h] = f; return VRInputError_None; }
	EVRInputError CreateHapticComponent(PropertyContainerHandle_t, const char *, VRInputComponentHandle_t *) override { return VRInputError_None; }
	EVRInputError CreateSkeletonComponent(PropertyContainerHandle_t, const char *, const char *, const char *, EVRSkeletalTrackingLevel, const VRBoneTransform_t *, uint32_t, VRInputComponentHandle_t *) override { return VRInputError_None; }
	EVRInputError UpdateSkeletonComponent(VRInputComponentHandle_t, EVRSkeletalMotionRange, const VRBoneTransform_t *, uint32_t) override { return VRInputError_None; }
	EVRInputError CreatePoseComponent(PropertyContainerHandle_t, const char *, VRInputComponentHandle_t *) override { return VRInputError_None; }
	EVRInputError UpdatePoseComponent(VRInputComponentHandle_t, const HmdMatrix34_t *, double) override { return VRInputError_None; }
	EVRInputError CreateEyeTrackingComponent(PropertyContainerHandle_t, const char *, VRInputComponentHandle_t *) override { return VRInputError_None; }
	EVRInputError UpdateEyeTrackingComponent(VRInputComponentHandle_t, const VREyeTrackingData_t *, double) override { return VRInputError_None; }
};
static In inp;
enum { C_TV, C_TT, C_SX, C_SY, C_AC, C_BC, C_AT, C_BT, C_KC, C_KT, C_GV, NC };
static const char *codes[NC] = { "tv", "tt", "sx", "sy", "ac", "bc", "at", "bt", "kc", "kt", "gv" };
static void init_ctl(Q2Ctl &d, int slot, int base) {
	d.id = (uint32_t)slot; d.cont = 0; d.lastbatt = 50; d.nc = NC;
	for (int i = 0; i < NC; i++) {
		int j = 0; for (; j < 5 && codes[i][j]; j++) d.code[i][j] = codes[i][j];
		d.code[i][j] = 0; d.ch[i] = base + i; d.last[i] = -9;
	}
}
static void put_ctl(int slot, double cnt, double qw, double qx, double qy, double qz,
                    double trig, double grip, double sx, double sy, double btn, double touch) {
	volatile double *d = (volatile double *)(ctlshm + 8 + slot * 128);
	ctlseq += 1; *(volatile unsigned *)ctlshm = ctlseq | 1u;   // odd: writer in the middle of an update
	d[0] = cnt; d[1] = qw; d[2] = qx; d[3] = qy; d[4] = qz;
	d[5] = 0.2; d[6] = 1.0; d[7] = -0.1;
	d[8] = trig; d[9] = grip; d[10] = sx; d[11] = sy; d[12] = btn; d[13] = touch; d[14] = 50; d[15] = 0;
	ctlseq += 1; *(volatile unsigned *)ctlshm = ctlseq;
}
static void zero_ctl(void) { for (int i = 0; i < 4096; i++) ctlshm[i] = 0; ctlseq = 2; *(volatile unsigned *)ctlshm = ctlseq; }
static void aim(double a, double *w, double *x, double *y, double *z) {
	*w = cos(a * 0.5); *x = 0.15 * sin(a * 0.7); *y = sin(a * 0.5); *z = 0.1 * sin(a * 0.3);
}
static int near(float v, double want) { double d = v - want; return d < 1e-3 && d > -1e-3; }
static int all_released(const In &in, int base) {
	for (int i = 0; i < NC; i++) if (in.val[base + i] < -1e-6f || in.val[base + i] > 1e-6f) return 0;
	return 1;
}
static int held_controls(const In &in, int base) {
	return near(in.val[base + C_TV], 0.8) && near(in.val[base + C_SX], 0.5) && near(in.val[base + C_SY], -0.4) &&
	       near(in.val[base + C_AC], 1) && near(in.val[base + C_KC], 1) && near(in.val[base + C_TT], 1) &&
	       near(in.val[base + C_GV], 0.6);
}
static double dist(const DriverPose_t &a, const DriverPose_t &b) {
	double s = 0; for (int i = 0; i < 3; i++) { double d = a.vecPosition[i] - b.vecPosition[i]; s += d * d; }
	double q = a.qRotation.w * b.qRotation.w + a.qRotation.x * b.qRotation.x + a.qRotation.y * b.qRotation.y + a.qRotation.z * b.qRotation.z;
	if (q < 0) q = -q; if (q > 1) q = 1;
	return __builtin_sqrt(s) + (1 - q);
}
static void tick(Q2Ctl &d, const double qh[4], const double hp[3]) { vt += 2000000LL; d.Update(qh, hp); }
static void meta_pose(int slot, int tickn) {
	double a = 0.015 * tickn, qw, qx, qy, qz; aim(a, &qw, &qx, &qy, &qz);
	double *m = g_mctl[slot];
	m[1] = qw; m[2] = qx; m[3] = qy; m[4] = qz;
	m[5] = 0.25 + 0.002 * tickn; m[6] = 1.25 + 0.001 * tickn; m[7] = -0.45 + 0.0005 * tickn;
	m[8] = 0.3; m[9] = 0.1; m[10] = 0.0; m[11] = 0.0; m[12] = 0.8; m[13] = 0.0;
}
int main() {
	g_host = &host; g_input = &inp; g_ctl = (volatile uint32_t *)ctlshm;
	double qh[4] = { 1, 0, 0, 0 }, hp[3] = { 0, 1.6, 0 };
	// ---- own tracking: q2headtrack pose + buttons in q2ctl ----
	zero_ctl();
	Q2Ctl own(0); init_ctl(own, 0, 1);
	double cnt = 0, qw, qx, qy, qz;
	DriverPose_t early = {};
	for (int t = 0; t < 140; t++) {
		if (t % 10 == 0) {
			double a = 0.12 * (t / 10); cnt += 1; aim(a, &qw, &qx, &qy, &qz);
			put_ctl(0, cnt, qw, qx, qy, qz, 0.8, 0.6, 0.5, -0.4, 1 | 4, 1 | 4 | 8);
		}
		tick(own, qh, hp);
		if (t == 5) {
			if (!held_controls(inp, 1)) { printf("own live controls missing at t=%d\n", t); return 1; }
		}
		if (t == 15) early = host.last;
		if (t == 105) {   // unchanged q2ctl counter for 5 ticks (20 ms) since the last packet: still live
			if (!held_controls(inp, 1)) { printf("own controls dropped during a short packet gap\n"); return 1; }
			if (!host.last.poseIsValid || !host.last.deviceIsConnected || host.last.result != TrackingResult_Running_OK) {
				printf("own tracking invalid while live\n"); return 1;
			}
		}
	}
	if (!host.last.poseIsValid || !held_controls(inp, 1)) { printf("own live state wrong\n"); return 1; }
	if (dist(host.last, early) < 1e-4) { printf("own live pose did not move\n"); return 1; }
	DriverPose_t before_loss = host.last;
	// stop q2ctl updates with trigger/stick/buttons still held on the last values
	for (int t = 0; t < 300; t++) tick(own, qh, hp);   // a controller that lies still sends 2 packets a second
	if (!held_controls(inp, 1)) { printf("own controls dropped within 600 ms (normal packet gap at rest)\n"); return 1; }
	int released_at = -1, invalid_at = -1;
	for (int t = 1; t <= 1100; t++) {
		tick(own, qh, hp);
		if (released_at < 0 && all_released(inp, 1)) released_at = t;
		if (invalid_at < 0 && (!host.last.poseIsValid || !host.last.deviceIsConnected || host.last.result != TrackingResult_Running_OK)) invalid_at = t;
	}
	if (released_at < 0 || released_at > 1000) { printf("own stale controls not released promptly: %d ticks\n", released_at); return 1; }
	if (invalid_at < 0 || invalid_at > 1000) { printf("own stale tracking not invalid promptly: %d ticks\n", invalid_at); return 1; }
	if (!all_released(inp, 1) || host.last.poseIsValid || host.last.deviceIsConnected || host.last.result == TrackingResult_Running_OK) {
		printf("own loss state wrong\n"); return 1;
	}
	DriverPose_t lost = host.last;
	// reconnect with live motion and different controls (B held, trigger/stick small, A released)
	DriverPose_t rec0 = {};
	for (int t = 0; t < 120; t++) {
		if (t % 10 == 0) {
			double a = 1.5 + 0.12 * (t / 10); cnt += 1; aim(a, &qw, &qx, &qy, &qz);
			put_ctl(0, cnt, qw, qx, qy, qz, 0.2, 0.1, -0.6, 0.3, 2, 2);
		}
		tick(own, qh, hp);
		if (t == 15) rec0 = host.last;
	}
	if (!host.last.poseIsValid || !host.last.deviceIsConnected || host.last.result != TrackingResult_Running_OK) {
		printf("own tracking did not recover\n"); return 1;
	}
	if (!near(inp.val[1 + C_TV], 0.2) || !near(inp.val[1 + C_SX], -0.6) || !near(inp.val[1 + C_AC], 0) ||
	    !near(inp.val[1 + C_BC], 1) || !near(inp.val[1 + C_KC], 0)) {
		printf("own controls did not recover to the new state\n"); return 1;
	}
	if (dist(host.last, lost) < 1e-4 || dist(host.last, before_loss) < 1e-4 || dist(host.last, rec0) < 1e-4) {
		printf("own recovery pose stuck at the old pose\n"); return 1;
	}

	// ---- Meta tracking live + q2ctl only carries Touch buttons (q2ctlinput) ----
	zero_ctl(); g_mctl_ok[1] = true;
	Q2Ctl meta(1); init_ctl(meta, 1, 21);
	int mt = 0;
	double mcnt = 0;
	for (int t = 0; t < 140; t++, mt++) {
		meta_pose(1, mt);
		if (t % 10 == 0) {
			double a = 0.1 * (t / 10); mcnt += 1; aim(a, &qw, &qx, &qy, &qz);
			// q2ctlinput writes an identity aim; Meta's pose is the one that must be used
			put_ctl(1, mcnt, 1, 0, 0, 0, 0.8, 0.6, 0.5, -0.4, 1 | 4, 1 | 4 | 8);
		}
		tick(meta, qh, hp);
	}
	if (!host.last.poseIsValid || !host.last.deviceIsConnected || !held_controls(inp, 21)) {
		printf("meta live state wrong\n"); return 1;
	}
	DriverPose_t m0 = host.last;
	for (int t = 0; t < 20; t++, mt++) { meta_pose(1, mt); tick(meta, qh, hp); }
	if (dist(host.last, m0) < 1e-4) { printf("meta live pose did not move\n"); return 1; }
	// stop only q2ctl while Meta keeps tracking and moving
	int mrel = -1;
	for (int t = 1; t <= 1100; t++, mt++) {
		meta_pose(1, mt); tick(meta, qh, hp);
		if (t <= 300 && !held_controls(inp, 21)) { printf("meta controls dropped within 600 ms\n"); return 1; }
		if (mrel < 0 && all_released(inp, 21)) mrel = t;
		if (t == 100) {
			if (!host.last.poseIsValid || !host.last.deviceIsConnected || host.last.result != TrackingResult_Running_OK) {
				printf("meta tracking invalid while only q2ctl stopped\n"); return 1;
			}
		}
	}
	if (mrel < 0 || mrel > 1000) { printf("meta stale controls not released promptly: %d ticks\n", mrel); return 1; }
	if (!all_released(inp, 21) || !host.last.poseIsValid) { printf("meta loss state wrong\n"); return 1; }
	DriverPose_t mlost = host.last;
	for (int t = 0; t < 20; t++, mt++) { meta_pose(1, mt); tick(meta, qh, hp); }
	if (dist(host.last, mlost) < 1e-4) { printf("meta tracking stopped moving during button loss\n"); return 1; }
	// q2ctlinput restarts: its counter starts over at 1, new controls must show
	for (int t = 0; t < 100; t++, mt++) {
		meta_pose(1, mt);
		if (t % 10 == 0) {
			double a = 1.2 + 0.1 * (t / 10); aim(a, &qw, &qx, &qy, &qz);
			put_ctl(1, 1 + t / 10, 1, 0, 0, 0, 0.05, 0.2, 0.4, 0.5, 2, 2);
		}
		tick(meta, qh, hp);
	}
	if (!host.last.poseIsValid || !host.last.deviceIsConnected || host.last.result != TrackingResult_Running_OK) {
		printf("meta tracking invalid after buttons recovered\n"); return 1;
	}
	if (!near(inp.val[21 + C_TV], 0.05) || !near(inp.val[21 + C_SX], 0.4) || !near(inp.val[21 + C_AC], 0) ||
	    !near(inp.val[21 + C_BC], 1) || !near(inp.val[21 + C_KC], 0)) {
		printf("meta controls did not recover after counter reset\n"); return 1;
	}
	DriverPose_t mrec = host.last;
	for (int t = 0; t < 10; t++, mt++) { meta_pose(1, mt); tick(meta, qh, hp); }
	if (dist(host.last, mrec) < 1e-4) { printf("meta recovered pose stopped moving\n"); return 1; }
	int packets = 200;
	double widest = 0;
	for (int t = 0; t < 400; t++, mt++) {
		if (t % 10 == 0) put_ctl(1, ++packets, 1, 0, 0, 0, 0.8, 0.6, 0.5, -0.4, 1 | 4, 1 | 4 | 8);
		g_mctl_ok[1] = t < 20 || (t >= 21 && t < 40) || t >= 140;
		if (g_mctl_ok[1]) meta_pose(1, t < 140 ? t : 20 + (t - 140));
		DriverPose_t was = host.last;
		tick(meta, qh, hp);
		if (!host.last.poseIsValid || host.last.willDriftInYaw) { printf("hand lost in a short gap at %d\n", t); return 1; }
		if (t > 0 && t < 140) { double step = dist(host.last, was); if (step > widest) widest = step; }
	}
	if (widest > 0.02) { printf("hand jumped %.3f in a short gap\n", widest); return 1; }
	if (meta.holds != 2 || meta.longest != 100) { printf("gaps counted wrong: %d, longest %d\n", meta.holds, meta.longest); return 1; }
	g_mctl_ok[1] = false;
	int given_up = -1;
	for (int t = 1; t <= 900; t++) {
		if (t % 10 == 0) put_ctl(1, ++packets, 1, 0, 0, 0, 0.8, 0.6, 0.5, -0.4, 1 | 4, 1 | 4 | 8);
		tick(meta, qh, hp);
		if (given_up < 0 && host.last.willDriftInYaw) given_up = t;
	}
	if (given_up != 751) { printf("long gap held for %d ticks\n", given_up); return 1; }
	g_mctl_ok[1] = true; meta_pose(1, 5); tick(meta, qh, hp);
	g_mctl_ok[1] = false; zero_ctl(); tick(meta, qh, hp);
	if (host.last.poseIsValid) { printf("a hand that was switched off stayed\n"); return 1; }
	printf("touch loss: own release %d ticks, meta release %d ticks; live motion and reconnect recovered\n", released_at, mrel);
	return 0;
}
'''
drv = open(DRV, encoding='utf-8').read()
if 'static bool read_ctl' not in drv or 'bool btn = have && stale' not in drv: sys.exit('driver changed: read_ctl/button freshness not found in ' + DRV)
drv = re.sub(r'void \*operator new.*?\n(void operator delete.*?\n)+', '', drv).replace('extern "C" void __cxa_pure_virtual() {}', '')
drv = re.sub(r'\blong\b(?! long)(?<!long long)', 'long long', drv)
for a, b in {'open': 't_open', 'close': 't_close', 'read': 't_read', 'mmap': 't_mmap', 'ftruncate': 't_ftruncate',
             'nanosleep': 't_nanosleep', 'clock_gettime': 't_clock', 'pthread_create': 't_pthread',
             'sched_setscheduler': 't_sched'}.items():
    drv = re.sub(r'\b%s\(' % a, b + '(', drv)

with tempfile.TemporaryDirectory() as d:
    src = os.path.join(d, 'touch_loss.cpp')
    exe = os.path.join(d, 'touch_loss' + ('.exe' if os.name == 'nt' else ''))
    open(src, 'w', encoding='utf-8').write(drv + '\n' + MOCK)
    args = [clang, '-O1', '-w', '-std=c++17', '-Iimage/src/hmd', src, '-o', exe]
    if os.name == 'nt': args += ['-llegacy_stdio_definitions']
    else: args += ['-lm']
    subprocess.run(args, check=True)
    r = subprocess.run([exe], capture_output=True, text=True, timeout=60)
if r.returncode != 0:
    sys.exit((r.stdout + r.stderr).strip() or 'touch loss test failed')
out = r.stdout.strip()
print(out)
assert 'live motion and reconnect recovered' in out
print('ok')
