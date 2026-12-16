"""Convert WCT2 .pth (legacy pickle) to safetensors using PyTorch's restricted weights-only unpickler.
No WCT2 code is imported. Any non-tensor object in the pickle makes torch refuse to load."""
import hashlib, json, sys
from pathlib import Path
import torch
from safetensors.torch import save_file, load_file
src, dst = Path(sys.argv[1]), Path(sys.argv[2])
report = {'torch': torch.__version__, 'files': []}
for f in sorted(src.glob('*_cat5_l4.pth')):
    state = torch.load(f, map_location='cpu', weights_only=True)
    assert isinstance(state, dict) and all(isinstance(v, torch.Tensor) for v in state.values())
    out = dst / (f.stem + '.safetensors')
    save_file({k: v.contiguous() for k, v in state.items()}, out)
    back = load_file(out)
    assert all(torch.equal(back[k], state[k]) for k in state)
    report['files'].append(dict(source=f.name, source_sha256=hashlib.sha256(f.read_bytes()).hexdigest(),
                                safetensors=out.name, sha256=hashlib.sha256(out.read_bytes()).hexdigest(),
                                tensors=len(state), parameters=int(sum(v.numel() for v in state.values()))))
print(json.dumps(report, indent=1))
