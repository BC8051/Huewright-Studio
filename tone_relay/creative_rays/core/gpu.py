"""Optional GPU backend (WebGPU via wgpu-py → Metal on macOS, D3D12/Vulkan on Windows, Vulkan/GL on Linux).

Ports the two heavy kernels of crays8.c — the multi-pass gather (stage A) and the fused composite
(stage D) — to WGSL compute shaders. The C kernels stay the oracle: tests/test_gpu.py compares the GPU
output against them within float tolerance (the GPU's exp/pow differ in the last bits, and the
gather jitter is identical by construction). Everything else (emitter, look, receiver) is unchanged
numpy at the work resolution.

The backend reports what it actually ran on (`info()`: adapter name, backend, adapter type). A CPU
adapter (Mesa llvmpipe, Microsoft WARP/Basic Render, SwiftShader) is a software device: it proves the
shaders run, not GPU speed. `available()` is False if wgpu is missing or no adapter exists; callers
fall back to the C path.
"""
from __future__ import annotations

import os
import time

import numpy as np

_DEV = None
_INFO = None
_PIPES = {}

GATHER_WGSL = r"""
struct P {
  W: u32, H: u32, C: u32, n: u32,
  lx: f32, ly: f32, parallel_: u32, ext: f32,
  seed: u32, jitter: f32, nlv: u32, uselvl: u32,
};
@group(0) @binding(0) var<uniform> prm: P;
@group(0) @binding(1) var<storage, read> src: array<f32>;
@group(0) @binding(2) var<storage, read_write> dst: array<f32>;
@group(0) @binding(3) var<storage, read> lvl: array<u32>;      // packed 4 levels per u32
@group(0) @binding(4) var<storage, read> wt: array<f32>;       // nlv * n weights, then nlv inv, then n sc, then n kc

fn ign(x: i32, y: i32, seed: u32) -> f32 {
  let ox = f32(seed & 1023u) * 5.588238;
  let oy = f32((seed >> 10u) & 1023u) * 5.588238;
  var v = 0.06711056 * (f32(x) + ox) + 0.00583715 * (f32(y) + oy);
  v = v - floor(v);
  v = 52.9829189 * v;
  return v - floor(v);
}

@compute @workgroup_size(16, 16)
fn main(@builtin(global_invocation_id) gid: vec3<u32>) {
  let x = i32(gid.x); let y = i32(gid.y);
  let W = i32(prm.W); let H = i32(prm.H); let C = prm.C; let n = prm.n;
  if (x >= W || y >= H) { return; }
  var l: u32 = 0u;
  if (prm.uselvl == 1u) {
    let idx = u32(y) * prm.W + u32(x);
    l = (lvl[idx >> 2u] >> ((idx & 3u) * 8u)) & 255u;
    if (l >= prm.nlv) { l = prm.nlv - 1u; }
  }
  let woff = l * n;
  let ioff = prm.nlv * n;
  let soff = ioff + prm.nlv;
  let koff = soff + n;
  let px = f32(x) + 0.5; let py = f32(y) + 0.5;
  let step = prm.ext / f32(n);
  let dj = prm.jitter * (ign(x, y, prm.seed) - 0.5) * step;
  var kj = 0.0;
  if (prm.parallel_ == 0u) { kj = exp(-dj); }
  var acc: array<f32, 8>;
  for (var c = 0u; c < 8u; c = c + 1u) { acc[c] = 0.0; }
  for (var i = 0u; i < n; i = i + 1u) {
    var qx: f32; var qy: f32;
    if (prm.parallel_ == 1u) {
      let s = wt[soff + i] + dj;
      qx = px + prm.lx * s; qy = py + prm.ly * s;
    } else {
      let k = wt[koff + i] * kj;
      qx = prm.lx + (px - prm.lx) * k; qy = prm.ly + (py - prm.ly) * k;
    }
    let fx = qx - 0.5; let fy = qy - 0.5;
    if (fx <= -1.0 || fy <= -1.0 || fx >= f32(W) || fy >= f32(H)) { continue; }
    let x0 = i32(floor(fx)); let y0 = i32(floor(fy));
    let ax = fx - f32(x0); let ay = fy - f32(y0);
    let w = wt[woff + i];
    var ws = array<f32, 4>(w * (1.0 - ax) * (1.0 - ay), w * ax * (1.0 - ay), w * (1.0 - ax) * ay, w * ax * ay);
    var xs = array<i32, 4>(x0, x0 + 1, x0, x0 + 1);
    var ys = array<i32, 4>(y0, y0, y0 + 1, y0 + 1);
    for (var t = 0; t < 4; t = t + 1) {
      let xx = xs[t]; let yy = ys[t];
      if (xx >= 0 && xx < W && yy >= 0 && yy < H) {
        let base = (u32(yy) * prm.W + u32(xx)) * C;
        for (var c = 0u; c < C; c = c + 1u) { acc[c] = acc[c] + ws[t] * src[base + c]; }
      }
    }
  }
  let iv = wt[ioff + l];
  let o = (u32(y) * prm.W + u32(x)) * C;
  for (var c = 0u; c < C; c = c + 1u) { dst[o + c] = acc[c] * iv; }
}
"""

