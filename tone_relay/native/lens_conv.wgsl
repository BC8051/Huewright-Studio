// ToneRelay Lens Blur F7 · aperture correlation on the GPU (WebGPU / WGSL).
//
// wgpu translates this to Metal (Apple Silicon), D3D12 or Vulkan (Windows,
// NVIDIA) and GL. Same contract as lens_conv.c: correlation of a replicate-
// padded float32 H x W x C image with a list of nonzero taps.
//
// Accuracy: plain float32 sums of ~10^3 taps failed the F7 render gate on the
// CPU (max 4 codes after the coverage division). Each product is therefore
// split into its rounded value and exact error with fma (TwoProduct) and both
// are accumulated with Neumaier compensation, which behaves like a sum carried
// in roughly twice the working precision (Ogita, Rump & Oishi, "dot2").

struct Params {
    height: u32,
    width: u32,
    channels: u32,     // <= 8
    padded_width: u32,
    taps: u32,
    _pad0: u32,
    _pad1: u32,
    _pad2: u32,
};

@group(0) @binding(0) var<uniform> params: Params;
@group(0) @binding(1) var<storage, read> src: array<f32>;
@group(0) @binding(2) var<storage, read> taps: array<vec4<f32>>;   // (row, column, weight, 0)
@group(0) @binding(3) var<storage, read_write> dst: array<f32>;

@compute @workgroup_size(8, 8, 1)
fn correlate(@builtin(global_invocation_id) id: vec3<u32>) {
    let x = id.x;
    let y = id.y;
    if (x >= params.width || y >= params.height) {
        return;
    }
    let c = params.channels;
    var sum: array<f32, 8>;
    var comp: array<f32, 8>;
    for (var ch = 0u; ch < 8u; ch = ch + 1u) {
        sum[ch] = 0.0;
        comp[ch] = 0.0;
    }
    for (var t = 0u; t < params.taps; t = t + 1u) {
        let tap = taps[t];
        let base = ((y + u32(tap.x)) * params.padded_width + x + u32(tap.y)) * c;
        let w = tap.z;
        for (var ch = 0u; ch < c; ch = ch + 1u) {
            let a = src[base + ch];
            let p = a * w;
            let e = fma(a, w, -p);               // exact rounding error of the product (0 if fma is not fused)
            let s = sum[ch] + p;                 // Neumaier compensated addition of p
            if (abs(sum[ch]) >= abs(p)) {
                comp[ch] = comp[ch] + ((sum[ch] - s) + p);
            } else {
                comp[ch] = comp[ch] + ((p - s) + sum[ch]);
            }
            sum[ch] = s;
            comp[ch] = comp[ch] + e;
        }
    }
    let out = (y * params.width + x) * c;
    for (var ch = 0u; ch < c; ch = ch + 1u) {
        dst[out + ch] = sum[ch] + comp[ch];
    }
}
