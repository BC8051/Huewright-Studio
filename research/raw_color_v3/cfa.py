"""Known linear truth for two existing ToneRelay interpolators. No camera calibration."""
import json
import numpy as np
from tone_relay.raw_engine import _XTRANS, _classes, demosaic


def measure():
    y, x = np.indices((240, 300), dtype=np.float32)
    tests = dict(
        slanted=(np.tanh((x-111-y*.19)*1.8)*.45+.5),
        diagonal=.5+.39*np.sin(2*np.pi*(.32*x+.15*y)),
        weave=.5+.21*np.sin(2*np.pi*.37*x)+.21*np.cos(2*np.pi*.28*y),
        sweep=.5+.41*np.sin(2*np.pi*(x*x/1200+y*.05)))
    tests = {name: np.repeat(g[..., None], 3, axis=-1) for name, g in tests.items()}
    tests['color_edges'] = np.stack([tests[k][..., 0] for k in ('slanted', 'weave', 'sweep')], -1)
    out = []
    xt = np.array([['RGB'.index(v) for v in row] for row in _XTRANS])
    for name, pattern in [('X-Trans', xt), ('Bayer', np.array([[0, 1], [1, 2]]))]:
        classes = _classes(pattern, x.shape)
        for target, truth in tests.items():
            mosaic = np.take_along_axis(truth, classes[..., None], axis=2)[..., 0]
            for method in ['linear', 'edge']:
                recon = demosaic(mosaic, classes, method=method, xtrans=name == 'X-Trans',
                                 pattern_side=len(pattern))
                if not np.array_equal(mosaic, np.take_along_axis(recon, classes[..., None], axis=2)[..., 0]):
                    raise ValueError('Measured channel changed')
                crop = np.s_[10:-10, 10:-10]
                err = recon[crop] - truth[crop]
                chroma = np.ptp(err, axis=-1)
                out.append(dict(cfa=name, target=target, method=method, measured_exact=True,
                                rmse=float(np.sqrt(np.mean(err**2))),
                                p95_channel_error_span=float(np.quantile(chroma, .95)),
                                out_of_unit=float(np.mean(np.any((recon[crop]<0)|(recon[crop]>1), axis=-1)))))
    return out


if __name__ == '__main__':
    print(json.dumps(measure(), indent=2, allow_nan=False))