COMPOSITE_WGSL = r"""
struct P {
  W: u32, H: u32, fw: u32, fh: u32,
  sx: f32, sy: f32, mp: f32, strength: f32,
  g0: f32, g1: f32, g2: f32, screen: u32,
  out_type: u32, in_type: u32, pad0: u32, pad1: u32,
};
@group(0) @binding(0) var<uniform> prm: P;
@group(0) @binding(1) var<storage, read> img: array<u32>;      // u8: packed RGBA8 per pixel; u16: 2 u32 per pixel (R|G<<16, B)
@group(0) @binding(2) var<storage, read> lut: array<f32>;      // decode LUT (256 or 65536)
@group(0) @binding(3) var<storage, read> AB: array<f32>;
@group(0) @binding(4) var<storage, read_write> outb: array<u32>;   // u8 RGBA8 packed, or f32 bits x3

fn srgb(x: f32) -> f32 {
  if (x <= 0.0) { return 0.0; }
  if (x >= 1.0) { return 1.0; }
  if (x <= 0.0031308) { return x * 12.92; }
  return 1.055 * pow(x, 1.0 / 2.4) - 0.055;
}
fn soft(a: f32, budget: f32) -> f32 {
  let knee = 0.55 * budget; let roll = budget - knee;
  let over = a - knee;
  if (over <= 0.0) { return a; }
  var q = 0.0;
  if (roll > 1e-8) { q = over / roll; }
  return knee + roll * (1.0 - exp(-q));
}
fn tap(i: u32, c: u32) -> f32 { return AB[i * 6u + c]; }

@compute @workgroup_size(16, 16)
fn main(@builtin(global_invocation_id) gid: vec3<u32>) {
  let x = gid.x; let y = gid.y;
  if (x >= prm.W || y >= prm.H) { return; }
  let pix = y * prm.W + x;
  var b: vec3<f32>;
  if (prm.in_type == 0u) {
    let v = img[pix];
    b = vec3<f32>(lut[v & 255u], lut[(v >> 8u) & 255u], lut[(v >> 16u) & 255u]);
  } else {
    let v0 = img[pix * 2u]; let v1 = img[pix * 2u + 1u];
    b = vec3<f32>(lut[v0 & 65535u], lut[v0 >> 16u], lut[v1 & 65535u]);
  }
  var fx = (f32(x) + 0.5) * prm.sx - 0.5; var fy = (f32(y) + 0.5) * prm.sy - 0.5;
  fx = clamp(fx, 0.0, f32(prm.fw - 1u)); fy = clamp(fy, 0.0, f32(prm.fh - 1u));
  let ix0 = u32(fx); let iy0 = u32(fy);
  let ix1 = min(ix0 + 1u, prm.fw - 1u); let iy1 = min(iy0 + 1u, prm.fh - 1u);
  let ax = fx - f32(ix0); let ay = fy - f32(iy0);
  let i00 = iy0 * prm.fw + ix0; let i10 = iy0 * prm.fw + ix1; let i01 = iy1 * prm.fw + ix0; let i11 = iy1 * prm.fw + ix1;
  let w00 = (1.0 - ax) * (1.0 - ay); let w10 = ax * (1.0 - ay); let w01 = (1.0 - ax) * ay; let w11 = ax * ay;
  let L = vec3<f32>(0.2126, 0.7152, 0.0722);
  let guide = srgb(dot(b, L));
  var gain = vec3<f32>(prm.g0, prm.g1, prm.g2);
  var a: vec3<f32>;
  for (var c = 0u; c < 3u; c = c + 1u) {
    let A = w00 * tap(i00, c) + w10 * tap(i10, c) + w01 * tap(i01, c) + w11 * tap(i11, c);
    let B = w00 * tap(i00, c + 3u) + w10 * tap(i10, c + 3u) + w01 * tap(i01, c + 3u) + w11 * tap(i11, c + 3u);
    a[c] = max(guide * A + B, 0.0) * gain[c];
  }
  let Ya = dot(a, L);
  var o = b;
  if (a.x > 0.0 || a.y > 0.0 || a.z > 0.0) {
    if (prm.mp > 0.0 && Ya > 0.0) {
      let e = vec3<f32>(srgb(b.x), srgb(b.y), srgb(b.z));
      let mx = max(e.x, max(e.y, e.z)); let mn = min(e.x, min(e.y, e.z));
      let chroma = (mx - mn) / max(mx, 1e-4);
      let vis = clamp((mx - 0.12) / 0.2, 0.0, 1.0);
      let t = clamp((chroma - 0.35) / 0.3, 0.0, 1.0);
      let m = prm.mp * t * t * (3.0 - 2.0 * t) * vis;
      if (m > 0.0) {
        let cc = a / max(Ya, 1e-8);
        let bc = b * cc;
        let Yi = dot(bc, L);
        var g = 0.0;
        if (Yi > 1e-8) { g = min(Ya / Yi, 2.5); }
        let rest = max(Ya - Yi * g, 0.0);
        a = a + m * (bc * g + cc * rest - a);
      }
    }
    if (prm.screen == 1u) {
      o = vec3<f32>(1.0) - (vec3<f32>(1.0) - clamp(b, vec3<f32>(0.0), vec3<f32>(1.0))) * (vec3<f32>(1.0) - clamp(a, vec3<f32>(0.0), vec3<f32>(1.0)));
    } else if (prm.strength <= 0.0) {
      o = b + a;
    } else {
      let peak = max(b.x, max(b.y, b.z));
      let budget = max(0.985 - peak, 0.0);
      let am = max(max(a.x, max(a.y, a.z)), 0.0);
      let lim = soft(am, budget);
      var scale = 1.0;
      if (am > 1e-9) { scale = lim / am; }
      scale = 1.0 - prm.strength * (1.0 - scale);
      for (var c = 0u; c < 3u; c = c + 1u) {
        let o1 = b[c] + a[c] * scale;
        let res = max(a[c] - (o1 - b[c]), 0.0) * prm.strength;
        o[c] = o1 + soft(res, max(0.985 - o1, 0.0));
      }
    }
  }
  if (prm.out_type == 2u) {
    let r = u32(round(srgb(o.x) * 255.0)); let g = u32(round(srgb(o.y) * 255.0)); let bb = u32(round(srgb(o.z) * 255.0));
    outb[pix] = r | (g << 8u) | (bb << 16u) | (255u << 24u);
  } else if (prm.out_type == 1u) {
    let r = u32(round(srgb(o.x) * 65535.0)); let g = u32(round(srgb(o.y) * 65535.0)); let bb = u32(round(srgb(o.z) * 65535.0));
    outb[pix * 2u] = r | (g << 16u); outb[pix * 2u + 1u] = bb;
  } else {
    outb[pix * 3u] = bitcast<u32>(o.x); outb[pix * 3u + 1u] = bitcast<u32>(o.y); outb[pix * 3u + 2u] = bitcast<u32>(o.z);
  }
}
"""


