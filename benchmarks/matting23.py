"""Offline CPU trial for pinned portrait models. Run once per model for independent RSS."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import sys
from time import perf_counter

import cv2
import numpy as np
import onnxruntime as ort

from tone_relay import portrait_matte as matte
from tone_relay.compute import CPU, inference_session
from tone_relay.model_store import BIREFNET
from benchmarks.subject_22 import peak_rss_bytes

PINS = json.loads(Path(__file__).with_name('matting23-pins.json').read_text(encoding='utf-8'))
METHODS = ('mod', 'mod_fp16', 'mod_quantized', 'vit', 'vit8', 'hr', 'subject')


def digest(path):
    with path.open('rb') as file:
        return file_digest(file, 'sha256').hexdigest()


def refine_input(rgb, prior):
    if prior.shape != rgb.shape[:2] or not np.isfinite(prior).all():
        raise ValueError('A matching subject probability map is required')
    h, w = prior.shape
    tri = np.full(prior.shape, 128 / 255, np.float32)
    kernel = np.ones((17, 17), np.uint8)
    for known, value in ((prior < .1, 0), (prior > .9, 1)):
        tri[cv2.erode(known.astype(np.uint8), kernel) > 0] = value
    pixels = np.dstack((rgb.astype(np.float32) / 127.5 - 1, tri))
    padded = np.pad(pixels, ((0, -h % 32), (0, -w % 32), (0, 0)))
    return np.ascontiguousarray(padded.transpose(2, 0, 1)[None]), tri


def trial(method, rgb, path, prior):
    if method == 'mod':
        return matte.portrait_alpha(rgb, weight=path)[0]
    if method == 'subject':
        from tone_relay.ai_masks import subject_probability
        out, _, used = subject_probability(rgb, gpu=False, strict=True, selection=(BIREFNET, path))
        if used != BIREFNET:
            raise RuntimeError('Unexpected baseline selection')
        return cv2.resize(out, rgb.shape[:2][::-1], interpolation=cv2.INTER_LINEAR)

    if method == 'hr':
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.enable_cpu_mem_arena = False
        options.enable_mem_pattern = False
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
        options.add_session_config_entry('session.disable_prepacking', '1')
        session = ort.InferenceSession(str(path), sess_options=options, providers=[CPU])
        x = cv2.resize(rgb, (2048, 2048)).astype(np.float32) / 255
        x -= np.array([.485, .456, .406], np.float32)
        x /= np.array([.229, .224, .225], np.float32)
        x = np.ascontiguousarray(x.transpose(2, 0, 1)[None])
        return matte._restore(session.run(['alpha'], {'image': x})[0], x, rgb.shape)

    session = inference_session(ort, path, CPU, threads=2)
    if method.startswith('vit'):
        x, tri = refine_input(rgb, prior)
        raw = session.run(['alphas'], {'pixel_values': x})[0]
        if raw.shape != (1, 1, *x.shape[-2:]) or not np.isfinite(raw).all():
            raise ValueError('Unexpected ViTMatte output')
        alpha = raw[0, 0, :tri.shape[0], :tri.shape[1]]
        return np.where((tri == 0) | (tri == 1), tri, alpha)
    x = matte._tensor(rgb)
    return matte._restore(session.run(['output'], {'input': x})[0], x, rgb.shape)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('method', choices=METHODS)
    parser.add_argument('weight', type=Path)
    parser.add_argument('cache', type=Path, help='Private local scratch for alpha maps')
    parser.add_argument('images', nargs='+', type=Path)
    parser.add_argument('--repeats', type=int, default=2)
    args = parser.parse_args()
    if args.repeats < 2:
        parser.error('At least two attempts are required')
    model = args.method
    checksum = digest(args.weight)
    expected = BIREFNET.files[0].sha256 if model == 'subject' else PINS[model]['sha256']
    if checksum != expected:
        parser.error('The file does not match the pinned SHA-256')
    if model == 'hr':
        if not sys.platform.startswith('linux'):
            parser.error('HR requires a Linux address-space cap')
        import resource
        cap = 3 * 1024**3
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    args.cache.mkdir(exist_ok=True, parents=True)
    records = []
    report = dict(method=model, sha256=checksum, ort=ort.__version__, provider=CPU,
                  repeats_requested=args.repeats, records=records)
    for image in args.images:
        key = digest(image)
        rgb = cv2.cvtColor(cv2.imread(str(image)), cv2.COLOR_BGR2RGB)
        if max(rgb.shape) > 1024:
            raise ValueError('Use source crops of 1024 px or smaller for this CPU comparison')
        prior = None
        if model.startswith('vit'):
            prior = np.load(args.cache / f'subject-{key}.npy', allow_pickle=False)
        reference = None
        result = dict(photo=key, shape=list(rgb.shape), seconds=[], repeat_max_abs_delta=0.0)
        records.append(result)
        for _ in range(args.repeats):
            start = perf_counter()
            try:
                alpha = trial(model, rgb, args.weight, prior)
            except Exception as error:
                if len(result['seconds']) < 2:
                    result['repeat_max_abs_delta'] = None
                result.update(error=type(error).__name__, allocation_failure='bad_alloc' in str(error),
                              failed_seconds=perf_counter() - start, peak_rss_bytes=peak_rss_bytes())
                print(json.dumps(report, indent=2))
                return 1
            result['seconds'].append(perf_counter() - start)
            if alpha.shape != rgb.shape[:2] or not np.isfinite(alpha).all() or np.ptp(alpha) == 0:
                raise ValueError('Invalid inference result')
            if reference is None:
                reference = alpha.copy()
            result['repeat_max_abs_delta'] = max(result['repeat_max_abs_delta'],
                                                  float(np.max(np.abs(reference - alpha))))
        result.update(peak_rss_bytes=peak_rss_bytes(), min=float(alpha.min()), max=float(alpha.max()),
                      partial_pixels=int(np.sum((alpha > .05) & (alpha < .95))))
        if model != 'subject':
            for other in ('mod', 'subject', 'vit'):
                saved = args.cache / f'{other}-{key}.npy'
                if other != model and saved.exists():
                    # Diagnostic disagreement only. None of these outputs is ground truth.
                    result[f'mean_abs_vs_{other}'] = float(np.mean(np.abs(alpha - np.load(saved))))
        np.save(args.cache / f'{model}-{key}.npy', alpha)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
