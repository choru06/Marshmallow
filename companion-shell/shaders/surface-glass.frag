// SPDX-License-Identifier: MIT
// Procedural edge optics over the compositor's native blur.
// No texture sampler or desktop capture. The content remains untouched.
#version 440
layout(location=0) in vec2 qt_TexCoord0;
layout(location=0) out vec4 fragColor;
layout(std140,binding=0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 resolution;
    float corner;
    float strength;
    vec4 highlight;
    vec4 accent;
} ubuf;
void main() {
    vec2 halfSize=max(ubuf.resolution*0.5,vec2(1.0));
    vec2 p=(qt_TexCoord0-0.5)*2.0*halfSize;
    float r=clamp(ubuf.corner,0.0,min(halfSize.x,halfSize.y));
    vec2 q=abs(p)-(halfSize-vec2(r));
    float sdf=length(max(q,vec2(0.0)))+min(max(q.x,q.y),0.0)-r;
    float inside=1.0-smoothstep(-0.8,0.0,sdf);
    float depth=max(0.0,-sdf);
    // A quiet interior and a narrow bevel. Upper/left reflection is
    // stronger than lower/right, with a subtle opposite tinted rim.
    float rim=exp(-depth/1.8);
    float bevel=exp(-depth/7.0);
    vec2 light=normalize(vec2(-0.65,-1.0));
    vec2 normal=p/max(halfSize,vec2(1.0));
    float facing=clamp(0.5+0.5*dot(normal,light),0.0,1.0);
    float spec=(0.28*rim+0.12*bevel)*facing;
    float tint=(0.13*rim+0.06*bevel)*(1.0-facing);
    float alpha=(spec+tint)*inside*clamp(ubuf.strength,0.0,1.0)*ubuf.qt_Opacity;
    vec3 color=mix(ubuf.accent.rgb,ubuf.highlight.rgb,spec/max(0.00001,spec+tint));
    fragColor=vec4(color*alpha,alpha);
}
