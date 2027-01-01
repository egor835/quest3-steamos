import ctypes as C
import pathlib
import re
import struct
import unittest

SHADER = (pathlib.Path(__file__).resolve().parent / "src" / "stream.frag").read_text(encoding="utf-8")
CORNERS = "#version 450\nlayout(location=1) noperspective out vec4 uv; layout(location=3) flat out uint image;\nuniform vec4 whole;\nvoid main(){vec2 p=vec2(gl_VertexID%2,gl_VertexID/2)*2;gl_Position=vec4(p*2-1,0,1);uv=vec4(whole.xy+p*(whole.zw-whole.xy),p);image=0u;}"
SIZE = 256
WHOLE, MIDDLE = {0: (0, 0, 1, 0.25), 1: (0, 0.5, 1, 0.75)}, (0.3, 0.3, 0.7, 0.7)
CORNER = {0: (0, 0.25), 1: (0, 0.75)}


def ycc(rgb):
    r, g, b = rgb
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return (r - y) / 1.5748 + 128 / 255, y, (b - y) / 1.8556 + 128 / 255


def linear(colour):
    return [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in colour]


def floats(values):
    return (C.c_float * len(values))(*values)


def bits(number):
    return struct.unpack("<f", struct.pack("<I", number))[0]


def context():
    egl = C.CDLL("libEGL.so.1")
    for name in ("eglGetProcAddress", "eglGetDisplay", "eglCreateContext"):
        getattr(egl, name).restype = C.c_void_p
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


