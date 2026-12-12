"""Execution provider discovery for optional local inference."""
import sys

CPU = 'CPUExecutionProvider'
CUDA = 'CUDAExecutionProvider'
COREML = 'CoreMLExecutionProvider'
DIRECTML = 'DmlExecutionProvider'
LABELS = {CPU: 'CPU', CUDA: 'NVIDIA CUDA', COREML: 'Core ML · CPU/GPU', DIRECTML: 'DirectML · GPU'}


def inference_providers(ort, gpu):
    if not gpu:
        return (CPU,)
    available = set(ort.get_available_providers())
    native = {'darwin': COREML, 'win32': DIRECTML}.get(sys.platform)
    return (*tuple(provider for provider in (CUDA, native) if provider in available), CPU)


def inference_session(ort, path, provider, *, threads=3, static_input=False):
    options = ort.SessionOptions()
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.intra_op_num_threads = threads
    configuration = {}
    if provider == COREML:
        configuration = {'ModelFormat': 'MLProgram', 'MLComputeUnits': 'CPUAndGPU',
                         'RequireStaticInputShapes': '1' if static_input else '0'}
    elif provider == DIRECTML:
        options.enable_mem_pattern = False
        configuration = {'device_id': 0}
    if provider != CPU:
        options.add_session_config_entry('session.disable_cpu_ep_fallback', '1')
    session = ort.InferenceSession(str(path), sess_options=options, providers=[(provider, configuration)])
    session.disable_fallback()
    if session.get_providers()[0] != provider:
        raise RuntimeError(f'無法使用 {provider}')
    return session
