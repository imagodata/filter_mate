# -*- coding: utf-8 -*-
"""Export an IGN FLAIR land cover model (Etalab 2.0) to ONNX for FilterMate.

FilterMate runs models with onnxruntime only (no torch in QGIS); IGN publishes FLAIR as PyTorch weights.
This one-off script, run outside QGIS, rebuilds the network (segmentation_models_pytorch U-Net), loads the
weights with the safe tensor-only loader, puts the input normalization of IGN inside the graph, and writes:

    flair-inc-rgb-15cl-resnet34-unet.onnx       input  "image"  float32 [1, 3, H, W], 0-255 RGB (H, W % 32 == 0)
                                                 output "logits" float32 [1, 19, H, W]

Classes 15, 16, 17 and 19 of the 19 logits were disabled in training (see the model card) and must never win.
It then checks that onnxruntime gives the same classes as PyTorch on a random tile and prints the SHA-256.

    uv venv .venv && uv pip install -p .venv --index-url https://download.pytorch.org/whl/cpu torch torchvision
    uv pip install -p .venv segmentation-models-pytorch onnx onnxscript onnxruntime huggingface_hub
    .venv/bin/python scripts/flair_export_onnx.py OUT_DIR
"""
import hashlib
import os
import sys

import numpy as np

REPOSITORY = 'IGNF/FLAIR-INC_rgb_15cl_resnet34-unet'
WEIGHTS = 'FLAIR-INC_rgb_15cl_resnet34-unet_weights.pth'
OUTPUT = 'flair-inc-rgb-15cl-resnet34-unet.onnx'
MEANS = [105.08, 110.87, 101.82]
STDS = [52.17, 45.38, 44.0]
PREFIX = 'model.seg_model.'


def build():
    import segmentation_models_pytorch as smp
    import torch
    from huggingface_hub import hf_hub_download

    path = hf_hub_download(REPOSITORY, WEIGHTS)
    state = torch.load(path, map_location='cpu', weights_only=True)
    state = {key[len(PREFIX):]: value for key, value in state.items() if key.startswith(PREFIX)}
    network = smp.Unet(encoder_name='resnet34', encoder_weights=None, in_channels=3, classes=19)
    network.load_state_dict(state, strict=True)
    network.eval()

    class Normalized(torch.nn.Module):
        def __init__(self, inner):
            super().__init__()
            self.inner = inner
            self.register_buffer('mean', torch.tensor(MEANS).view(1, 3, 1, 1))
            self.register_buffer('std', torch.tensor(STDS).view(1, 3, 1, 1))

        def forward(self, image):
            return self.inner((image - self.mean) / self.std)

    return Normalized(network).eval()


def main(out_dir):
    import onnxruntime
    import torch

    model = build()
    os.makedirs(out_dir, exist_ok=True)
    target = os.path.join(out_dir, OUTPUT)
    sample = torch.rand(1, 3, 512, 512) * 255
    torch.onnx.export(model, (sample,), target, input_names=['image'], output_names=['logits'],
                      dynamic_axes={'image': {2: 'height', 3: 'width'}, 'logits': {2: 'height', 3: 'width'}},
                      opset_version=17, dynamo=False)
    session = onnxruntime.InferenceSession(target, providers=['CPUExecutionProvider'])
    for height, width in ((512, 512), (256, 768)):
        tile = (torch.rand(1, 3, height, width) * 255).float()
        with torch.no_grad():
            expected = model(tile).numpy()
        got = session.run(['logits'], {'image': tile.numpy()})[0]
        agree = float((expected.argmax(1) == got.argmax(1)).mean())
        print(f'{height}x{width}: max |diff| {np.abs(expected - got).max():.2e}, same class {agree:.5f}')
        if agree < 0.999:
            sys.exit('onnxruntime and PyTorch disagree')
    digest = hashlib.sha256(open(target, 'rb').read()).hexdigest()
    print(f'{target}\n  {os.path.getsize(target)} bytes\n  sha256 {digest}')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else '.')
