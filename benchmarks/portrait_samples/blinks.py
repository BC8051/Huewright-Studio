"""Find blinks of animated characters in open films, for the samples of `eyes_from_other.py`.

    python benchmarks/portrait_samples/blinks.py scan FILM.webm --out FOLDER [--every 2]
    python benchmarks/portrait_samples/blinks.py list FOLDER/FILM.json
    python benchmarks/portrait_samples/blinks.py take FILM.webm --frames 1548 1546 --out FOLDER

Only for films without real people. `scan` writes, for every second frame with a large face, how far each eye is open
(height over width of the opening on the face mesh); `list` names frames where a face has its eyes shut and, less than
`NEAR` frames away in the same shot, open."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from common import facemesh
from tone_relay.retouch import _model_bytes

NEAR = 36
SHUT, OPEN = .13, .21


def openness(face):
    m = facemesh.metrics(face)
    return [m[f'{side}_eye_height'] / max(1e-3, m[f'{side}_eye_width']) for side in ('right', 'left')]


def scan(film, every=2, least=.085):
    video = cv2.VideoCapture(str(film))
    detector = cv2.FaceDetectorYN.create('onnx', _model_bytes('face.onnx'), np.empty(0, np.uint8), (640, 360), .7, .3, 20)
    rows, index, before, shot = [], -1, None, 0
    while video.grab():
        index += 1
        if index % every:
            continue
        ok, frame = video.retrieve()
        if not ok:
            break
        h, w = frame.shape[:2]
        small = cv2.resize(frame, (640, round(640 * h / w)), interpolation=cv2.INTER_AREA)
        tiny = cv2.resize(small, (32, 18), interpolation=cv2.INTER_AREA).astype(np.float32)
        if before is not None and np.abs(tiny - before).mean() > 14:
            shot += 1
        before = tiny
        detector.setInputSize((small.shape[1], small.shape[0]))
        _, found = detector.detect(small)
        if found is None:
            continue
        for row in found:
            if row[2] < least * 640:
                continue
            row = row.copy()
            k = min(1., 420 / (row[2] * w / 640))
            view = small if k * w <= 640 else cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
            row[:14] *= view.shape[1] / 640
            face = facemesh.from_detector(view[..., ::-1], row)
            if face is None or face.score < .5:
                continue
            back = w / view.shape[1]
            rows.append(dict(frame=index, shot=shot, box=[round(float(v * back)) for v in face.box], yaw=round(face.yaw, 1),
                             pitch=round(face.pitch, 1), roll=round(face.roll, 1), open=[round(float(v), 3) for v in openness(face)]))
    return dict(film=str(film), fps=video.get(cv2.CAP_PROP_FPS), frames=index + 1, rows=rows)


def events(data, near=NEAR):
    rows, out = data['rows'], []
    for i, row in enumerate(rows):
        if max(row['open']) > SHUT:
            continue
        size = row['box'][2] - row['box'][0]
        best = None
        for other in rows[max(0, i - 80):i + 80]:
            if (other['shot'] != row['shot'] or not 0 < abs(other['frame'] - row['frame']) <= near or min(other['open']) < OPEN
                    or np.hypot(other['box'][0] - row['box'][0], other['box'][1] - row['box'][1]) > .8 * size):
                continue
            if best is None or abs(other['frame'] - row['frame']) < abs(best['frame'] - row['frame']):
                best = other
        if best and (not out or out[-1]['shut']['shot'] != row['shot'] or row['frame'] - out[-1]['shut']['frame'] > 12):
            out.append(dict(shut=row, open=best))
        elif best and max(row['open']) < max(out[-1]['shut']['open']):
            out[-1] = dict(shut=row, open=best)
    return out


def take(film, wanted, out):
    """Write frames as PNG, counted from the start as `scan` counts them (seeking in these files is not exact)."""
    video, index, wanted = cv2.VideoCapture(str(film)), -1, set(wanted)
    Path(out).mkdir(parents=True, exist_ok=True)
    while wanted and video.grab():
        index += 1
        if index in wanted:
            cv2.imwrite(str(Path(out) / f'{Path(film).stem}_{index:06d}.png'), video.retrieve()[1])
            wanted.discard(index)


def main():
    ask = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ask.add_argument('what', choices=('scan', 'list', 'take'))
    ask.add_argument('files', nargs='+')
    ask.add_argument('--out', default='blinks')
    ask.add_argument('--every', type=int, default=2)
    ask.add_argument('--frames', type=int, nargs='*', default=[], help='for `take`')
    given = ask.parse_args()
    for path in given.files:
        if given.what == 'take':
            take(path, given.frames, given.out)
            continue
        if given.what == 'scan':
            data = scan(path, given.every)
            Path(given.out).mkdir(parents=True, exist_ok=True)
            Path(given.out, Path(path).stem + '.json').write_text(json.dumps(data))
            print(Path(path).name, data['frames'], 'frames,', len(data['rows']), 'faces,', len(events(data)), 'blinks', flush=True)
        else:
            for one in events(json.loads(Path(path).read_text())):
                a, b = one['shut'], one['open']
                print(a['frame'], b['frame'], 'px', a['box'][2] - a['box'][0], 'open', a['open'], b['open'], 'turned',
                      round(a['yaw']), round(b['yaw']))


if __name__ == '__main__':
    main()
