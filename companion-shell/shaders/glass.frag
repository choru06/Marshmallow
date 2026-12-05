// SPDX-License-Identifier: MIT
// A rounded lens samples only the explicitly supplied local background.
#version 440
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 sourceSize;
    vec2 lensSize;
    vec4 lensRect;
    float corner;
    float distortion;
    float strength;
    vec4 tint;
} ubuf;
layout(binding = 1) uniform sampler2D backdrop;

vec3 sampleLocal(vec2 pos) {
    vec2 uv = clamp(pos / max(ubuf.sourceSize, vec2(1.0)), vec2(0.0), vec2(1.0));
    return texture(backdrop, uv).rgb;
}
void main() {
    vec2 uv = qt_TexCoord0;
    vec2 halfSize = max(ubuf.lensSize * 0.5, vec2(1.0));
    vec2 p = (uv - 0.5) * 2.0 * halfSize;
    float radius = clamp(ubuf.corner, 0.0, min(halfSize.x, halfSize.y));
    vec2 q = abs(p) - (halfSize - vec2(radius));
    float sdf = length(max(q, vec2(0.0))) + min(max(q.x,q.y),0.0) - radius;
    float mask = 1.0 - smoothstep(-1.0,1.0,sdf);
    // Thin curved edge, with bounded radial refraction and dispersion.
    vec2 normal = (uv-0.5)*2.0;
    float rim = smoothstep(0.15, 0.92, max(abs(normal.x),abs(normal.y)));
    // Cap the total vector, including the red dispersion tap, at 18px.
    vec2 shift = normal / max(1.0,length(normal)) * rim * clamp(ubuf.distortion,0.0,18.0) / 1.09;
    vec2 source = ubuf.lensRect.xy + uv * ubuf.lensRect.zw;
    vec3 green = sampleLocal(source-shift);
    float red = sampleLocal(source-shift*1.09).r;
    float blue = sampleLocal(source-shift*0.91).b;
    vec3 refracted = vec3(red,green.g,blue);
    float strength = clamp(ubuf.strength,0.0,1.0);
    vec3 color = mix(refracted,ubuf.tint.rgb,0.23+0.18*(1.0-strength));
    float shine = (1.0-smoothstep(1.0,5.0,abs(sdf))) * (0.5-0.3*normal.y);
    color = mix(color,vec3(1.0),clamp(shine*0.5*strength,0.0,1.0));
    float alpha = mask * ubuf.qt_Opacity;
    fragColor = vec4(color*alpha,alpha);
}
