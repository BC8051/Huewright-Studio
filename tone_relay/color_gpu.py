"""Native GPU application of the same tetrahedral RGB LUT used by the CPU."""
from pathlib import Path
import sys
from threading import Event, Lock, Thread

import numpy as np

from .color import apply_cube, as_float

WORKGROUP = 128
# Seconds the GPU may take to start (the driver compiles the shader then) and to answer once. wgpu waits for an
# answer without a limit of its own.
START_LIMIT, ANSWER_LIMIT = 60., 20.


class GpuLut:
    def __init__(self, adapter, wgpu):
        self.info = dict(adapter.info)
        self.wgpu = wgpu
        self.device = adapter.request_device_sync()
        source = Path(__file__).with_name('tetrahedral.wgsl').read_text(encoding='utf-8')
        shader = self.device.create_shader_module(code=source)
        self.pipeline = self.device.create_compute_pipeline(
            layout='auto', compute={'module': shader, 'entry_point': 'apply_lut'})
        self.parameters = self.device.create_buffer(
            size=16, usage=wgpu.BufferUsage.UNIFORM | wgpu.BufferUsage.COPY_DST)
        self.cube = None
        self.lattice = self.input = self.output = None
        self.bindings = None

    def _prepare(self, cube, byte_count):
        usage = self.wgpu.BufferUsage
        if self.cube is not cube:
            table = np.ascontiguousarray(cube, np.float32)
            if self.lattice is None or self.lattice.size != table.nbytes:
                if self.lattice is not None:
                    self.lattice.destroy()
                self.lattice = self.device.create_buffer(size=table.nbytes, usage=usage.STORAGE | usage.COPY_DST)
                self.bindings = None
            self.device.queue.write_buffer(self.lattice, 0, table)
            self.cube = cube
        if self.input is None or self.input.size < byte_count:
            if self.input is not None:
                self.input.destroy()
                self.output.destroy()
            self.input = self.device.create_buffer(size=byte_count, usage=usage.STORAGE | usage.COPY_DST)
            self.output = self.device.create_buffer(size=byte_count, usage=usage.STORAGE | usage.COPY_SRC)
            self.bindings = None
        if self.bindings is None:
            buffers = (self.input, self.lattice, self.output, self.parameters)
            self.bindings = self.device.create_bind_group(
                layout=self.pipeline.get_bind_group_layout(0),
                entries=[{'binding': index, 'resource': {'buffer': buffer, 'offset': 0, 'size': buffer.size}}
                         for index, buffer in enumerate(buffers)])

    def apply(self, image, cube):
        pixels = np.ascontiguousarray(as_float(image), dtype=np.float32)
        count = pixels.size // 3
        if count == 0:
            return pixels
        self._prepare(cube, pixels.nbytes)
        queue = self.device.queue
        queue.write_buffer(self.input, 0, pixels)
        queue.write_buffer(self.parameters, 0, np.array([count, len(cube), 0, 0], dtype=np.uint32))
        encoder = self.device.create_command_encoder()
        compute = encoder.begin_compute_pass()
        compute.set_pipeline(self.pipeline)
        compute.set_bind_group(0, self.bindings)
        compute.dispatch_workgroups((count + WORKGROUP - 1) // WORKGROUP)
        compute.end()
        queue.submit([encoder.finish()])
        return np.frombuffer(queue.read_buffer(self.output, 0, pixels.nbytes), np.float32).reshape(image.shape)


def native_adapters(wgpu):
    adapters = wgpu.gpu.enumerate_adapters_sync()
    allowed = {'darwin': ('Metal',), 'win32': ('D3D12', 'Vulkan')}.get(sys.platform, ('Vulkan', 'OpenGL'))
    supported = [adapter for adapter in adapters if adapter.info['backend_type'] in allowed
                 and adapter.info['adapter_type'] not in ('CPU', 'Unknown')]
    return sorted(supported, key=lambda adapter: (adapter.info['adapter_type'] != 'DiscreteGPU',
                                                  allowed.index(adapter.info['backend_type'])))


def _test_pipeline(mapper):
    pixels = np.array([[[0., 0., 0.], [1., 1., 1.], [.15, .72, .43],
                        [.5, .5, .4], [.4, .4, .4], [1., .42, 0.]]], dtype=np.float32)
    table = np.random.default_rng(428).random((4, 4, 4, 3), dtype=np.float32)
    if not np.allclose(mapper.apply(pixels, table), apply_cube(pixels, table), rtol=0, atol=3e-6):
        raise RuntimeError('GPU interpolation did not pass its startup check')


def _within(seconds, function, *arguments):
    """Call into the graphics driver, but do not wait for ever. A call that never returns (a driver that hangs, a
    GPU that did not come back from sleep) cannot be ended from outside, only left: so it runs in a thread of its
    own. Until 2.8 it held `ColorAccelerator.lock`, and with it every later preview and export, for good."""
    answer, done = [], Event()

    def call():
        try:
            answer.append((function(*arguments), None))
        except Exception as error:              # noqa: BLE001 - raised where the answer is waited for
            answer.append((None, error))
        done.set()

    Thread(target=call, name='color-gpu', daemon=True).start()
    if not done.wait(seconds):
        raise RuntimeError(f'GPU did not answer within {seconds:.0f} s')
    value, error = answer[0]
    if error is not None:
        raise error
    return value


class ColorAccelerator:
    def __init__(self):
        self.lock = Lock()
        self.enabled = True
        self.attempted = False
        self.mapper = None
        self.status = '自動 · 等待色彩運算'
        self.detail = ''

    def set_enabled(self, enabled):
        self.enabled = enabled

    def _initialize(self):
        self.attempted = True
        try:
            self.mapper, self.status, self.detail = _within(START_LIMIT, self._find)
        except Exception as error:
            self.status, self.detail = 'CPU · GPU 未啟用', str(error)

    @staticmethod
    def _find():
        """The mapper of the first GPU that passes the check (or None), its label, and the last failure."""
        detail = ''
        try:
            import wgpu
            for adapter in native_adapters(wgpu):
                try:
                    mapper = GpuLut(adapter, wgpu)
                    _test_pipeline(mapper)
                except Exception as error:
                    detail = str(error)
                    continue
                name = mapper.info.get('device') or mapper.info.get('description') or 'GPU'
                return mapper, f"{mapper.info['backend_type']} · {name}", ''
        except Exception as error:
            detail = str(error)
        return None, 'CPU · GPU 未啟用', detail

    def apply(self, image, cube):
        if self.enabled:
            with self.lock:
                if not self.attempted:
                    self._initialize()
                if self.mapper is not None:
                    try:
                        return _within(ANSWER_LIMIT, self.mapper.apply, image, cube)
                    except Exception as error:
                        self.mapper = None
                        self.detail = str(error)
                        self.status = 'CPU · GPU 運算已切換'
        return apply_cube(image, cube)

    def label(self):
        return self.status if self.enabled else 'CPU · 手動選用'


accelerator = ColorAccelerator()
