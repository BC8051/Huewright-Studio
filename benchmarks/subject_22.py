"""Measure a pinned subject model in a fresh local process on the supplied RGB photos."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import sys
from time import perf_counter

import numpy as np
from PIL import Image

from tone_relay.ai_masks import clear_model_sessions, subject_probability
from tone_relay.model_store import BIREFNET, SUBJECT


def peak_rss_bytes():
    try:
        from resource import RUSAGE_SELF, getrusage
    except ImportError:
        return None
    return getrusage(RUSAGE_SELF).ru_maxrss * (1 if sys.platform == 'darwin' else 1024)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', choices=['u2netp', 'birefnet-lite'], required=True)
    parser.add_argument('--weight', type=Path, required=True)
    parser.add_argument('--repeats', type=int, default=2)
    parser.add_argument('--gpu', action='store_true')
    parser.add_argument('images', type=Path, nargs='+')
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error('--repeats must be positive')
    model = SUBJECT if args.model == 'u2netp' else BIREFNET
    part = model.files[0]
    with args.weight.open('rb') as weight:
        digest = file_digest(weight, 'sha256').hexdigest()
    if args.weight.stat().st_size != part.size or digest != part.sha256:
        parser.error('Weight does not match the pinned registry entry')
    records = []
    clear_model_sessions()
    for number, path in enumerate(args.images, start=1):
        with Image.open(path) as source:
            image = np.asarray(source.convert('RGB'))
        for attempt in range(args.repeats):
            start = perf_counter()
            output, provider, used = subject_probability(
                image, gpu=args.gpu, strict=True, selection=(model, args.weight),
            )
            seconds = perf_counter() - start
            if used != model or not np.isfinite(output).all() or np.ptp(output) == 0:
                raise ValueError(f'Invalid inference output for input {number}')
            records.append({
                'input_number': number,
                'input_shape': list(image.shape),
                'output_shape': list(output.shape),
                'attempt': attempt + 1,
                'process_warm': len(records) > 0,
                'provider': provider,
                'seconds': seconds,
                'process_peak_rss_bytes': peak_rss_bytes(),
            })
    print(json.dumps({'model': model.version, 'weight_sha256': digest, 'results': records}, indent=2))


if __name__ == '__main__':
    main()
