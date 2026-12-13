"""Verify three pinned samples, capture the native FP32 boundary and RAW metadata."""
from pathlib import Path
import argparse
import json
from dataclasses import asdict

import cv2
import numpy as np
import rawpy
from scripts.fetch_raw_qa import FIXTURES
from tone_relay.raw_engine import RawOptions, develop_scene
from .contract import Frame
from .repeat import file_hash


def probe(directory):
    cv2.setNumThreads(2)
    rows = []
    for name, num, url, _, sha in FIXTURES:
        path = directory / name
        if file_hash(path) != sha:
            raise ValueError('Fixture digest mismatch')
        with rawpy.imread(str(path)) as raw:
            scene = develop_scene(raw,path,RawOptions('fp32'),preview_side=640)
            frame = Frame.from_raw(scene)
            info = asdict(scene.diagnostics.sensor)
            info['pattern'] = info['pattern'].tolist()
            info.update(top_margin=raw.sizes.top_margin,left_margin=raw.sizes.left_margin)
            x = frame.rgb
            rows.append(dict(file=name,sha256=sha,license='CC0-1.0',
                             url=f'https://raw.pixls.us/getfile.php/{num}/nice/{url}',
                             sampling=info, method=scene.diagnostics.method, shape=x.shape,
                             domain=frame.domain.value, dtype=str(x.dtype),
                             min=float(x.min()),max=float(x.max()),
                             above_one_samples=int(np.count_nonzero(x>1)),
                             negative_samples=int(np.count_nonzero(x<0)),
                             ev_roundtrip=bool(np.array_equal(frame.expose(2).expose(-2).rgb,x))))
        if file_hash(path) != sha:
            raise RuntimeError('Source changed')
    return rows


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path)
    print(json.dumps(probe(p.parse_args().directory),indent=2,allow_nan=False))