def _device():
    global _DEV, _INFO
    if _DEV is None:
        import wgpu
        pref = os.environ.get('TONERELAY_P8_GPU_POWER', 'high-performance')
        adapter = wgpu.gpu.request_adapter_sync(power_preference=pref)
        if adapter is None:
            raise RuntimeError('no WebGPU adapter')
        lim = adapter.limits
        get = lambda k: lim.get(k, lim.get(k.replace('-', '_')))  # noqa: E731  (key style differs by version)
        _DEV = adapter.request_device_sync(required_limits={
            'max-storage-buffer-binding-size': min(int(get('max-storage-buffer-binding-size')), 1 << 30),
            'max-buffer-size': min(int(get('max-buffer-size')), (1 << 31) - 1)})
        i = adapter.info
        _INFO = dict(device=i.get('device', ''), description=i.get('description', ''),
                     adapter_type=i.get('adapter_type', ''), backend=i.get('backend_type', ''),
                     vendor_id=i.get('vendor_id'), device_id=i.get('device_id'), wgpu=wgpu.__version__,
                     software=str(i.get('adapter_type', '')).upper() == 'CPU')
    return _DEV


def available():
    if os.environ.get('TONERELAY_P8_GPU', '1') == '0':
        return False
    try:
        _device()
        return True
    except Exception:
        return False


