"""The weights of the upscaling models as ONNX files, for `quality.py` and `speed.py`.

    python convert.py <folder with the weights>

Needs torch, spandrel and onnx, in an environment of its own: nothing of this belongs to the program. spandrel (MIT) has the networks and
finds out from the weights which one it is; no code of the models' repositories is run."""
from pathlib import Path
import sys

import numpy as np
import onnxruntime as ort
import spandrel
import torch

WINDOWS, SAMPLER = 128, 256         # the tile is part of the graph: for a transformer with windows, and where `DySample` has it as a constant


def tile_of(net, name):
    if name == 'SwinIR':
        return WINDOWS
    return SAMPLER if any(type(part).__name__ == 'DySample' for part in net.modules()) else None


def multiplications(net, side):
    """Of the convolutions and the matrices, for one pixel of the picture that goes in."""
    counted = []

    def count(part, given, made):
        if isinstance(part, torch.nn.Conv2d):
            counted.append(made.shape[2] * made.shape[3] * part.weight.numel())
        elif isinstance(part, torch.nn.Linear):
            counted.append(made.numel() // made.shape[-1] * part.weight.numel())
    hooks = [part.register_forward_hook(count) for part in net.modules()]
    with torch.no_grad():
        net(torch.rand(1, 3, side, side))
    for hook in hooks:
        hook.remove()
    return sum(counted) / side ** 2


def convert(path):
    model = spandrel.ModelLoader(device='cpu').load_from_file(path)
    net, name, out = model.model.eval(), model.architecture.name, path.with_suffix('.onnx')
    print(f'{path.stem}: {name}, {model.scale}x, {sum(p.numel() for p in net.parameters()) / 1e6:.2f} M parameters', flush=True)
    fixed = tile_of(net, name)
    side = fixed or 64
    print(f'    {multiplications(net, 64) / 1e6:.2f} million multiplications for a pixel that goes in', flush=True)
    sample = torch.rand(1, 3, side, side)
    axes = None if fixed else {'input': {2: 'h', 3: 'w'}, 'output': {2: 'H', 3: 'W'}}
    with torch.no_grad():
        torch.onnx.export(net, (sample,), str(out), input_names=['input'], output_names=['output'], dynamic_axes=axes, opset_version=17, dynamo=False)
        tried = sample if fixed else torch.rand(1, 3, 96, 80)
        expected = net(tried).numpy()
    made = ort.InferenceSession(str(out), providers=['CPUExecutionProvider']).run(None, {'input': tried.numpy()})[0]
    print(f'    {out.name}: {out.stat().st_size / 1e6:.1f} MB, largest difference from PyTorch {np.abs(made - expected).max():.1e}', flush=True)


if __name__ == '__main__':
    for weights in sorted(Path(sys.argv[1]).iterdir()):
        if weights.suffix in ('.pth', '.safetensors') and not weights.name.startswith('vgg'):
            try:
                convert(weights)
            except Exception as error:      # noqa: BLE001 - one that cannot be converted is a result, too
                print(f'{weights.name}: {type(error).__name__}: {str(error)[:300]}', flush=True)
