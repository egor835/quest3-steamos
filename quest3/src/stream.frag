#version 450
layout(set = 0, binding = 9) uniform texture2D scene[3];
layout(set = 0, binding = 13) uniform texture2D menus;
layout(set = 0, binding = 25) uniform sampler smp;
layout(set = 0, binding = 4, std140) uniform View { vec4 a[12]; vec4 tint; vec4 b[5]; uint eye; } view;
layout(set = 0, binding = 6, std140) uniform Scene { vec4 row[59]; } block;
layout(location = 1) noperspective in vec4 uv;
layout(location = 3) flat in uint image;
layout(location = 0) out vec4 color;

vec3 q2rgb(vec3 s, uint flags) {
    vec3 c;
    if ((flags & 4u) != 0u) {
        float co = s.r * 2 - 1, cg = s.b * 2 - 1;
        c = vec3(s.g + co - cg, s.g + cg, s.g - co - cg);
    } else {
        float cr = s.r - 128 / 255.0, cb = s.b - 128 / 255.0;
        c = vec3(s.g + 1.5748 * cr, s.g - 0.1873 * cb - 0.4681 * cr, s.g + 1.8556 * cb);
    }
    c = clamp(c, 0, 1);
    return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), greaterThan(c, vec3(0.04045)));
}

float rim(vec2 p, float from, float to) {
    p = abs(p * 2 - 1);
    return 1 - clamp((max(p.x, p.y) - from) / (to - from), 0, 1);
}

vec3 streamed(vec4 r[4], uint flags) {
    vec4 middle = vec4(r[0].x, r[1].x, r[2].x, r[3].x), whole = vec4(r[0].y, r[1].y, r[2].y, r[3].y);
    vec2 size = vec2(r[0].z, r[1].z), corner = vec2(r[2].w, r[3].w), p = (uv.xy - middle.xy) / (middle.zw - middle.xy);
    float share = (flags & 2u) != 0u ? 0 : rim(p, 0.8, 0.99);
    vec3 c = q2rgb(textureLod(sampler2D(scene[0], smp), uv.xy, 0).rgb, flags);
    if (share > 0) c = mix(c, q2rgb(textureLod(sampler2D(scene[0], smp), corner + p * size, 0).rgb, flags), share);
    return c * rim((uv.xy - whole.xy) / (whole.zw - whole.xy), 0.95, 0.99);
}

void main() {
    uint at = view.eye == 0u ? 27u : 55u;
    vec4 r[4] = vec4[4](block.row[at], block.row[at + 1], block.row[at + 2], block.row[at + 3]);
    uint flags = floatBitsToUint(r[0].w);
    vec3 c;
#ifdef MENU
    if ((flags & 0x8000u) != 0u) c = streamed(r, flags >> 16);
    else c = texture(sampler2D(scene[image], smp), uv.xy).rgb;
    vec4 m = texture(sampler2D(menus, smp), uv.zw);
    c = m.rgb + c * (1 - m.a);
#else
    c = streamed(r, flags >> 16);
#endif
    color = vec4(c * view.tint.rgb, 1);
}