def info():
    try:
        _device()
    except Exception as e:  # pragma: no cover
        return dict(available=False, error=str(e))
    return dict(_INFO, available=True)


def _pipe(name, code):
    if name not in _PIPES:
        dev = _device()
        sm = dev.create_shader_module(code=code)
        _PIPES[name] = dev.create_compute_pipeline(layout='auto', compute={'module': sm, 'entry_point': 'main'})
    return _PIPES[name]


def _buf(data, usage):
    import wgpu
    dev = _device()
    b = np.ascontiguousarray(data)
    if b.nbytes % 4:
        b = np.concatenate([b.view(np.uint8).ravel(), np.zeros(4 - b.nbytes % 4, np.uint8)])
    return dev.create_buffer_with_data(data=b, usage=usage | wgpu.BufferUsage.COPY_SRC)


def integrate(src, passes, lvl=None, tau_scales=None):
    """Run several gather passes on the GPU without reading back in between.

    passes: list of (lx, ly, parallel, ext, n, tau, seed, jitter) — the same arguments as
    native.scatter for each pass. Returns float32 (H, W, C)."""
    import wgpu
    src = np.ascontiguousarray(src, np.float32)
    if src.ndim == 2:
        src = src[..., None]
    H, W, C = src.shape
    if C > 8:
        raise ValueError('GPU gather supports ≤ 8 channels')
    dev = _device()
    pipe = _pipe('gather', GATHER_WGSL)
    S = wgpu.BufferUsage.STORAGE
    a = _buf(src, S)
    b = dev.create_buffer(size=src.nbytes, usage=S | wgpu.BufferUsage.COPY_SRC)
    if lvl is not None:
        lv = np.ascontiguousarray(lvl, np.uint8).ravel()
        pad = (-len(lv)) % 4
        lvb = _buf(np.concatenate([lv, np.zeros(pad, np.uint8)]).view(np.uint32), S)
        ts = np.asarray(tau_scales, np.float32)
    else:
        lvb = _buf(np.zeros(1, np.uint32), S)
        ts = np.ones(1, np.float32)
    enc = dev.create_command_encoder()
    bufs = [a, b]
    keep = []
    for k, (lx, ly, par, ext, n, tau, seed, jitter) in enumerate(passes):
        n = int(max(1, min(256, n)))
        sc = (ext * (np.arange(n, dtype=np.float32) + .5) / n).astype(np.float32)
        kc = np.exp(-sc).astype(np.float32)
        wts, invs = [], []
        for s_ in ts:
            t = tau * float(s_)
            w = np.exp(-sc * (1. / t if t > 0 else 0.)).astype(np.float32)
            wts.append(w)
            invs.append(1. / w.sum() if w.sum() > 0 else 0.)
        table = np.concatenate([np.concatenate(wts), np.asarray(invs, np.float32), sc, kc]).astype(np.float32)
        tb = _buf(table, S)
        u = np.zeros(12, np.uint32)
        f = u.view(np.float32)
        u[0], u[1], u[2], u[3] = W, H, C, n
        f[4], f[5] = lx, ly
        u[6] = 1 if par else 0
        f[7] = ext
        u[8] = int(seed) & 0xFFFFFFFF
        f[9] = jitter
        u[10], u[11] = len(ts), 1 if lvl is not None else 0
        ub = _buf(u, wgpu.BufferUsage.UNIFORM)
        bg = dev.create_bind_group(layout=pipe.get_bind_group_layout(0), entries=[
            {'binding': 0, 'resource': {'buffer': ub}}, {'binding': 1, 'resource': {'buffer': bufs[0]}},
            {'binding': 2, 'resource': {'buffer': bufs[1]}}, {'binding': 3, 'resource': {'buffer': lvb}},
            {'binding': 4, 'resource': {'buffer': tb}}])
        keep += [tb, ub, bg]
        cp = enc.begin_compute_pass()
        cp.set_pipeline(pipe)
        cp.set_bind_group(0, bg)
        cp.dispatch_workgroups((W + 15) // 16, (H + 15) // 16)
        cp.end()
        bufs = [bufs[1], bufs[0]]
    dev.queue.submit([enc.finish()])
    out = np.frombuffer(dev.queue.read_buffer(bufs[0]), np.float32)[:H * W * C].reshape(H, W, C).copy()
    return out


def composite(img, lut, AB, gain, mp, screen, strength, out_type):
    """GPU version of native.composite (out_type 0 linear f32, 1 u16 sRGB, 2 u8 sRGB)."""
    import wgpu
    img = np.ascontiguousarray(img)
    H, W = img.shape[:2]
    dev = _device()
    pipe = _pipe('composite', COMPOSITE_WGSL)
    S = wgpu.BufferUsage.STORAGE
    if img.dtype == np.uint8:
        rgba = np.empty((H, W, 4), np.uint8)
        rgba[..., :3] = img
        rgba[..., 3] = 255
        ib = _buf(rgba.view(np.uint32), S)
        it = 0
    elif img.dtype == np.uint16:
        q = np.zeros((H, W, 4), np.uint16)
        q[..., :3] = img
        ib = _buf(q.view(np.uint32), S)
        it = 1
    else:
        raise ValueError('GPU composite takes uint8/uint16 sRGB input')
    lb = _buf(np.asarray(lut, np.float32), S)
    AB = np.ascontiguousarray(AB, np.float32)
    fh, fw = AB.shape[:2]
    ab = _buf(AB, S)
    words = {2: H * W, 1: 2 * H * W, 0: 3 * H * W}[out_type]
    ob = dev.create_buffer(size=4 * words, usage=S | wgpu.BufferUsage.COPY_SRC)
    u = np.zeros(16, np.uint32)
    f = u.view(np.float32)
    u[0], u[1], u[2], u[3] = W, H, fw, fh
    f[4], f[5], f[6], f[7] = fw / W, fh / H, mp, strength
    f[8], f[9], f[10] = gain
    u[11], u[12], u[13] = 1 if screen else 0, out_type, it
    ub = _buf(u, wgpu.BufferUsage.UNIFORM)
    bg = dev.create_bind_group(layout=pipe.get_bind_group_layout(0), entries=[
        {'binding': 0, 'resource': {'buffer': ub}}, {'binding': 1, 'resource': {'buffer': ib}},
        {'binding': 2, 'resource': {'buffer': lb}}, {'binding': 3, 'resource': {'buffer': ab}},
        {'binding': 4, 'resource': {'buffer': ob}}])
    enc = dev.create_command_encoder()
    cp = enc.begin_compute_pass()
    cp.set_pipeline(pipe)
    cp.set_bind_group(0, bg)
    cp.dispatch_workgroups((W + 15) // 16, (H + 15) // 16)
    cp.end()
    dev.queue.submit([enc.finish()])
    raw = np.frombuffer(dev.queue.read_buffer(ob), np.uint32)[:words]
    if out_type == 2:
        return raw.view(np.uint8).reshape(H, W, 4)[..., :3].copy()
    if out_type == 1:
        return raw.view(np.uint16).reshape(H, W, 4)[..., :3].copy()
    return raw.view(np.float32).reshape(H, W, 3).copy()


def benchmark(sizes=((1920, 1080),), repeats=5):
    """Times gather (3 passes, n=10, 3 ch, draft-like canvas) and composite at the given sizes."""
    rng = np.random.default_rng(0)
    res = dict(info=info(), runs=[])
    for (W, H) in sizes:
        img = (rng.random((H, W, 3)) * 255).astype(np.uint8)
        AB = (rng.random((max(8, H // 2), max(8, W // 2), 6)) * .02).astype(np.float32)
        lut = ((np.arange(256) / 255.) ** 2.2).astype(np.float32)
        cw, ch = 900, 600
        src = rng.random((ch, cw, 3), dtype=np.float32)
        passes = [(450., -200., False, 1.2 * 10 ** k / 111, 10, 1.5, 3 + k, 1.) for k in range(3)]
        integrate(src, passes)
        composite(img, lut, AB, (1., 1., 1.), .6, False, 1., 2)
        tg, tc = [], []
        for _ in range(repeats):
            t = time.perf_counter()
            integrate(src, passes)
            tg.append(time.perf_counter() - t)
            t = time.perf_counter()
            composite(img, lut, AB, (1., 1., 1.), .6, False, 1., 2)
            tc.append(time.perf_counter() - t)
        res['runs'].append(dict(display=[W, H], gather_canvas=[cw, ch], gather_ms_min=1e3 * min(tg),
                                gather_ms_median=1e3 * float(np.median(tg)), composite_ms_min=1e3 * min(tc),
                                composite_ms_median=1e3 * float(np.median(tc))))
    return res
