import ctypes as C
import pathlib
import struct
import unittest

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
SHADER = HERE.parent / "image/src/layer/q3steady.comp"
W, H, N = 256, 128, 65


def context():
    egl = C.CDLL("libEGL.so.1")
    for name, result in (("eglGetProcAddress", C.c_void_p), ("eglGetDisplay", C.c_void_p), ("eglCreateContext", C.c_void_p)):
        getattr(egl, name).restype = result
    find = lambda name, result, *arguments: C.CFUNCTYPE(result, *arguments)(egl.eglGetProcAddress(name.encode()))
    display = find("eglGetPlatformDisplayEXT", C.c_void_p, C.c_uint, C.c_void_p, C.c_void_p)(0x31DD, None, None)
    if not display or not egl.eglInitialize(C.c_void_p(display), None, None) or not egl.eglBindAPI(0x30A2):
        raise OSError("no EGL")
    config, count = C.c_void_p(), C.c_int()
    egl.eglChooseConfig(C.c_void_p(display), (C.c_int * 3)(0x3040, 8, 0x3038), C.byref(config), 1, C.byref(count))
    made = egl.eglCreateContext(C.c_void_p(display), config, None, (C.c_int * 5)(0x3098, 4, 0x30FB, 5, 0x3038))
    if not made or not egl.eglMakeCurrent(C.c_void_p(display), None, None, C.c_void_p(made)):
        raise OSError("no OpenGL 4.5")
    return find


class Shader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            find = context()
        except (OSError, TypeError) as error:
            raise unittest.SkipTest(str(error))
        i, u, p = C.c_int, C.c_uint, C.c_void_p
        cls.gl = {name: find("gl" + name, result, *arguments) for name, result, arguments in (
            ("CreateShader", u, (u,)), ("ShaderSource", None, (u, i, p, p)), ("CompileShader", None, (u,)), ("GetShaderInfoLog", None, (u, i, p, p)), ("CreateProgram", u, ()),
            ("AttachShader", None, (u, u)), ("LinkProgram", None, (u,)), ("GetProgramiv", None, (u, u, p)), ("UseProgram", None, (u,)), ("GenTextures", None, (i, p)),
            ("BindTexture", None, (u, u)), ("TexImage2D", None, (u, i, i, i, i, i, u, u, p)), ("TexParameteri", None, (u, u, i)), ("GenBuffers", None, (i, p)),
            ("BindBuffer", None, (u, u)), ("BufferData", None, (u, C.c_ssize_t, p, u)), ("BindBufferBase", None, (u, u, u)), ("DispatchCompute", None, (u, u, u)),
            ("MemoryBarrier", None, (u,)), ("GetBufferSubData", None, (u, C.c_ssize_t, C.c_ssize_t, p)), ("GetError", u, ()))}
        text = C.create_string_buffer(SHADER.read_text().replace("set = 0, ", "").encode())
        shader = cls.gl["CreateShader"](0x91B9)
        cls.gl["ShaderSource"](shader, 1, C.byref(C.c_char_p(C.addressof(text))), None)
        cls.gl["CompileShader"](shader)
        program, good, told = cls.gl["CreateProgram"](), C.c_int(), C.create_string_buffer(2000)
        cls.gl["AttachShader"](program, shader)
        cls.gl["LinkProgram"](program)
        cls.gl["GetProgramiv"](program, 0x8B82, C.byref(good))
        cls.gl["GetShaderInfoLog"](shader, 2000, None, told)
        assert good.value, told.value.decode()
        cls.gl["UseProgram"](program)

    def draw(self, picture, move, turn):
        gl, name = self.gl, C.c_uint()
        gl["GenTextures"](1, C.byref(name))
        gl["BindTexture"](0x0DE1, name)
        gl["TexImage2D"](0x0DE1, 0, 0x8058, W, H, 0, 0x1908, 0x1401, picture.tobytes())
        for key in (0x2800, 0x2801):
            gl["TexParameteri"](0x0DE1, key, 0x2601)
        for key in (0x2802, 0x2803):
            gl["TexParameteri"](0x0DE1, key, 0x812F)
        settings = struct.pack("<24f4i4f4i4f", *[0] * 24, W, H, W, 0, *[0] * 4, 0, 0, turn, 0, *[0] * 4)
        screen = None
        for target, place, data in ((0x90D2, 1, bytes(W * H * 4)), (0x8A11, 2, settings), (0x90D2, 3, move.astype("<f4").tobytes())):
            buffer = C.c_uint()
            gl["GenBuffers"](1, C.byref(buffer))
            gl["BindBuffer"](target, buffer)
            gl["BufferData"](target, len(data), data, 0x88E8)
            gl["BindBufferBase"](target, place, buffer)
            screen = screen or buffer
        gl["DispatchCompute"]((W // 4 + 15) // 16, (H + 3) // 4, 1)
        gl["MemoryBarrier"](0xFFFFFFFF)
        out = C.create_string_buffer(W * H * 4)
        gl["BindBuffer"](0x90D2, screen)
        gl["GetBufferSubData"](0x90D2, 0, W * H * 4, out)
        self.assertEqual(gl["GetError"](), 0)
        return np.frombuffer(out, np.uint8).reshape(H, W, 4)

    def setUp(self):
        self.picture = np.random.default_rng(1).integers(0, 256, (H, W, 4), np.uint8)

    def test_no_turn_is_an_exact_copy(self):
        out = self.draw(self.picture, np.zeros((2 * N * N, 2)), 0)
        self.assertTrue((out[..., :3] == self.picture[..., 2::-1]).all())
        self.assertTrue((out[..., 3] == 255).all())

    def test_a_grid_without_movement_changes_nothing(self):
        out = self.draw(self.picture, np.zeros((2 * N * N, 2)), 1).astype(int)
        self.assertLessEqual(abs(out[..., :3] - self.picture[..., 2::-1]).max(), 2)

    def test_each_eye_moves_by_its_own_grid_and_never_shows_the_other(self):
        move = np.zeros((2, N * N, 2))
        move[0], move[1] = (5, -3), (-4, 2)
        out = self.draw(self.picture, move, 1).astype(int)[..., 2::-1]
        source = self.picture[..., :3].astype(int)
        self.assertLessEqual(abs(out[3:, :123] - source[:-3, 5:128]).max(), 2)
        self.assertEqual(out[3:, 124:128].max(), 0)
        self.assertLessEqual(abs(out[:-2, 132:] - source[2:, 128:252]).max(), 2)
        self.assertEqual(out[:-2, 128:131].max(), 0)

    def test_the_movement_is_smooth_between_the_points(self):
        ramp = np.zeros((H, W, 4), np.uint8)
        ramp[..., 0] = np.concatenate([np.arange(128)] * 2)
        move = np.zeros((2, N, N, 2))
        move[..., 0] = np.linspace(0, 8, N)
        out = self.draw(ramp, move, 1).astype(int)[..., 2]
        x = np.arange(118)
        for side in (0, 128):
            self.assertLessEqual(abs(out[64, side:side + 118] - (x + (x + 0.5) / 16)).max(), 1.1)


if __name__ == "__main__":
    unittest.main()
