struct Parameters {
    pixels: u32,
    divisions: u32,
    reserved0: u32,
    reserved1: u32,
}

@group(0) @binding(0) var<storage, read> input_rgb: array<f32>;
@group(0) @binding(1) var<storage, read> lut: array<f32>;
@group(0) @binding(2) var<storage, read_write> output_rgb: array<f32>;
@group(0) @binding(3) var<uniform> info: Parameters;

fn lattice(index: u32) -> vec3<f32> {
    let offset = index * 3u;
    return vec3<f32>(lut[offset], lut[offset + 1u], lut[offset + 2u]);
}

@compute @workgroup_size(128)
fn apply_lut(@builtin(global_invocation_id) invocation: vec3<u32>) {
    if (invocation.x >= info.pixels) {
        return;
    }
    let offset = invocation.x * 3u;
    let rgb = vec3<f32>(input_rgb[offset], input_rgb[offset + 1u], input_rgb[offset + 2u]);
    let n = info.divisions;
    let nr = n * n;
    let position = clamp(rgb, vec3<f32>(0.), vec3<f32>(1.)) * f32(n - 1u);
    let cell = min(vec3<u32>(position), vec3<u32>(n - 2u));
    let f = position - vec3<f32>(cell);
    let origin = cell.x * nr + cell.y * n + cell.z;
    let largest = select(select(1u, n, f.y >= f.z), nr, f.x >= f.y && f.x >= f.z);
    let smallest = select(select(nr, n, f.y <= f.x), 1u, f.z <= f.y && f.z <= f.x);
    let high = max(max(f.x, f.y), f.z);
    let low = min(min(f.x, f.y), f.z);
    let middle = f.x + f.y + f.z - high - low;
    let total = nr + n + 1u;
    let result = lattice(origin) * (1. - high)
        + lattice(origin + largest) * (high - middle)
        + lattice(origin + total - smallest) * (middle - low)
        + lattice(origin + total) * low;
    output_rgb[offset] = result.x;
    output_rgb[offset + 1u] = result.y;
    output_rgb[offset + 2u] = result.z;
}
