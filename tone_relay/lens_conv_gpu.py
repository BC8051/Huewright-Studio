"""WebGPU aperture correlation for Lens Blur (F7 research, opt-in, unverified on hardware).

Uses lens_conv.wgsl through wgpu (Metal on Apple Silicon, D3D12/Vulkan on
Windows). The CPU path stays the reference: `GpuCorrelator.check()` compares
the GPU against cv2.filter2D at start-up and refuses to run if the F7 kernel
gates are not met.

Only real GPU adapters are used by default; `allow_cpu=True` accepts a
software adapter (llvmpipe, WARP) for correctness tests, never for timing.
"""
from pathlib import Path
import sys

import numpy as np

from .lens_convolve import _as_hwc, _pad

WORKGROUP = 8


def adapters(wgpu, allow_cpu=False):
    allowed = {'darwin': ('Metal',), 'win32': ('D3D12', 'Vulkan')}.get(sys.platform, ('Vulkan', 'OpenGL'))
    found = [a for a in wgpu.gpu.enumerate_adapters_sync() if a.info['backend_type'] in allowed
             and (allow_cpu or a.info['adapter_type'] not in ('CPU', 'Unknown'))]
    return sorted(found, key=lambda a: (a.info['adapter_type'] != 'DiscreteGPU', allowed.index(a.info['backend_type'])))


class GpuCorrelator:
    def __init__(self, adapter=None, allow_cpu=False):
        import wgpu
        self.wgpu = wgpu
        if adapter is None:
            found = adapters(wgpu, allow_cpu)
            if not found:
                raise RuntimeError('No WebGPU adapter for lens convolution')
            adapter = found[0]
        self.info = dict(adapter.info)
        limits = adapter.limits
        self.device = adapter.request_device_sync(required_limits={
            'max-storage-buffer-binding-size': limits['max-storage-buffer-binding-size'],
            'max-buffer-size': limits['max-buffer-size']})
        code = Path(__file__).with_name('native').joinpath('lens_conv.wgsl').read_text(encoding='utf-8')
        self.pipeline = self.device.create_compute_pipeline(
            layout='auto', compute={'module': self.device.create_shader_module(code=code), 'entry_point': 'correlate'})
        self.limit = int(limits['max-storage-buffer-binding-size'])

    def correlate(self, data, kernel):
        data, flat = _as_hwc(data)
        h, w, c = data.shape
        if c > 8:
            raise ValueError('At most eight channels')
        k = np.asarray(kernel, np.float32)
        src = np.ascontiguousarray(_pad(data, *k.shape), np.float32)
        if src.nbytes > self.limit:
            raise MemoryError('Tile exceeds the adapter storage binding limit')
        rows, cols = np.nonzero(k)
        taps = np.zeros((max(1, rows.size), 4), np.float32)
        taps[:rows.size, 0], taps[:rows.size, 1], taps[:rows.size, 2] = rows, cols, k[rows, cols]
        usage = self.wgpu.BufferUsage
        dev = self.device
        params = np.array([h, w, c, src.shape[1], rows.size, 0, 0, 0], np.uint32)
        bufs = [dev.create_buffer_with_data(data=params, usage=usage.UNIFORM),
                dev.create_buffer_with_data(data=src, usage=usage.STORAGE),
                dev.create_buffer_with_data(data=taps, usage=usage.STORAGE),
                dev.create_buffer(size=h * w * c * 4, usage=usage.STORAGE | usage.COPY_SRC)]
        group = dev.create_bind_group(layout=self.pipeline.get_bind_group_layout(0),
                                      entries=[{'binding': i, 'resource': {'buffer': b, 'offset': 0, 'size': b.size}}
                                               for i, b in enumerate(bufs)])
        enc = dev.create_command_encoder()
        cp = enc.begin_compute_pass()
        cp.set_pipeline(self.pipeline)
        cp.set_bind_group(0, group)
        cp.dispatch_workgroups((w + WORKGROUP - 1) // WORKGROUP, (h + WORKGROUP - 1) // WORKGROUP)
        cp.end()
        dev.queue.submit([enc.finish()])
        out = np.frombuffer(dev.queue.read_buffer(bufs[3]), np.float32).reshape(h, w, c).copy()
        for b in bufs:
            b.destroy()
        return out[..., 0] if flat else out

    def check(self):
        """Start-up self test against cv2.filter2D (F7 GATES part 1). Returns max relative error."""
        import cv2
        from .bokeh_renderer import aperture
        rng = np.random.default_rng(5)
        data = rng.random((61, 73, 5), np.float32) * 4
        data[30, 30, :3] = 64.
        worst = 0.
        for k in (aperture('circle', 6.), aperture('circle', 15.9), aperture('five', 9.), aperture('circle', 9., .6, -.4)):
            ref = cv2.filter2D(data, -1, k, borderType=cv2.BORDER_REPLICATE)
            worst = max(worst, float(np.abs(self.correlate(data, k) - ref).max()) / 64.)
        if worst > 1e-5:
            raise RuntimeError(f'GPU lens convolution failed its start-up check ({worst:.2e})')
        return worst
