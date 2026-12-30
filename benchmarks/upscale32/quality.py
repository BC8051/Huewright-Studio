"""How much of a photo an upscaling model gives back: the photo is made smaller, enlarged again and compared with what it was.

    python quality.py <folder with ONNX files> <folder with pictures> <folder for the results> <2 or 4> <model>[,<model>...] [picture numbers, or all]

`lanczos` and `bicubic` are the plain enlargements; `a+a` runs a 2x model twice. The photo is made smaller the way the program's export does it
(area, in linear light: `output_finish.resize_output`), so no model gets the very kernel it was trained with. PSNR says how close the pixels
are, LPIPS (VGG) how alike the pictures look; a model that draws details of its own loses in the first and may win in the second.
Needs torch and lpips; the VGG weights are those of timm/vgg16.tv_in1k (`vgg16.tv_in1k.safetensors` beside the folder of ONNX files)."""
import csv
from pathlib import Path
import sys

import cv2
import numpy as np
import onnxruntime as ort

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tone_relay.output_finish import resize_output  # noqa: E402

GROUPS = {'animals': (93, 120, 47, 125, 75, 8, 117, 48), 'leaves': (6, 96, 10, 32, 51, 65), 'buildings': (3, 40, 70, 118, 92, 74, 115), 'text': (17, 57, 80, 84, 108),
          'fabric': (11, 20, 31, 98, 62), 'people': (14, 27, 72, 99, 5, 1)}
OVERLAP = 16


def through(session, picture):
    """RGB 0..1 through the model, in tiles that lap over each other where the size of its tile is fixed."""
    run = lambda part: session.run(None, {'input': part.transpose(2, 0, 1)[None]})[0][0].transpose(1, 2, 0)
    side = session.get_inputs()[0].shape[2]
    if not isinstance(side, int):
        return run(picture)
    height, width = picture.shape[:2]
    if min(height, width) < side:
        more = [(0, max(0, side - size)) for size in (height, width)]
        made = through(session, np.pad(picture, (*more, (0, 0)), 'symmetric'))
        scale = made.shape[0] // (height + more[0][1])
        return made[:height * scale, :width * scale]
    starts = lambda size: sorted({min(at, size - side) for at in range(0, size, side - 2 * OVERLAP)} if size > side else {0})
    done = None
    for top in starts(height):
        for left in starts(width):
            made = run(picture[top:top + side, left:left + side])
            scale = made.shape[0] // side
            if done is None:
                done = np.zeros((height * scale, width * scale, 3), np.float32)
            cut_top, cut_left = (OVERLAP if at else 0 for at in (top, left))
            done[(top + cut_top) * scale:(top + side) * scale, (left + cut_left) * scale:(left + side) * scale] = made[cut_top * scale:, cut_left * scale:]
    return done


def enlarger(name, folder, scale):
    if name in ('lanczos', 'bicubic'):
        method = cv2.INTER_LANCZOS4 if name == 'lanczos' else cv2.INTER_CUBIC
        return lambda picture: cv2.resize(picture, None, fx=scale, fy=scale, interpolation=method)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    sessions = [ort.InferenceSession(str(Path(folder) / f'{one}.onnx'), options, providers=['CPUExecutionProvider']) for one in name.split('+')]

    def all_of_them(picture):
        for session in sessions:
            picture = np.ascontiguousarray(np.clip(through(session, picture), 0, 1), np.float32)
        return picture
    return all_of_them


def perceptual(weights):
    import lpips
    import torch
    from safetensors.torch import load_file
    from torchvision.models import vgg16
    from unittest.mock import patch
    whole = vgg16(weights=None)
    kept = {name: value for name, value in load_file(weights).items() if name.startswith('features.')}
    missing, extra = whole.load_state_dict(kept, strict=False)
    assert not extra and all(name.startswith('classifier.') for name in missing)
    with patch('lpips.pretrained_networks.tv.vgg16', lambda **_: whole):
        judge = lpips.LPIPS(net='vgg', pnet_rand=True, pretrained=False, verbose=False).eval()
    # (its own few weights come with the lpips package, in a format that torch does not read as weights only any more)
    judge.load_state_dict(torch.load(Path(lpips.__file__).parent / 'weights' / 'v0.1' / 'vgg.pth', map_location='cpu', weights_only=False), strict=False)
    ready = lambda picture: torch.from_numpy(np.ascontiguousarray(picture.transpose(2, 0, 1)[None], np.float32)) * 2 - 1
    with torch.no_grad():
        return lambda one, other: float(judge(ready(one), ready(other)))


def main(folder, pictures, results, scale, names, numbers=None):
    scale, results = int(scale), Path(results)
    judge = perceptual(Path(folder).parent / 'models' / 'vgg16.tv_in1k.safetensors')
    wanted = [(group, number) for group, those in GROUPS.items() for number in those if numbers is None or str(number) in numbers.split(',')]
    if numbers == 'all':                # another folder than that of the 125 pictures
        wanted = [('photos', path.stem) for path in sorted(Path(pictures).glob('*.png'))]
    for name in names.split(','):
        enlarge = enlarger(name, folder, scale)
        out = results / f'x{scale}' / name
        out.mkdir(parents=True, exist_ok=True)
        lines = []
        for group, number in wanted:
            truth = cv2.imread(str(Path(pictures) / f'{number}.png'))[..., ::-1]
            small = resize_output(np.ascontiguousarray(truth.astype(np.uint16) * 257), max(truth.shape[:2]) // scale)
            made = np.clip(enlarge(np.ascontiguousarray(small.astype(np.float32) / 65535)), 0, 1)
            cv2.imwrite(str(out / f'{number}.png'), np.rint(made * 255).astype(np.uint8)[..., ::-1])
            whole = truth.astype(np.float32) / 255
            inner = np.s_[scale:-scale, scale:-scale]
            lines.append((group, number, -10 * np.log10(np.mean((made[inner] - whole[inner]) ** 2)), judge(made, whole)))
        with open(out / 'scores.csv', 'w', newline='') as file:
            csv.writer(file).writerows([('group', 'picture', 'psnr', 'lpips'), *lines])
        mean = lambda those: f'{np.mean([line[2] for line in those]):6.2f} {np.mean([line[3] for line in those]):6.3f}'
        print(f'x{scale} {name:62s} {mean(lines)} | ' + '  '.join(f'{group} {mean([line for line in lines if line[0] == group])}' for group in (*GROUPS, 'photos')
                                                                 if any(line[0] == group for line in lines)), flush=True)


if __name__ == '__main__':
    main(*sys.argv[1:])
