#!/usr/bin/env python3
import os, re, shutil, subprocess, sys, tempfile
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
clang = shutil.which('clang++') or sys.exit('needs clang++')

CODE = r'''
extern "C" int printf(const char *, ...);
static const char *asked_hz;
extern "C" {
char *t_getenv(const char *n) { return n[5] == 'H' && n[6] == 'Z' && !n[7] ? (char *)asked_hz : n[5] == 'W' && n[6] == 'O' ? (char *)"0" : nullptr; }
int t_open(const char *, int, ...) { return -1; }
int t_close(int) { return 0; }
long long t_read(int, void *, unsigned long long) { return -1; }
void *t_mmap(void *, size_t, int, int, int, long long) { return nullptr; }
int t_ftruncate(int, long long) { return 0; }
int t_nanosleep(const q2ts *, q2ts *) { return 0; }
int t_clock(int, q2ts *t) { t->tv_sec = 1; t->tv_nsec = 0; return 0; }
int t_pthread(q2thread *, const void *, void *(*)(void *), void *) { return 0; }
int t_sched(int, int, const q2sched *) { return 0; }
}
struct Props : IVRProperties {
	float rates[8]; int count = 0; float hz = 0; bool area = false;
	ETrackedPropertyError ReadPropertyBatch(PropertyContainerHandle_t, PropertyRead_t *, uint32_t) override { return TrackedProp_Success; }
	ETrackedPropertyError WritePropertyBatch(PropertyContainerHandle_t, PropertyWrite_t *b, uint32_t n) override {
		for (uint32_t i = 0; i < n; i++) {
			if (b[i].prop == Prop_DisplayAvailableFrameRates_Float_Array && b[i].unTag == k_unFloatPropertyTag) {
				count = b[i].unBufferSize / sizeof(float);
				for (int k = 0; k < count && k < 8; k++) rates[k] = ((float *)b[i].pvBuffer)[k];
			}
			if (b[i].prop == Prop_DisplayFrequency_Float) hz = *(float *)b[i].pvBuffer;
			if (b[i].prop == Prop_DriverProvidedChaperoneJson_String) area = true;
		}
		return TrackedProp_Success;
	}
	const char *GetPropErrorNameFromEnum(ETrackedPropertyError) override { return ""; }
	PropertyContainerHandle_t TrackedDeviceToPropertyContainer(TrackedDeviceIndex_t) override { return 1; }
};
int main(int, char **v) {
	asked_hz = v[1]; Q3 = true;
	static Props props; g_props = &props;
	static Q2Hmd headset; headset.Activate(0);
	printf("%d %.1f %.1f %d\n", props.count, props.count ? props.rates[0] : 0.0f, props.hz, (int)props.area);
	return 0;
}
'''

driver = open(sys.argv[1] if len(sys.argv) > 1 else 'image/src/hmd/driver_q2hmd.cpp', encoding='utf-8').read()
driver = re.sub(r'void \*operator new.*?\n(void operator delete.*?\n)+', '', driver).replace('extern "C" void __cxa_pure_virtual() {}', '')
driver = re.sub(r'\blong\b(?! long)(?<!long long)', 'long long', driver)
for a, b in {'getenv': 't_getenv', 'open': 't_open', 'close': 't_close', 'read': 't_read', 'mmap': 't_mmap', 'ftruncate': 't_ftruncate',
             'nanosleep': 't_nanosleep', 'clock_gettime': 't_clock', 'pthread_create': 't_pthread', 'sched_setscheduler': 't_sched'}.items():
    driver = re.sub(r'\b%s\(' % a, b + '(', driver)

with tempfile.TemporaryDirectory() as folder:
    source, program = os.path.join(folder, 't.cpp'), os.path.join(folder, 't.exe')
    with open(source, 'w', encoding='utf-8') as f: f.write(driver + '\n' + CODE)
    subprocess.run([clang, '-w', '-O1', '-std=c++17', '-Iimage/src/hmd', '-o', program, source, '-lm'], check=True)
    for hz in ('72', '90'):
        said = subprocess.run([program, hz], capture_output=True, text=True, check=True).stdout.split('\n')[-2]
        assert said == f'1 {hz}.0 {hz}.0 1', f'at {hz} Hz: {said}'
print('the headset names its refresh rate and a play area for a stream')
