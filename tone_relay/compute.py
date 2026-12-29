"""Execution provider discovery for optional local inference."""
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
import json
from pathlib import Path
import sys

CPU = 'CPUExecutionProvider'
CUDA = 'CUDAExecutionProvider'
COREML = 'CoreMLExecutionProvider'
DIRECTML = 'DmlExecutionProvider'
LABELS = {CPU: 'CPU', CUDA: 'NVIDIA CUDA', COREML: 'Core ML · CPU/GPU', DIRECTML: 'DirectML · GPU'}
_TRACE = ContextVar('inference_trace', default=None)
_FALLBACKS = {}     # stage -> (provider that failed, reason); shown in the Lens Blur backend status


def note_fallback(stage, provider, error):
    _FALLBACKS[stage] = (LABELS.get(provider, provider), str(error)[:300])


def clear_fallback(stage):
    _FALLBACKS.pop(stage, None)


def fallbacks():
    return dict(_FALLBACKS)


def _provider_events(events):
    """Count executed operators carrying an ONNX Runtime provider attribution."""
    return dict(Counter(event['args']['provider'] for event in events
                        if event.get('cat') == 'Node' and event.get('ph') == 'X'
                        and event.get('args', {}).get('provider')))


@contextmanager
def trace_inference(directory):
    """Profile newly created inference sessions on the current validation thread."""
    sessions, records = [], []
    token = _TRACE.set((Path(directory), sessions))
    try:
        yield records
    finally:
        _TRACE.reset(token)
        for provider, session in sessions:
            try:
                path = Path(session.end_profiling())
                events = _provider_events(json.loads(path.read_text(encoding='utf-8')))
                records.append({'requested': provider, 'assigned': session.get_providers(),
                                'executed_nodes': events})
                path.unlink()
            except (OSError, RuntimeError, ValueError, KeyError, TypeError):
                records.append({'requested': provider, 'executed_nodes': {},
                                'trace_unavailable': True})


def inference_providers(ort, gpu):
    if not gpu:
        return (CPU,)
    available = set(ort.get_available_providers())
    native = {'darwin': COREML, 'win32': DIRECTML}.get(sys.platform)
    return (*tuple(provider for provider in (CUDA, native) if provider in available), CPU)


def inference_session(ort, path, provider, *, threads=3, static_input=False, allow_cpu_nodes=False, apart=False,
                      arena=True):
    """allow_cpu_nodes=False keeps the 2.3 rule (every node on the GPU provider or the session is refused).
    With ONNX Runtime 1.23/1.24 that rule refuses Depth Anything V2 on both Core ML ("explicitly added the CPU
    EP … but also disabled fallback") and DirectML ("graph nodes … assigned to the default CPU EP"), so those
    sessions have always ended on the CPU. allow_cpu_nodes=True lets ONNX Runtime place unsupported nodes on
    the CPU; it is used only behind the Lens Blur experimental GPU switch until physical results decide.

    apart=True: a GPU session is made in a helper process (one float32 input, first output), because creating it
    keeps Python's lock, and with it the window, for as long as the provider compiles the model.

    arena=False: on the CPU, the memory of a run goes back to the system after it. Otherwise the session keeps the most it
    ever needed for as long as it lives (the numbers it gives are the same)."""
    options = ort.SessionOptions()
    if provider == CPU and not arena:
        options.enable_cpu_mem_arena = False
        options.enable_mem_pattern = False
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.intra_op_num_threads = threads
    configuration = {}
    if provider == COREML:
        configuration = {'ModelFormat': 'MLProgram', 'MLComputeUnits': 'CPUAndGPU',
                         'RequireStaticInputShapes': '1' if static_input else '0'}
    elif provider == DIRECTML:
        options.enable_mem_pattern = False
        configuration = {'device_id': 0}
    if provider != CPU and not allow_cpu_nodes:
        options.add_session_config_entry('session.disable_cpu_ep_fallback', '1')
    trace = _TRACE.get()
    if apart and provider != CPU and trace is None:
        from .lama import ModelProcess
        session = ModelProcess(path, threads, provider=provider, configuration=configuration, cpu_nodes=allow_cpu_nodes)
        if session.get_providers()[0] != provider:
            session.close()
            raise RuntimeError(f'無法使用 {provider}')
        return session
    if trace is not None:
        directory, sessions = trace
        options.enable_profiling = True
        options.profile_file_prefix = str(directory / f'ort-{len(sessions)}')
    session = ort.InferenceSession(str(path), sess_options=options, providers=[(provider, configuration)])
    if trace is not None:
        sessions.append((provider, session))
    session.disable_fallback()
    if session.get_providers()[0] != provider:
        raise RuntimeError(f'無法使用 {provider}')
    return session
