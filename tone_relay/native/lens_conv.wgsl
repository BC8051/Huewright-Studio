// ToneRelay Lens Blur · aperture correlation on the GPU (WebGPU / WGSL), 2.4.1 product candidate.
//
// From the F7 research kernel (research/lens-blur-f7 @ ac734a5). wgpu translates it to Metal
// (Apple Silicon, Intel Mac), D3D12 or Vulkan (Windows, NVIDIA/AMD/Intel). Contract identical to
// lens_native.correlate / cv2.filter2D(BORDER_REPLICATE): correlation of a replicate-padded float32
// H x W x C image (C <= 8) with a list of nonzero taps, in row-major tap order.
//
// Accuracy: each product is split into its rounded value and exact error with fma (TwoProduct) and
// both are accumulated with Neumaier compensation (Ogita, Rump & Oishi "dot2"), which behaves like a
// sum carried in about twice the working precision. Plain float32 sums failed the F7 render gate.
//
// Two entry points with the same arithmetic in the same order, so they agree bit for bit:
//   correlate        one invocation per output pixel, all reads from the storage buffer.
//   correlate_tiled  16 x 16 outputs per workgroup; each channel's input footprint (at most 48 x 48,
//                    i.e. kernels up to 33 x 33) is staged in workgroup memory first.

struct Params {
    height: u32,        // output rows in this band
    width: u32,
    channels: u32,
    padded_width: u32,
    taps: u32,
    kh: u32,
    kw: u32,
    _pad: u32,
};

@group(0) @binding(0) var<uniform> params: Params;
@group(0) @binding(1) var<storage, read> src: array<f32>;
@group(0) @binding(2) var<storage, read> taps: array<vec4<f32>>;   // (row, column, weight, 0)
@group(0) @binding(3) var<storage, read_write> dst: array<f32>;

const TILE: u32 = 16u;
const SPAN: u32 = 48u;          // TILE + 32: largest staged halo
var<workgroup> tile: array<f32, 2304>;

fn accumulate(sum: ptr<function, f32>, comp: ptr<function, f32>, a: f32, w: f32) {
    let p = a * w;
    let e = fma(a, w, -p);
    let s = *sum + p;
    if (abs(*sum) >= abs(p)) {
        *comp = *comp + ((*sum - s) + p);
    } else {
        *comp = *comp + ((p - s) + *sum);
    }
    *sum = s;
    *comp = *comp + e;
}

@compute @workgroup_size(8, 8, 1)
fn correlate(@builtin(global_invocation_id) id: vec3<u32>) {
    let x = id.x;
    let y = id.y;
    if (x >= params.width || y >= params.height) {
        return;
    }
    let c = params.channels;
    for (var ch = 0u; ch < c; ch = ch + 1u) {
        var sum = 0.0;
        var comp = 0.0;
        for (var t = 0u; t < params.taps; t = t + 1u) {
            let tap = taps[t];
            let a = src[((y + u32(tap.x)) * params.padded_width + x + u32(tap.y)) * c + ch];
            accumulate(&sum, &comp, a, tap.z);
        }
        dst[(y * params.width + x) * c + ch] = sum + comp;
    }
}

@compute @workgroup_size(16, 16, 1)
fn correlate_tiled(@builtin(workgroup_id) group: vec3<u32>, @builtin(local_invocation_id) lid: vec3<u32>) {
    let x0 = group.x * TILE;
    let y0 = group.y * TILE;
    let x = x0 + lid.x;
    let y = y0 + lid.y;
    let inside = x < params.width && y < params.height;
    let c = params.channels;
    let rows = TILE + params.kh - 1u;
    let cols = TILE + params.kw - 1u;
    let src_rows = params.height + params.kh - 1u;
    let me = lid.y * TILE + lid.x;
    for (var ch = 0u; ch < c; ch = ch + 1u) {
        for (var i = me; i < rows * cols; i = i + TILE * TILE) {
            let r = i / cols;
            let q = i % cols;
            var v = 0.0;
            if (y0 + r < src_rows && x0 + q < params.padded_width) {
                v = src[((y0 + r) * params.padded_width + x0 + q) * c + ch];
            }
            tile[r * SPAN + q] = v;
        }
        workgroupBarrier();
        if (inside) {
            var sum = 0.0;
            var comp = 0.0;
            for (var t = 0u; t < params.taps; t = t + 1u) {
                let tap = taps[t];
                let a = tile[(lid.y + u32(tap.x)) * SPAN + lid.x + u32(tap.y)];
                accumulate(&sum, &comp, a, tap.z);
            }
            dst[(y * params.width + x) * c + ch] = sum + comp;
        }
        workgroupBarrier();
    }
}
