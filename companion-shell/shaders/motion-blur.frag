// SPDX-License-Identifier: MIT
// Local procedural motion exposure of the card silhouette, not desktop blur.
// Fixed seven samples; no sampler, captured window, or feedback texture.
#version 440
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 resolution;
    vec2 cardSize;
    float corner;
    float displacement;
    vec2 trailVector;
    float strength;
    vec4 ink;
} ubuf;

float silhouette(vec2 p, vec2 halfSize, float radius) {
    vec2 q = abs(p) - (halfSize - vec2(radius));
    float d = length(max(q, vec2(0.0))) + min(max(q.x, q.y), 0.0) - radius;
    return 1.0 - smoothstep(-1.0, 1.0, d);
}
void main() {
    vec2 p = (qt_TexCoord0 - vec2(0.5)) * max(ubuf.resolution, vec2(1.0))
        - vec2(ubuf.displacement, 0.0);
    vec2 halfSize = max(ubuf.cardSize * 0.5, vec2(1.0));
    float radius = clamp(ubuf.corner, 0.0, min(halfSize.x, halfSize.y));
    vec2 trail = ubuf.trailVector;
    float distance = length(trail);
    trail *= min(1.0,24.0/max(0.001,distance));
    float mask = 0.0;
    for (int i = 1; i <= 7; ++i) {
        float t = float(i) / 7.0;
        // Trail extends opposite the instantaneous movement direction.
        mask += silhouette(p + trail * t, halfSize, radius) * (8.0 - float(i));
    }
    mask /= 28.0;
    float alpha = mask * smoothstep(0.5, 4.0, min(distance,24.0))
        * clamp(ubuf.strength, 0.0, 1.0) * 0.38 * ubuf.qt_Opacity;
    fragColor = vec4(ubuf.ink.rgb * alpha, alpha);
}
