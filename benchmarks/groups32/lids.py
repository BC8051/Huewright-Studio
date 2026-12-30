"""How often `eyelids` marks shut eyes, and how often open ones (3.2, orders 4-10).

    python benchmarks/groups32/lids.py <portrait> [portraits ...] [video.mp4]

From each portrait: five photos with the eyes as they are (its group), and eight each with the lids drawn together by so much, laughing, narrow,
shut; the head bent, turned; a hand over the eyes. Every one is turned by up to 3 degrees, a little farther away, up to .7 stops darker or
.5 lighter, with noise, JPEG. A video is judged frame by frame as bursts of 8. The account names what it was measured with."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
import lid_set32 as drawn                                                       # noqa: E402
from tone_relay import eyelids, eyes                                            # noqa: E402

rng = np.random.default_rng(1)
KINDS = (('open', 0., 0.), ('laughing, 40 % shut', .25, .15), ('laughing, 50 %', .3, .2), ('narrow, 60 %', .35, .25), ('narrow, 70 %', .4, .3),
         ('nearly shut, 85 %', .55, .3), ('shut', 1., 0.))


def again(image):
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), rng.uniform(-3, 3), rng.uniform(.93, 1.))
    matrix[:, 2] += rng.uniform(-.03, .03, 2) * (width, height)
    out = (cv2.warpAffine(image, matrix, (width, height), borderMode=cv2.BORDER_REPLICATE) / 255.) ** 2.2 * 2 ** rng.uniform(-.7, .5)
    return (out.clip(0, 1) ** (1 / 2.2) * 255 + rng.normal(0, 3, out.shape)).clip(0, 255).astype(np.uint8)


def main(*files):
    with TemporaryDirectory() as folder:
        path, total = Path(folder) / 'photo.jpg', {}

        def looked(image):
            Image.fromarray(image).save(path, quality=92)
            return eyelids.look(path, eyes.find(path)) or ()

        for file in files:
            if file.endswith(('.mp4', '.avi')):
                capture, frames = cv2.VideoCapture(file), []
                while (read := capture.read())[0]:
                    scale = max(1, round(720 / read[1].shape[0]))
                    frames.append(looked(cv2.resize(read[1][..., ::-1], None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)))
                alone = [at for at, faces in enumerate(frames) if eyelids.judged([faces])[0][0]]
                burst = sorted({begin + at for begin in range(len(frames) - 7) for at, (shut, *_) in enumerate(eyelids.judged(frames[begin:begin + 8])) if shut})
                print(f'{Path(file).name}: {len(frames)} frames, {sum(any(face.clear for face in faces) for faces in frames)} can be judged; '
                      f'marked alone {alone}, in bursts of 8 {burst}')
                for at in sorted({*burst, *(near for at in burst for near in (at - 1, at + 1) if 0 <= near < len(frames))}):
                    print('   ', at, frames[at][0].gaps, 'judged' if frames[at][0].clear else 'not judged')
                continue
            with Image.open(file) as image:
                image = image.convert('RGB')
                scale = 1400 / max(image.size)
                image = np.asarray(image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS))
            face = drawn.known(image)
            own = [looked(again(image)) for _ in range(5)]
            print(f'{Path(file).name}: open {[round(faces[0].gap, 2) for faces in own if faces]}')
            made = [(name, [again(drawn.lids(image, face, upper, lower)) for _ in range(8)]) for name, upper, lower in KINDS]
            made += [('bent by 30, lids low', [again(drawn.turned(drawn.lids(image, face, .7), face, bend=30.)) for _ in range(2)]),
                     ('turned by 35, shut', [again(drawn.turned(drawn.lids(image, face, 1.), face, yaw=35.)) for _ in range(2)]),
                     ('a hand over the eyes', [again(drawn.under_a_hand(image, face)) for _ in range(4)])]
            for name, photos in made:
                seen = [looked(photo) for photo in photos]
                alone = sum(bool(eyelids.judged([faces])[0][0]) for faces in seen)
                group = sum(bool(eyelids.judged([faces, *own])[0][0]) for faces in seen)
                count = total.setdefault(name, [0, 0, 0])
                for at, value in enumerate((alone, group, len(seen))):
                    count[at] += value
                print(f'    {name}: gap {[round(faces[0].gap, 2) if faces else None for faces in seen]}, marked alone {alone}, in its group {group}')
        for name, (alone, group, count) in total.items():
            print(f'{name}: of {count} marked alone {alone}, in its group {group}')


if __name__ == '__main__':
    main(*sys.argv[1:])
