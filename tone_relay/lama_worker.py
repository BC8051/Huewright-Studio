"""LaMa's ONNX Runtime session in its own interpreter (Studio 2.5, 2026-12-22).

ONNX Runtime's Python binding keeps the global interpreter lock for the whole of InferenceSession creation. For LaMa
that is 2.4-15.7 s on the hosted runners (model_session_probe), so the first AI repair after the app started froze
the editor's window for that long. Here the session lives in a separate process: the editor waits for it on a pipe,
which does not hold its lock. Same ONNX Runtime, same options, same input and output arrays.

Run as a script (`python -I -B worker.py`); never import the editor, Qt or tone_relay here.
Protocol on stdin/stdout, one request at a time:
  frame   = b'TRL1' + uint32 big-endian JSON length + JSON (ASCII) [+ raw array bytes]
  request = {"op": "open", "path": str, "threads": int} | {"op": "run", "image": shape, "mask": shape} + float32 data
            | {"op": "exit"}
            2.8, for another model on a GPU provider (compute.inference_session, apart=True):
            {"op": "open", ..., "provider": str, "configuration": {str: str | int}, "cpu_nodes": bool}
            | {"op": "infer", "name": str, "shape": shape} + float32 data; the reply is the model's first output
  reply   = {"ok": true, ...} [+ float32 data] | {"ok": false, "type": exception class name, "message": str}
"""
import json
import math
import struct
import sys

MAGIC = b'TRL1'
LIMIT = 1 << 16                      # JSON bytes
SIDE = 512


def read_exact(stream, size):
    data = bytearray(size)
    view = memoryview(data)
    while len(view):
        n = stream.readinto(view)
        if not n:
            raise EOFError
        view = view[n:]
    return data


def read_frame(stream):
    head = stream.read(8)
    if not head:
        return None
    if len(head) != 8 or head[:4] != MAGIC:
        raise ValueError('bad frame')
    size, = struct.unpack('!I', head[4:])
    if not 0 < size <= LIMIT:
        raise ValueError('bad frame size')
    return json.loads(read_exact(stream, size).decode('ascii'))


def write_frame(stream, fields, payload=None):
    packet = json.dumps(fields, ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode('ascii')
    stream.write(MAGIC + struct.pack('!I', len(packet)) + packet)
    if payload is not None:
        stream.write(payload)
    stream.flush()


def ports(items):
    return [{'name': port.name, 'type': port.type, 'shape': list(port.shape)} for port in items]


def array_shape(value):
    if (not isinstance(value, list) or len(value) != 4 or not all(isinstance(n, int) and 0 < n <= SIDE for n in value)
            or math.prod(value) > 3 * SIDE * SIDE):
        raise ValueError('bad array shape')
    return tuple(value)


def gpu_session(ort, request):
    """The options of compute.inference_session."""
    provider = str(request['provider'])
    options = ort.SessionOptions()
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.intra_op_num_threads = int(request['threads'])
    options.enable_mem_pattern = provider != 'DmlExecutionProvider'
    if not request.get('cpu_nodes'):
        options.add_session_config_entry('session.disable_cpu_ep_fallback', '1')
    session = ort.InferenceSession(str(request['path']), sess_options=options,
                                   providers=[(provider, dict(request.get('configuration') or {}))])
    session.disable_fallback()
    return session


def main():
    source, sink = sys.stdin.buffer, sys.stdout.buffer
    session = None
    np = ort = None
    while True:
        request = read_frame(source)
        if request is None or request.get('op') == 'exit':
            return 0
        try:
            if np is None:
                import numpy as np
                import onnxruntime as ort
            if request['op'] == 'open':
                session = None
                if 'provider' in request:
                    session = gpu_session(ort, request)
                else:
                    options = ort.SessionOptions()
                    options.intra_op_num_threads = int(request['threads'])
                    options.inter_op_num_threads = 1
                    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
                    session = ort.InferenceSession(str(request['path']), sess_options=options,
                                                   providers=['CPUExecutionProvider'])
                write_frame(sink, {'ok': True, 'providers': session.get_providers(),
                                   'inputs': ports(session.get_inputs()), 'outputs': ports(session.get_outputs())})
            elif request['op'] in ('run', 'infer'):
                one = request['op'] == 'infer'
                try:
                    shapes = ((array_shape(request.get('shape')),) if one else
                              (array_shape(request.get('image')), array_shape(request.get('mask'))))
                except ValueError as error:      # the payload length is unknown: the stream cannot be resynchronised
                    write_frame(sink, {'ok': False, 'type': 'ValueError', 'message': str(error)})
                    return 2
                feeds = [np.frombuffer(read_exact(source, 4 * math.prod(shape)), np.float32).reshape(shape)
                         for shape in shapes]
                if session is None:
                    raise RuntimeError('no session')
                result = (session.run(None, {str(request['name']): feeds[0]}) if one else
                          session.run(['output'], {'image': feeds[0], 'mask': feeds[1]}))[0]
                result = np.ascontiguousarray(result)
                write_frame(sink, {'ok': True, 'shape': list(result.shape), 'dtype': str(result.dtype)},
                            result.tobytes())
            else:
                raise ValueError('unknown request')
        except (EOFError, BrokenPipeError):
            return 1
        except BaseException as error:  # noqa: BLE001 - reported to the editor, which owns the retry policy
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise
            write_frame(sink, {'ok': False, 'type': type(error).__name__, 'message': str(error)[:2000]})


if __name__ == '__main__':
    sys.exit(main())
