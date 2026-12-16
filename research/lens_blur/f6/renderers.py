"""F6 Renderer Arena: third-party and independent renderers on CPU.

* BokehMe (CVPR 2022, Apache-2.0 code and checkpoints in JuewenPeng/BokehMe
  @8b3ed556dc146207c9bb39fccd078a113f8d1bd8). The classical renderer is a C
  port of its CUDA kernel; ARNet/IUNet run through ONNX graphs built here from
  the published architecture, with weights read by a restricted unpickler
  (tensor rebuild only, no code execution). The pipeline follows demo.py.
* Dr.Bokeh-style: independent prototype of the paper's equations. The
  official DrBokeh-Src has no license file and needs CUDA; it was not run.
"""
from collections import OrderedDict
import ctypes
import hashlib
import io
import math
import pickle
from pathlib import Path
import subprocess
import zipfile

import cv2
import numpy as np

NATIVE = Path(__file__).with_name('native')
CACHE = Path.home() / '.cache' / 'tonerelay-f6'
BOKEHME_SHA = {'arnet.pth': '6c7dba6f32e3afc8e984eb5adfecfea5d13b6f4ebd132a5a890beba384be4752',
               'iunet.pth': '6df927797a1657ba700410d43a9434f98268fe5888553d30ebb9f1fd7130a02d'}
_LIB = None


def lib():
    global _LIB
    if _LIB is None:
        src = NATIVE / 'scatter.c'
        tag = hashlib.sha256(src.read_bytes()).hexdigest()[:12]
        so = CACHE / f'scatter-{tag}.so'
        if not so.exists():
            CACHE.mkdir(parents=True, exist_ok=True)
            subprocess.run(['gcc', '-O3', '-march=native', '-shared', '-fPIC', str(src), '-o', str(so), '-lm'],
                           check=True)
        _LIB = ctypes.CDLL(str(so))
    return _LIB


def _p(a, t=ctypes.c_float):
    return a.ctypes.data_as(ctypes.POINTER(t))


# ---------------------------------------------------------------- BokehMe ---

def bokehme_classical(image, defocus_px):
    """image: h*w*3 float (already ^gamma), defocus_px: signed CoC radius (px)."""
    img = np.ascontiguousarray(image, np.float32)
    d = np.ascontiguousarray(defocus_px, np.float32)
    h, w = d.shape
    cum = np.zeros((h, w, 3), np.float32)
    wsum = np.zeros((h, w), np.float32)
    dil = np.ascontiguousarray(np.trunc(d).astype(np.int32))
    lib().bokehme_scatter(h, w, _p(img), _p(d), _p(cum), _p(wsum), _p(dil, ctypes.c_int))
    return cum / wsum[..., None], dil.astype(np.float32)


class _Restricted(pickle.Unpickler):
    """Rebuild tensors from a torch zip checkpoint without importing torch."""

    def __init__(self, data, archive, prefix):
        super().__init__(data)
        self.archive, self.prefix = archive, prefix

    def find_class(self, module, name):
        if (module, name) == ('torch._utils', '_rebuild_tensor_v2'):
            return self._tensor
        if (module, name) == ('collections', 'OrderedDict'):
            return OrderedDict
        if module == 'torch' and name.endswith('Storage'):
            return name
        if (module, name) == ('_codecs', 'encode'):   # bytes payload of numpy pickles
            import codecs
            return codecs.encode
        # Plain numpy data (e.g. metadata arrays saved next to the model).
        if (module, name) in {('numpy.core.multiarray', '_reconstruct'), ('numpy', 'ndarray'),
                              ('numpy', 'dtype'), ('numpy.core.multiarray', 'scalar')}:
            import numpy._core.multiarray as ma
            return {'_reconstruct': ma._reconstruct, 'ndarray': np.ndarray, 'dtype': np.dtype,
                    'scalar': ma.scalar}[name]
        raise pickle.UnpicklingError(f'blocked {module}.{name}')

    def persistent_load(self, pid):
        kind, storage, key, _location, numel = pid
        if kind != 'storage' or storage != 'FloatStorage':
            raise pickle.UnpicklingError('unexpected storage')
        raw = self.archive.read(f'{self.prefix}/data/{key}')
        return np.frombuffer(raw, np.float32, count=numel)

    @staticmethod
    def _tensor(storage, offset, size, stride, *_):
        if not size:
            return storage[offset].copy()
        return np.lib.stride_tricks.as_strided(storage[offset:], size, [s * 4 for s in stride]).copy()