class Colours(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            find = context()
        except (OSError, TypeError, AttributeError) as error:
            raise unittest.SkipTest(str(error))
        i, u, p, f = C.c_int, C.c_uint, C.c_void_p, C.c_float
        gl = cls.gl = {name: find("gl" + name, result, *arguments) for name, result, arguments in (
            ("CreateShader", u, (u,)), ("ShaderSource", None, (u, i, p, p)), ("CompileShader", None, (u,)), ("GetShaderInfoLog", None, (u, i, p, p)), ("CreateProgram", u, ()),
            ("AttachShader", None, (u, u)), ("LinkProgram", None, (u,)), ("GetProgramiv", None, (u, u, p)), ("GetProgramInfoLog", None, (u, i, p, p)), ("UseProgram", None, (u,)),
            ("GenTextures", None, (i, p)), ("BindTexture", None, (u, u)), ("ActiveTexture", None, (u,)), ("TexImage2D", None, (u, i, i, i, i, i, u, u, p)),
            ("TexParameteri", None, (u, u, i)), ("GenVertexArrays", None, (i, p)), ("BindVertexArray", None, (u,)), ("GenFramebuffers", None, (i, p)),
            ("BindFramebuffer", None, (u, u)), ("FramebufferTexture2D", None, (u, u, u, u, i)), ("Viewport", None, (i, i, i, i)), ("DrawArrays", None, (u, i, i)),
            ("ReadPixels", None, (i, i, i, i, u, u, p)), ("GenBuffers", None, (i, p)), ("BindBuffer", None, (u, u)), ("BufferData", None, (u, C.c_ssize_t, p, u)),
            ("BindBufferBase", None, (u, u, u)), ("GetUniformLocation", i, (u, C.c_char_p)), ("Uniform4f", None, (i, f, f, f, f)), ("GetError", u, ()))}
        text = re.sub(r"sampler2D\((\w+(?:\[\w+\])?), smp\)", r"\1", SHADER.replace("set = 0, ", "")).replace("texture2D", "sampler2D")
        text = re.sub(r"^.*uniform sampler smp;\n", "", text, flags=re.M)
        cls.programs = {}
        for menu in (False, True):
            program = gl["CreateProgram"]()
            for kind, source in ((0x8B31, CORNERS), (0x8B30, text.replace("#version 450\n", "#version 450\n#define MENU\n") if menu else text)):
                shader, data = gl["CreateShader"](kind), C.create_string_buffer(source.encode())
                gl["ShaderSource"](shader, 1, C.byref(C.c_char_p(C.addressof(data))), None)
                gl["CompileShader"](shader)
                told = C.create_string_buffer(3000)
                gl["GetShaderInfoLog"](shader, 3000, None, told)
                gl["AttachShader"](program, shader)
            good = C.c_int()
            gl["LinkProgram"](program)
            gl["GetProgramiv"](program, 0x8B82, C.byref(good))
            assert good.value, told.value.decode()
            cls.programs[menu] = program

    def texture(self, unit, wide, high, data, kind=0x8814):
        gl, name = self.gl, C.c_uint()
        gl["ActiveTexture"](0x84C0 + unit)
        gl["GenTextures"](1, C.byref(name))
        gl["BindTexture"](0x0DE1, name)
        gl["TexImage2D"](0x0DE1, 0, kind, wide, high, 0, 0x1908, 0x1406, data)
        for key in (0x2800, 0x2801):
            gl["TexParameteri"](0x0DE1, key, 0x2600)
        return name

    def draw(self, menu, eye, picture, overlay=(0, 0, 0, 0), flags=0x8000, packed=True):
        gl = self.gl
        gl["UseProgram"](self.programs[menu])
        self.texture(9, *picture)
        self.texture(13, 4, 4, floats(overlay * 16))
        block, view = [0.0] * 236, [0.0] * 76
        for side in (0, 1):
            row = lambda number, column: 4 * (27 + 28 * side + number) + column
            if packed:
                x0, y0, x1, y1 = WHOLE[side]
                for number, value in enumerate((x0 + MIDDLE[0] * (x1 - x0), y0 + MIDDLE[1] * (y1 - y0), x0 + MIDDLE[2] * (x1 - x0), y0 + MIDDLE[3] * (y1 - y0))):
                    block[row(number, 0)], block[row(number, 1)] = value, WHOLE[side][number]
                block[row(0, 2)], block[row(1, 2)] = 1, 0.25
                block[row(2, 3)], block[row(3, 3)] = CORNER[side]
            block[row(0, 3)] = bits(flags)
        view[48:52] = 1, 1, 1, 1
        view[72] = bits(eye)
        for where, data in ((4, view), (6, block)):
            name, data = C.c_uint(), floats(data)
            gl["GenBuffers"](1, C.byref(name))
            gl["BindBuffer"](0x8A11, name)
            gl["BufferData"](0x8A11, C.sizeof(data), data, 0x88E4)
            gl["BindBufferBase"](0x8A11, where, name)
        gl["Uniform4f"](gl["GetUniformLocation"](self.programs[menu], b"whole"), *(WHOLE[eye] if packed else (0, 0, 1, 1)))
        target, names = self.texture(0, SIZE, SIZE, None), (C.c_uint * 2)()
        gl["GenVertexArrays"](1, names)
        gl["BindVertexArray"](names[0])
        gl["GenFramebuffers"](1, C.byref(names, 4))
        gl["BindFramebuffer"](0x8D40, names[1])
        gl["FramebufferTexture2D"](0x8D40, 0x8CE0, 0x0DE1, target, 0)
        gl["Viewport"](0, 0, SIZE, SIZE)
        gl["DrawArrays"](4, 0, 3)
        result = (C.c_float * (SIZE * SIZE * 4))()
        gl["ReadPixels"](0, 0, SIZE, SIZE, 0x1908, 0x1406, result)
        self.assertEqual(gl["GetError"](), 0)
        return lambda x, y: result[(y * SIZE + x) * 4:(y * SIZE + x) * 4 + 3]

    def picture(self, colours):
        return 16, 64, floats([value for colour in colours for _ in range(256) for value in (*ycc(colour), 1)])

    def near(self, got, want):
        for one, other in zip(got, want):
            self.assertAlmostEqual(one, other, delta=0.012)

    def test_colours_and_both_parts_of_each_eye(self):
        colours = [(0.5, 0.5, 0.5), (0.9, 0.2, 0.1), (0.1, 0.8, 0.3), (0.2, 0.3, 0.9)]
        picture = self.picture(colours)
        for menu in (False, True):
            for eye in (0, 1):
                seen = self.draw(menu, eye, picture)
                self.near(seen(128, 128), linear(colours[2 * eye + 1]))
                self.near(seen(30, 30), linear(colours[2 * eye]))
                self.near(seen(0, 0), (0, 0, 0))

    def test_a_menu_lies_over_the_picture_in_its_right_colours(self):
        colours = [(0.5, 0.5, 0.5)] * 4
        seen = self.draw(True, 0, self.picture(colours), (0.3, 0.1, 0, 0.5))
        self.near(seen(128, 128), [over + 0.5 * c for over, c in zip((0.3, 0.1, 0), linear(colours[0]))])

    def test_the_headsets_own_games_stay_as_they_are(self):
        seen = self.draw(True, 0, (8, 8, floats((0.6, 0.3, 0.2, 1) * 64)), flags=0, packed=False)
        self.near(seen(128, 128), (0.6, 0.3, 0.2))

    def test_nothing_sharp(self):
        seen = self.draw(False, 0, self.picture([(0.5, 0.5, 0.5), (1, 0, 0)] * 2), flags=0x28000)
        self.near(seen(128, 128), linear((0.5, 0.5, 0.5)))


if __name__ == "__main__":
    unittest.main()
