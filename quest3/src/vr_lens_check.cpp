#include "../../image/src/hmd/driver_q2hmd.cpp"
#include "lens.h"
extern "C" int printf(const char *, ...);
extern "C" int setenv(const char *, const char *, int);
extern "C" double sin(double);
extern "C" double cos(double);

int main()
{
	setenv("Q2VR_QUEST3", "1", 1);
	Q3 = true;
	DW = 3264;
	DH = 1744;
	set_ipdpos(2);
	lens_start();
	Q2Display display;
	DistortionCoordinates_t plain = display.ComputeDistortion(Eye_Left, 0.2f, 0.3f);
	FRINGE[0] = -5;
	FRINGE[2] = 10;
	DistortionCoordinates_t moved = display.ComputeDistortion(Eye_Left, 0.2f, 0.3f);
	FRINGE[0] = FRINGE[2] = 0;
	float middle = T_OUT / (T_OUT + T_IN), far = plain.rfGreen[0] - middle;
	float red = (moved.rfRed[0] - middle) / far - 0.995f, blue = (moved.rfBlue[0] - middle) / far - 1.01f;
	bool colours = plain.rfRed[0] == plain.rfGreen[0] && plain.rfBlue[1] == plain.rfGreen[1] && moved.rfGreen[0] == plain.rfGreen[0] && red * red < 1e-8f && blue * blue < 1e-8f;
	printf("colours %s\n", colours ? "right" : "wrong");
	double worst = 0, seen[2][4] = {};
	for (int right_eye = 0; right_eye < 2; right_eye++) {
		EVREye eye = right_eye ? Eye_Right : Eye_Left;
		uint32_t x, y, w, h;
		float left, right, top, bottom;
		display.GetEyeOutputViewport(eye, &x, &y, &w, &h);
		display.GetProjectionRaw(eye, &left, &right, &top, &bottom);
		printf("eye %d %u %u %u %u\n", right_eye, x, y, w, h);
		double turn = (0.5 + (right_eye ? LENS_TILT : -LENS_TILT)) * 6.283185307179586, down = sin(turn), across = cos(turn);
		for (int j = 0; j <= 96; j++)
			for (int i = 0; i <= 96; i++) {
				double dx = (i / 96.0 - 0.5) * 2064, dy = (j / 96.0 - 0.5) * 2208;
				double a = (dx * across + dy * down + (right_eye ? LENS_SHIFT : -LENS_SHIFT)) / FOCAL_PIXELS, b = (dy * across - dx * down) / FOCAL_PIXELS;
				if (a * a + b * b > 0.98)
					continue;
				double scale = lens_curve(a * a + b * b);
				DistortionCoordinates_t at = display.ComputeDistortion(eye, i / 96.0f, j / 96.0f);
				double across_it = (2 * a * scale - (right + left)) / (right - left), up_it = (-2 * b * scale - (bottom + top)) / (bottom - top);
				double u = at.rfGreen[0] - (1 + across_it) / 2, v = at.rfGreen[1] - (1 - up_it) / 2;
				double off = u * u + v * v;
				worst = off > worst ? off : worst;
				double all[4] = { -a * scale, a * scale, -b * scale, b * scale };
				for (int k = 0; k < 4; k++)
					seen[right_eye][k] = all[k] > seen[right_eye][k] ? all[k] : seen[right_eye][k];
			}
		printf("frustum %.4f %.4f %.4f %.4f\n", left, right, top, bottom);
		printf("panel reaches %.4f %.4f %.4f %.4f\n", seen[right_eye][0], seen[right_eye][1], seen[right_eye][2], seen[right_eye][3]);
	}
	printf("largest difference squared %.9f\n", worst);
	double back = 0;
	int missing = 0;
	FRINGE[0] = -5;
	FRINGE[2] = 10;
	for (int eye = 0; eye < 2; eye++)
		for (int j = 0; j <= 48; j++)
			for (int i = 0; i <= 48; i++) {
				DistortionCoordinates_t at = display.ComputeDistortion(eye ? Eye_Right : Eye_Left, i / 48.0f, j / 48.0f);
				const float *colour[3] = { at.rfRed, at.rfGreen, at.rfBlue };
				for (uint32_t c = 0; c < 3; c++) {
					HmdVector2_t from = {};
					if (!display.ComputeInverseDistortion(&from, eye ? Eye_Right : Eye_Left, c, colour[c][0], colour[c][1])) { missing++; continue; }
					double x = from.v[0] - i / 48.0, y = from.v[1] - j / 48.0;
					back = x * x + y * y > back ? x * x + y * y : back;
				}
			}
	FRINGE[0] = FRINGE[2] = 0;
	printf("and back: largest difference squared %.9f, %d not found\n", back, missing);
	return worst > 1e-8 || !colours || back > 1e-8 || missing;
}
