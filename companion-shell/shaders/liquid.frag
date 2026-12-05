// SPDX-License-Identifier: MIT
// A bounded procedural bridge. No sampler, desktop capture, or feedback pass.
#version 440
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 resolution;
    float displacement;
    float strength;
    vec4 ink;
} ubuf;

float smoothUnion(float a, float b, float k) {
    float h = clamp(0.5 + 0.5 * (b - a) / k, 0.0, 1.0);
    return mix(b, a, h) - k * h * (1.0 - h);
}
void main() {
    vec2 p = (qt_TexCoord0 - vec2(0.5)) * max(ubuf.resolution, vec2(1.0));
    float amount = clamp(ubuf.strength, 0.0, 1.0);
    float distance = clamp(ubuf.displacement, -200.0, 200.0);
    float separation = abs(distance);
    float fade = smoothstep(1.0, 15.0, separation) * (1.0 - smoothstep(78.0, 130.0, separation));
    float a = length(p) - mix(10.0, 20.0, amount);
    float b = length(p - vec2(distance, 0.0)) - 24.0;
    float field = smoothUnion(a, b, mix(6.0, 22.0, amount));
    float mask = 1.0 - smoothstep(-1.0, 1.0, field);
    float rim = (1.0 - smoothstep(0.0, 5.0, abs(field))) * mask;
    float highlight = clamp(0.5 - p.y / 50.0, 0.0, 1.0) * rim;
    float alpha = mask * amount * fade * (0.28 + 0.19 * highlight) * ubuf.qt_Opacity;
    vec3 color = mix(ubuf.ink.rgb, vec3(1.0), highlight * 0.65);
    fragColor = vec4(color * alpha, alpha);
}
