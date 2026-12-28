"""Lamps of 多光源 against the exact answer (relight2_truth.py): version 1, the prototype of the 2.8.0 audit, version 2.

    python benchmarks/relight2.py [--prototype TREE] [--store MODELS] [--output results.json]

--prototype: a tree of branch qa28/qa-light-audit (run in a process of its own); --store: a model store, to measure
through the real depth model as well as with the exact depth.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

import relight2_truth as T

LAMPS = {
    'left': dict(kind='point', x=.02, y=.25, distance=.15, strength=.8, size=.35, softness=.2),
    'right, high': dict(kind='point', x=.92, y=-.05, distance=.2, strength=.8, size=.35, softness=.2),
    'above': dict(kind='point', x=.5, y=-.15, distance=.2, strength=.8, size=.35, softness=.5),
    'far, from the left': dict(kind='directional', azimuth=200., tilt=60., strength=.5, softness=.2),
}
SCENES = {
    'sphere, wall touching': (T.SPHERE, -.0, None),
    'head, wall close': (T.HEAD, -.12, None),
    'head and arm, wall close': (T.HEAD + T.ARM, -.12, None),
    'head, wall far': (T.HEAD, -1.2, None),
}


def exact_depth(truth):
    """What a perfect depth model would say: one over the distance, for a camera one frame side away (36 mm)."""
    return (1. / (1. - truth.height)).astype(np.float32)


def model_depth(truth, size=1036):
    from tone_relay.depth import relative_depth
    from tone_relay.color import linear_to_srgb
    import cv2
    large = T.scene(truth.solids, truth.wall, size)
    photo = T.photograph(large)
    grain = np.random.default_rng(5).normal(0., .006, photo.shape[:2] + (1,))
    seen = np.clip(linear_to_srgb(cv2.GaussianBlur(photo, (0, 0), 1.)) + grain, 0., 1.)
    return relative_depth((seen * 65535).astype(np.uint16), gpu=False)


def light_of_version1(relative, matte, lamps, prototype=False):
    """(normals, [light on the depth grid divided by its strength]) of relight.py."""
    from tone_relay import relight
    near, far = np.percentile(relative, [99.8 if prototype else 96., 4.])
    depth = np.clip((relative - far) / max(float(near - far), 1e-5), 0., 1.).astype(np.float32)
    normal = relight._surface(depth)[1]
    if prototype:
        from tone_relay import relight_proto
        normal = relight_proto.surface(depth, matte)[1]
    from tone_relay.imaging import Optics
    fields = []
    for lamp in lamps:
        light = relight.StudioLight(**lamp)
        gain = relight.studio_fields(depth, Optics(studio_lights=(light,)), subject=matte)[1]
        fields.append((gain - 1.) / (2.6 * light.strength))
    return np.stack(normal), np.stack(fields)


def light_of_version2(relative, matte, lamps):
    from tone_relay import relight2
    from tone_relay.imaging import Optics
    from tone_relay.relight import StudioLight
    scene = relight2.prepare(relative, matte)
    normal = scene.work.surface(scene).normal
    fields = []
    for lamp in lamps:
        rig = relight2.fields(scene, Optics(studio_lights=(StudioLight(**lamp),), light_model=2), relative.shape)
        full = relight2.GAIN * lamp['strength'] * (relight2.EVEN if lamp['kind'] == 'directional' else 1.)
        fields.append(np.asarray(rig.gain[0]) / full)
    return np.stack(normal), np.stack(fields)


def worker(source, target, prototype):
    data = np.load(source)
    count = len(LAMPS)
    out = {}
    for name in data.files:
        if name.startswith('depth '):
            normal, fields = light_of_version1(data[name], data['matte ' + name[6:]], LAMPS.values(), prototype)
            out['normal ' + name[6:]], out['light ' + name[6:]] = normal, fields
            assert len(fields) == count
    np.savez(target, **out)


def true_light(truth, lamp, spread):
    front = float(np.percentile(truth.height[truth.part >= 0], 85.))
    if lamp['kind'] == 'directional':
        a, t = np.radians(lamp['azimuth']), np.radians(lamp['tilt'])
        return T.irradiance(truth, None, direction=(np.cos(a) * np.sin(t), np.sin(a) * np.sin(t), np.cos(t)),
                            radius=spread, samples=24)
    place = lamp['x'], lamp['y'], front + .10 + .75 * lamp['distance']
    return T.irradiance(truth, place, radius=spread, reach=.18 + .9 * lamp['size'], samples=24)


def measure(truth, relative, normal, fields, answers):
    import cv2
    size = truth.height.shape[::-1]
    fit = lambda p: cv2.resize(np.asarray(p, np.float32), size, interpolation=cv2.INTER_LINEAR)
    normal = [fit(p) for p in normal]
    body = cv2.erode((truth.part >= 0).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    head = (truth.part >= 0) & (truth.part <= 5)
    wall = cv2.erode((truth.part < 0).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    ring = wall & (cv2.dilate((truth.part >= 0).astype(np.uint8), np.ones((15, 15), np.uint8)) > 0)
    photo = T.photograph(truth)
    result = {'normal, subject': T.angle(normal, truth.normal, body),
              'normal, head': T.angle(normal, truth.normal, head & body),
              'normal, wall at the outline': T.angle(normal, truth.normal, ring)}
    rows = []
    for field, (lit, plain) in zip(fields, answers):
        field = fit(field)
        shadow = (plain > .08) & (lit < .1 * plain)
        # in the photo: linear light, white = 1, a lamp of gain 2 on a surface that faces it
        error = (field - lit)[..., None] * photo * 2.
        rows.append((float(np.sqrt((error[body] ** 2).mean())), float(np.sqrt(((field - lit)[body] ** 2).mean())),
                     float((field - lit)[shadow & body].mean()) if (shadow & body).any() else np.nan,
                     float((field - lit)[shadow & wall].mean()) if (shadow & wall).any() else np.nan,
                     float(np.corrcoef(field[body], lit[body])[0, 1])))
    names = 'photo error, subject (rms)', 'light error, subject (rms)', 'light in the true shadow, subject', \
        'light in the true shadow, wall', 'likeness on the subject (r)'
    result.update(zip(names, np.nanmean(np.array(rows), axis=0).round(4).tolist()))
    return result


def main():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument('--prototype', type=Path)
    options.add_argument('--store', type=Path)
    options.add_argument('--output', type=Path)
    options.add_argument('--size', type=int, default=294)
    options.add_argument('--worker', nargs=2, type=Path, help=argparse.SUPPRESS)
    options = options.parse_args()
    if options.worker:
        worker(*options.worker, bool(os.environ.get('HUEWRIGHT_RELIGHT_PROTO')))
        return
    from tone_relay import relight2
    from tone_relay.relight import StudioLight
    if options.store:
        from tone_relay.model_store import configure_store
        configure_store(options.store)
    truths, given, results = {}, {}, {}
    for name, (solids, wall, _) in SCENES.items():
        truth = truths[name] = T.scene(solids, wall, options.size)
        answers = [true_light(truth, lamp, relight2._lamp_radius(StudioLight(**lamp))) for lamp in LAMPS.values()]
        truths[name] = truth, answers
        given[name + ' | exact depth'] = exact_depth(truth)
        if options.store:
            given[name + ' | depth model'] = model_depth(truth)
    import cv2
    mattes = {case: cv2.resize(truths[case.split(' | ')[0]][0].subject, d.shape[::-1], interpolation=cv2.INTER_AREA)
              for case, d in given.items()}
    engines = {'version 1': {case: light_of_version1(d, mattes[case], LAMPS.values()) for case, d in given.items()}}
    if options.prototype:
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder, 'in.npz'), Path(folder, 'out.npz')
            np.savez(source, **{'depth ' + k: v for k, v in given.items()},
                     **{'matte ' + k: v for k, v in mattes.items()})
            environment = dict(os.environ, HUEWRIGHT_RELIGHT_PROTO='normals,range,shadows',
                               PYTHONPATH=os.pathsep.join((str(options.prototype), str(Path(__file__).parent))))
            subprocess.run([sys.executable, __file__, '--worker', source, target], env=environment, check=True)
            data = np.load(target)
            engines['prototype'] = {case: (data['normal ' + case], data['light ' + case]) for case in given}
    engines['version 2'] = {case: light_of_version2(d, mattes[case], LAMPS.values()) for case, d in given.items()}
    for case in given:
        truth, answers = truths[case.split(' | ')[0]]
        print('\n' + case)
        for engine, found in engines.items():
            row = results.setdefault(case, {})[engine] = measure(truth, given[case], *found[case], answers)
            print(f'  {engine:10}', '  '.join(f'{k}: {v:.{3 if abs(v) < 2 else 1}f}' for k, v in row.items()))
    if options.output:
        options.output.write_text(json.dumps(results, indent=1))


if __name__ == '__main__':
    main()
