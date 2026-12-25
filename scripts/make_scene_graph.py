"""Write tone_relay/assets/scene_eomt.onnx and scene_eomt.json: the graph of EoMT Small without its weights.

    python scripts/make_scene_graph.py CHECKPOINT_FOLDER

CHECKPOINT_FOLDER holds config.json and model.safetensors of tue-mps/coco_panoptic_eomt_small_640_2x at the revision
in tone_relay/model_store.py (SCENE). A development tool: it needs torch, transformers, scipy and onnx (made with
2.16.0, 5.27.1, 1.x and opset 17), none of which the application or its packages use.

Every initializer of the exported graph is found byte for byte in the checkpoint and replaced by its name, offset and
shape there, so that the application runs the authors' own file and no converted copy of it has to be published."""
import hashlib
import io
import json
from pathlib import Path
import struct
import sys

import numpy as np
import onnx
from onnx import TensorProto, numpy_helper
import torch
from transformers import EomtForUniversalSegmentation

ASSETS = Path(__file__).resolve().parents[1] / 'tone_relay' / 'assets'


class Outputs(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, pixel_values):
        result = self.model(pixel_values=pixel_values)
        return result.class_queries_logits, result.masks_queries_logits


def main(folder):
    model = EomtForUniversalSegmentation.from_pretrained(folder, attn_implementation='eager').eval()
    exported = io.BytesIO()
    with torch.no_grad():
        # No constant folding: a folded transpose would no longer be the bytes of the checkpoint.
        torch.onnx.export(Outputs(model), (torch.randn(1, 3, 640, 640),), exported, input_names=['pixel_values'],
                          output_names=['classes', 'masks'], opset_version=17, dynamo=False, do_constant_folding=False)
    graph = onnx.load_from_string(exported.getvalue())
    weights = (folder / 'model.safetensors').read_bytes()
    length = struct.unpack('<Q', weights[:8])[0]
    base, known = 8 + length, {}
    for name, entry in json.loads(weights[8:base]).items():
        if name != '__metadata__':
            begin, end = entry['data_offsets']
            known[tuple(entry['shape']), hashlib.sha256(weights[base + begin:base + end]).digest()] = base + begin
    tensors = []
    for tensor in graph.graph.initializer:
        values = numpy_helper.to_array(tensor)
        offset = known.get((values.shape, hashlib.sha256(values.tobytes()).digest()))
        if values.size <= 64 or offset is None:
            continue
        tensor.ClearField('raw_data')
        tensor.ClearField('float_data')
        tensor.data_location = TensorProto.EXTERNAL
        del tensor.external_data[:]
        for key, value in (('location', 'weights'), ('offset', str(offset)), ('length', str(values.nbytes))):
            item = tensor.external_data.add()
            item.key, item.value = key, value
        tensors.append([tensor.name, offset, list(values.shape)])
    left = sum(np.prod(t.dims) * 4 for t in graph.graph.initializer if t.data_location != TensorProto.EXTERNAL)
    assert left < 10_000, left
    (ASSETS / 'scene_eomt.onnx').write_bytes(graph.SerializeToString())
    (ASSETS / 'scene_eomt.json').write_text(json.dumps({
        'model': 'tue-mps/coco_panoptic_eomt_small_640_2x', 'file': 'model.safetensors',
        'sha256': hashlib.sha256(weights).hexdigest(), 'size': len(weights), 'tensors': tensors}, indent=0) + '\n',
        encoding='utf-8')
    print(len(tensors), 'tensors from the checkpoint')


if __name__ == '__main__':
    main(Path(sys.argv[1]))
