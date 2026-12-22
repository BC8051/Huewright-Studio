"""How long each model session takes to create, per provider the app tries by itself.

ONNX Runtime's Python binding keeps the global interpreter lock for the whole of InferenceSession creation
(owner hang report 2026-12-20: main thread in take_gil, worker in InferenceSession::Initialize ->
CoreMLExecutionProvider::Compile). Every second measured here is therefore a second in which the editor's window
cannot respond, the first time that model is used after the app starts.

Covers what the editor does without any experimental switch: Depth Anything V2, U2-Net subject and sky, BiRefNet
Lite, FFDNet denoise, LaMa. Attempts the app no longer makes by itself (BiRefNet Lite on Core ML / DirectML) are
listed as skipped, not run: that compile is what froze the editor.

LaMa (2026-12-22) creates its session in a helper interpreter (tone_relay/lama_worker.py), so its row measures what
the window actually loses: the longest stretch in which this interpreter's lock was unavailable while the app's own
LaMa session was being opened, not the wall time of the creation.

usage: model_session_probe.py RECEIPT.json
"""
import json
from pathlib import Path
import platform
import sys
import threading
from time import perf_counter, sleep

import onnxruntime as ort

from tone_relay import ai_masks, denoise, lama
from tone_relay.compute import COREML, CPU, DIRECTML, inference_providers, inference_session
from tone_relay.model_store import BIREFNET, DEPTH_FP32, store

# One model's default attempts together: what the first use of that feature costs the window.
LIMIT = 15.


def timed(create):
    start = perf_counter()
    try:
        session = create()
    except Exception as error:
        return round(perf_counter() - start, 2), f'refused: {str(error).splitlines()[0][:160]}'
    providers = session.get_providers()
    del session
    return round(perf_counter() - start, 2), f'created on {providers[0]}'


def lock_held(create):
    """Run `create` on a worker thread, as the editor does, and return the longest gap between 5 ms ticks of this
    thread: the time the interpreter lock was held, i.e. the window could not run."""
    result, done = {}, threading.Event()

    def work():
        start = perf_counter()
        try:
            session = create()
            result['outcome'] = f'created on {session.get_providers()[0]} ({type(session).__name__})'
            close = getattr(session, 'close', None)
            if close is not None:
                close()
        except Exception as error:
            result['outcome'] = f'refused: {str(error).splitlines()[0][:160]}'
        result['wall'] = perf_counter() - start
        done.set()

    worker = threading.Thread(target=work)
    last, longest = perf_counter(), 0.
    worker.start()
    while not done.is_set():
        sleep(.005)
        now = perf_counter()
        longest, last = max(longest, now - last), now
    worker.join()
    return round(longest, 2), f"{result['outcome']}, wall {result['wall']:.2f} s"


def cpu_basic(path, threads):
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    return ort.InferenceSession(str(path), sess_options=options, providers=[CPU])


def main(receipt):
    manager = store()
    gpu = inference_providers(ort, True)            # what "use the GPU" means on this machine: (.., CPU)
    rows = []

    def attempt(model, provider, create, default=True, measure=timed):
        seconds, outcome = measure(create) if default else (None, 'not attempted by default')
        rows.append({'model': model, 'provider': provider, 'seconds': seconds, 'outcome': outcome, 'default': default})
        print(f'{model:28} {provider:28} {"-" if seconds is None else seconds:>7}  {outcome}', flush=True)

    depth = manager.location(DEPTH_FP32) if manager is not None else None
    if depth is not None:
        path = depth / DEPTH_FP32.files[0].name
        for provider in gpu:
            attempt('Depth Anything V2 Small', provider, lambda p=provider: inference_session(ort, path, p))
    bire = manager.location(BIREFNET) if manager is not None else None
    if bire is not None:
        path = bire / BIREFNET.files[0].name
        for provider in gpu:
            skipped = provider in (COREML, DIRECTML)        # ai_masks._birefnet, unless the Lens GPU switch is on
            attempt('BiRefNet Lite', provider, lambda p=provider: ai_masks._subject_onnx_session(ort, path, p),
                    default=not skipped)
    for kind, name in ai_masks._MODELS.items():
        path = ai_masks.ASSETS / name
        if path.exists():
            attempt(f'U2-Net {kind}', CPU, lambda p=path: cpu_basic(p, 4))
    if denoise._MODEL.exists():
        for provider in gpu:
            attempt('FFDNet denoise', provider, lambda p=provider: denoise._new_session(ort, p))
    if lama.MODEL.exists():
        lama.clear_session()
        attempt('LaMa', CPU, lambda: lama._open_session(lama.MODEL), measure=lock_held)

    per_model = {}
    for row in rows:
        if row['default']:
            per_model[row['model']] = round(per_model.get(row['model'], 0.) + row['seconds'], 2)
    data = {'platform': platform.platform(), 'architecture': platform.machine(),
            'onnxruntime': ort.__version__, 'available_providers': ort.get_available_providers(),
            'providers_tried_with_gpu_on': list(gpu), 'attempts': rows,
            'first_use_seconds_per_model': per_model, 'limit_seconds': LIMIT}
    receipt.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'first_use_seconds_per_model': per_model}, ensure_ascii=False), flush=True)
    slow = {model: seconds for model, seconds in per_model.items() if seconds >= LIMIT}
    assert not slow, f'session creation keeps the interface from responding for too long: {slow}'
    assert rows, 'no model was found to probe'
    print('Model session creation stays inside the limit on every default path', flush=True)


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())