def load_checkpoint(path):
    path = Path(path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != BOKEHME_SHA[path.name]:
        raise ValueError('Unexpected BokehMe checkpoint ' + path.name)
    with zipfile.ZipFile(path) as z:
        prefix = z.namelist()[0].split('/')[0]
        data = _Restricted(io.BytesIO(z.read(f'{prefix}/data.pkl')), z, prefix).load()
    return data['model']


def _graph(weights, cin, name):
    import onnx
    from onnx import TensorProto, helper, numpy_helper
    nodes, inits = [], []

    def conv(x, key, act=True):
        w, b = weights[f'{key}.conv.weight'], weights[f'{key}.conv.bias']
        inits.extend([numpy_helper.from_array(w, key + '.w'), numpy_helper.from_array(b, key + '.b')])
        y = key + '.y'
        nodes.append(helper.make_node('Conv', [x, key + '.w', key + '.b'], [y], pads=[1, 1, 1, 1]))
        if act:
            nodes.append(helper.make_node('Elu', [y], [y + 'e'], alpha=1.0))
            return y + 'e'
        return y

    x = conv('x', 'conv0')
    for i in range(3):   # BlockStack, connect_mode 'distinct_source': x = block(x) + x
        t = conv(conv(x, f'block_stack.blocks.{i}.0'), f'block_stack.blocks.{i}.1')
        nodes.append(helper.make_node('Add', [t, x], [f'res{i}']))
        x = f'res{i}'
    out = conv(x, 'conv1', act=False)
    g = helper.make_graph(nodes, name, [helper.make_tensor_value_info('x', TensorProto.FLOAT, [1, cin, None, None])],
                          [helper.make_tensor_value_info(out, TensorProto.FLOAT, [1, None, None, None])], inits)
    m = helper.make_model(g, opset_imports=[helper.make_opsetid('', 17)], ir_version=8)
    onnx.checker.check_model(m)
    return m.SerializeToString()


def _interp(x, size):
    """torch F.interpolate bilinear align_corners=True on (c,h,w)."""
    c, h, w = x.shape
    H, W = size
    ys = np.linspace(0, h - 1, H, dtype=np.float32) if H > 1 else np.zeros(1, np.float32)
    xs = np.linspace(0, w - 1, W, dtype=np.float32) if W > 1 else np.zeros(1, np.float32)
    mx, my = np.meshgrid(xs, ys)
    return np.stack([cv2.remap(ch, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE) for ch in x])


def _s2d(x, f=2):
    c, h, w = x.shape
    x = x.reshape(c, h // f, f, w // f, f).transpose(0, 2, 4, 1, 3)
    return x.reshape(c * f * f, h // f, w // f)


def _d2s(x, f=2):
    c, h, w = x.shape
    x = x.reshape(c // (f * f), f, f, h, w).transpose(0, 3, 1, 4, 2)
    return x.reshape(c // (f * f), h * f, w * f)


class BokehMe:
    def __init__(self, checkpoints):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1

        def model(name, cin):
            # Graphs are built once (needs the onnx package) and cached by
            # checkpoint SHA so the Studio research env only needs ORT.
            cached = CACHE / f'{name}-{BOKEHME_SHA[name + ".pth"][:12]}.onnx'
            if not cached.exists():
                CACHE.mkdir(parents=True, exist_ok=True)
                cached.write_bytes(_graph(load_checkpoint(Path(checkpoints) / f'{name}.pth'), cin, name))
            return ort.InferenceSession(str(cached), opts, providers=['CPUExecutionProvider'])
        self.ar = model('arnet', 17)
        self.iu = model('iunet', 20)

    def _run(self, sess, x):
        return sess.run(None, {'x': x[None].astype(np.float32)})[0][0]

    def arnet(self, image, defocus, gamma):
        _, h, w = image.shape
        x = _interp(np.concatenate([image, defocus]), (h // 2 * 2, w // 2 * 2))
        x = _s2d(x)
        x = np.concatenate([x, np.full_like(x[:1], gamma)])
        y = _interp(_d2s(self._run(self.ar, x)), (h, w))
        return y[:-1], 1 / (1 + np.exp(-y[-1:]))

    def iunet(self, image, defocus, coarse, gamma):
        _, h, w = image.shape
        x = _s2d(_interp(np.concatenate([image, defocus]), (h // 2 * 2, w // 2 * 2)))
        if coarse.shape[1:] != x.shape[1:]:
            coarse = np.stack([cv2.resize(c, x.shape[:0:-1], interpolation=cv2.INTER_LINEAR) for c in coarse])
        x = np.concatenate([x, coarse, np.full_like(x[:1], gamma)])
        return _interp(_d2s(self._run(self.iu, x)), (h, w))

    def render(self, image, disp, disp_focus, K, gamma=4., highlight=False, defocus_scale=10., gmin=1., gmax=5.):
        """Follows BokehMe demo.py `pipeline`. image: h*w*3 sRGB-like [0,1]."""
        img = np.asarray(image, np.float32)
        disp = np.asarray(disp, np.float32)
        if highlight:
            m1 = np.clip(np.tanh(200 * (np.abs(disp - disp_focus) ** 2 - .01)), 0, 1)[..., None]
            m2 = np.clip(np.tanh(10 * (img - 220 / 255)), 0, 1)
            img = img * (1 + m1 * m2 * .4)
        defocus = K * (disp - disp_focus) / defocus_scale
        classical, dil = bokehme_classical(img ** gamma, defocus * defocus_scale)
        classical = np.maximum(classical, 0) ** (1 / gamma)
        dil = dil / defocus_scale
        g = (gamma - gmin) / (gmax - gmin)
        image_c = img.transpose(2, 0, 1)
        d_c = defocus[None]
        h, w = disp.shape
        adapt = max(float(np.abs(defocus).max()), 1.)
        hs, ws = int(math.floor(h / adapt)), int(math.floor(w / adapt))   # scale_factor=1/adapt
        neural, err = self.arnet(_interp(image_c, (hs, ws)), _interp(d_c, (hs, ws)) / adapt, g)
        err = _interp(err, (h, w))[0]
        neural = np.clip(neural, 0, 1e5)

        def blurmask(dd):
            m = ((dd < 1) & (dd > -1)).astype(np.float32)
            r = int(round(.005 * (m.shape[0] + m.shape[1])))
            sig = .3 * (r - 1) + .8
            k = cv2.getGaussianKernel(2 * r + 1, sig).astype(np.float32)
            return cv2.sepFilter2D(m, -1, k, k, borderType=cv2.BORDER_REPLICATE)

        for scale in range(int(np.log2(adapt))):
            ratio = 2 ** (scale + 1) / adapt
            hr, wr = int(ratio * h), int(ratio * w)
            ir = _interp(image_c, (hr, wr))
            dr = ratio * _interp(d_c, (hr, wr))
            ddr = ratio * _interp(dil[None], (hr, wr))[0]
            refine = np.clip(self.iunet(ir, np.clip(dr, -1, 1), neural, g), 0, 1e5)
            m = blurmask(ddr)[None]
            neural = m * refine + (1 - m) * _interp(neural, (hr, wr))
        refine = np.clip(self.iunet(image_c, np.clip(d_c, -1, 1), neural, g), 0, 1e5)
        m = blurmask(dil)[None]
        neural = m * refine + (1 - m) * _interp(neural, (h, w))
        neural = neural.transpose(1, 2, 0)
        pred = classical * (1 - err[..., None]) + neural * err[..., None]
        return dict(pred=np.clip(pred, 0, 1), classical=np.clip(classical, 0, 1), neural=np.clip(neural, 0, 1),
                    error=err, defocus=defocus * defocus_scale, dilate=dil * defocus_scale)


# -------------------------------------------------------- Dr.Bokeh-style ---

def layered(layers, K, occlusion=True):
    """layers front -> back: list of (linear rgb, alpha, relative disparity d).

    Per layer: C_l = sum I a s O / sum a s O, V_l = defocused coverage.
    Composite front to back: B = sum_l V_l prod_{k<l} (1 - V_k) C_l.
    The last (backmost) layer must be opaque and hole-filled.
    """
    out = None
    trans = None
    for i, (rgb, a, d) in enumerate(layers):
        rgb = np.ascontiguousarray(rgb, np.float32)
        a = np.ascontiguousarray(a, np.float32)
        d = np.ascontiguousarray(d, np.float32)
        h, w = a.shape
        num = np.zeros((h, w, 3), np.float32)
        den, vn, vd = (np.zeros((h, w), np.float32) for _ in range(3))
        lib().layered_scatter(h, w, _p(rgb), _p(a), _p(d), ctypes.c_float(K), int(occlusion),
                              _p(num), _p(den), _p(vn), _p(vd))
        color = num / np.maximum(den, 1e-12)[..., None]
        vis = np.clip(vn / np.maximum(vd, 1e-12), 0, 1)
        if i == len(layers) - 1:
            vis = np.ones_like(vis)
            color = np.where((den > 1e-12)[..., None], color, rgb)
        if out is None:
            out, trans = color * vis[..., None], 1 - vis
        else:
            out = out + (trans * vis)[..., None] * color
            trans = trans * (1 - vis)
    return out
