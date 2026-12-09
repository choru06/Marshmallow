// SPDX-License-Identifier: MIT
.pragma library

// Tightly packed, uncompressed 2D texel payload, not driver allocation.
// Dimensions halve with floor rounding independently, down to 1 x 1.
function mipPayload(width,height,mipmaps,count,levelBytes,depth=1,faces=1) {
    if (![width,height,depth].every(n => Number.isInteger(n) && n >= 1 && n <= 10000000)
            || typeof mipmaps !== "boolean" || !Number.isInteger(count) || count < 1 || count > 1000)
        return null;
    const baseBytes = levelBytes(width,height) * depth * faces;
    if (!Number.isSafeInteger(baseBytes)) return null;
    let bytes = baseBytes, levels = 1;
    if (mipmaps) {
        while (width > 1 || height > 1 || depth > 1) {
            width = Math.max(1, Math.floor(width / 2));
            height = Math.max(1, Math.floor(height / 2));
            depth = Math.max(1, Math.floor(depth / 2));
            bytes += levelBytes(width,height) * depth * faces;
            if (!Number.isSafeInteger(bytes)) return null;
            levels++;
        }
    }
    const totalBytes = bytes * count;
    if (!Number.isSafeInteger(totalBytes)) return null;
    return {baseBytes, textureBytes: bytes, totalBytes, levels};
}

function estimate(width,height,channels,bits,mipmaps,count) {
    if (![1,2,3,4].includes(channels) || ![8,16,32].includes(bits)) return null;
    const bytesPerPixel=channels*bits/8;
    return mipPayload(width,height,mipmaps,count,(w,h)=>w*h*bytesPerPixel);
}

// Block payload, not a claim that a device supports the format or that the
// image is a legal API allocation. Partial blocks are charged in full at
// every level, including the 1x1 mip tail.
// https://learn.microsoft.com/en-us/windows/win32/direct3d11/texture-block-compression-in-direct3d-11
// https://github.khronos.org/Vulkan-Site/spec/latest/appendices/compressedtex.html
var blockFormats = [
    {id:"bc1",label:"BC1 · RGB / 1비트 알파",w:4,h:4,bytes:8},
    {id:"bc2",label:"BC2 · RGBA",w:4,h:4,bytes:16},
    {id:"bc3",label:"BC3 · RGBA",w:4,h:4,bytes:16},
    {id:"bc4",label:"BC4 · R",w:4,h:4,bytes:8},
    {id:"bc5",label:"BC5 · RG (노멀 맵)",w:4,h:4,bytes:16},
    {id:"bc6h",label:"BC6H · HDR RGB",w:4,h:4,bytes:16},
    {id:"bc7",label:"BC7 · RGB / RGBA",w:4,h:4,bytes:16},
    ...[[4,4],[5,4],[5,5],[6,5],[6,6],[8,5],[8,6],[8,8],[10,5],[10,6],[10,8],[10,10],[12,10],[12,12]]
        .map(([w,h])=>({id:"astc-"+w+"x"+h,label:"ASTC "+w+"×"+h,w,h,bytes:16}))
];
function blockFormat(id) {
    return blockFormats.find(format=>format.id===id) || null;
}
function estimateBlock(width,height,id,mipmaps,count) {
    const format=blockFormat(id);
    if (!format) return null;
    return mipPayload(width,height,mipmaps,count,(w,h)=>
        Math.ceil(w/format.w)*Math.ceil(h/format.h)*format.bytes);
}

// Cubes contain six square faces at every level; volume depth shrinks
// with the other axes. Do not infer 3D compressed block support.
function estimateTexture(width,height,depth,kind,id,channels,bits,mipmaps,count) {
    if (!["2d","cube","volume"].includes(kind)
            || (kind !== "volume" && depth !== 1)
            || (kind === "cube" && width !== height)
            || (kind === "volume" && id !== "raw")) return null;
    const faces = kind === "cube" ? 6 : 1;
    if (id === "raw") {
        if (![1,2,3,4].includes(channels) || ![8,16,32].includes(bits)) return null;
        return mipPayload(width,height,mipmaps,count,(w,h)=>w*h*(channels*bits/8),depth,faces);
    }
    const format = blockFormat(id);
    if (!format) return null;
    return mipPayload(width,height,mipmaps,count,(w,h)=>
        Math.ceil(w/format.w)*Math.ceil(h/format.h)*format.bytes,depth,faces);
}

function displayBytes(bytes) {
    if (!Number.isSafeInteger(bytes) || bytes < 0) return "";
    const units = ["B", "KiB", "MiB", "GiB", "TiB", "PiB"];
    let value = bytes, i = 0;
    while (i < units.length - 1 && value >= 1024) {
        value /= 1024;
        i++;
    }
    if (i < units.length - 1 && Number(value.toFixed(2)) >= 1024) {
        value /= 1024;
        i++;
    }
    return (i === 0 ? String(value) : String(Number(value.toFixed(2)))) + " " + units[i];
}
