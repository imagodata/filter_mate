# -*- coding: utf-8 -*-
"""Export FLAIR-HUB LC-A RGB swin-tiny UPerNet (IGN, Etalab 2.0) to ONNX for FilterMate, as flair_export_onnx.py does FLAIR-INC.

    input  "image"  float32 [1, 3, 512, 512], 0-255 RGB (the windows of the Swin encoder fix the side)
    output "logits" float32 [1, 19, 512, 512], classes 16 to 19 disabled in training

    uv venv .venv && uv pip install -p .venv --index-url https://download.pytorch.org/whl/cpu torch torchvision
    uv pip install -p .venv segmentation-models-pytorch==0.4.0 timm safetensors onnx onnxscript onnxruntime
    .venv/bin/python scripts/flair_hub_export_onnx.py WEIGHTS.safetensors OUT_DIR

Weights: huggingface.co/IGNF/FLAIR-HUB_LC-A_RGB_swintiny-upernet, revision ac1210931c2824b3f22725647ce68353feadf07f.
The decoder is that of segmentation_models_pytorch 0.4.0: later versions changed it, the weights no longer fit.
"""
import hashlib
import os
import sys

import torch

OUTPUT = 'flair-hub-rgb-15cl-swintiny-upernet.onnx'
MEANS, STDS = [105.66, 111.35, 102.18], [52.23, 45.62, 44.30]
PARTS = (('model.encoders.AERIAL_RGBI.seg_model.', 'encoder.'), ('model.main_decoders.AERIAL_LABEL-COSIA.seg_model.', ''))
# Made by IGN for an image of one channel, and never called: the decoder leaves out the first feature map (the image itself).
UNUSED = 'decoder.fpn_stages.4.'


class FixedPool(torch.nn.Module):
    """``AdaptiveAvgPool2d(size)`` of a map of ``side`` cells, as two matrix products: ONNX has no such pooling for 16 to 3 or 6."""

    def __init__(self, size, side):
        super().__init__()
        rows = torch.zeros(size, side)
        for i in range(size):
            low, high = i * side // size, -((-(i + 1) * side) // size)
            rows[i, low:high] = 1.0 / (high - low)
        self.register_buffer('rows', rows)

    def forward(self, x):
        return self.rows @ x @ self.rows.T


def fix_pools(module, side=16):  # 512 / 32: the last map of the encoder
    for name, child in module.named_children():
        if isinstance(child, torch.nn.AdaptiveAvgPool2d):
            size = child.output_size if isinstance(child.output_size, int) else child.output_size[0]
            setattr(module, name, FixedPool(size, side))
        else:
            fix_pools(child, side)


def build(path, fixed=True):
    import segmentation_models_pytorch as smp
    from safetensors.torch import load_file
    state, left = {}, []
    for key, value in load_file(path).items():
        if not key.startswith(tuple(prefix for prefix, _new in PARTS)):
            left.append(key)
        for prefix, new in PARTS:
            if key.startswith(prefix):
                state[new + key[len(prefix):]] = value
    network = smp.UPerNet(encoder_name='tu-swin_tiny_patch4_window7_224', encoder_weights=None, in_channels=3, classes=19, img_size=512)
    # The fusion of several sources is skipped for a single one (FusionHandler.forward, "Only one mono_key is active").
    left = [key for key in left if not key.startswith(('criterion.', 'model.fusion_handler.'))]
    if left:
        sys.exit(f'weights not used: {left}')
    state = {key: value for key, value in state.items() if not key.startswith(UNUSED)}
    missing, unexpected = network.load_state_dict(state, strict=False)
    missing = [k for k in missing if 'relative_position_index' not in k and 'attn_mask' not in k and not k.startswith(UNUSED)]
    if missing or unexpected:
        sys.exit(f'weights that do not fit: missing {missing[:8]} ({len(missing)}), unexpected {unexpected[:8]} ({len(unexpected)})')

    if fixed:
        fix_pools(network)

    class Normalized(torch.nn.Module):
        def __init__(self, inner):
            super().__init__()
            self.inner = inner
            self.register_buffer('mean', torch.tensor(MEANS).view(1, 3, 1, 1))
            self.register_buffer('std', torch.tensor(STDS).view(1, 3, 1, 1))

        def forward(self, image):
            return self.inner((image - self.mean) / self.std)

    return Normalized(network.eval()).eval()


def main(weights, out_dir):
    import onnxruntime
    model = build(weights)
    os.makedirs(out_dir, exist_ok=True)
    target = os.path.join(out_dir, OUTPUT)
    torch.onnx.export(model, (torch.rand(1, 3, 512, 512) * 255,), target, input_names=['image'], output_names=['logits'],
                      opset_version=17, dynamo=False)
    session = onnxruntime.InferenceSession(target, providers=['CPUExecutionProvider'])
    tile = torch.rand(1, 3, 512, 512) * 255
    with torch.no_grad():
        expected = build(weights, fixed=False)(tile).numpy()  # the network as IGN made it
    got = session.run(['logits'], {'image': tile.numpy()})[0]
    agree = float((expected.argmax(1) == got.argmax(1)).mean())
    print(f'max |diff| {abs(expected - got).max():.2e}, same class {agree:.5f}')
    if agree < 0.999:
        sys.exit('onnxruntime and PyTorch disagree')
    print(f"{target}\n  {os.path.getsize(target)} bytes\n  sha256 {hashlib.sha256(open(target, 'rb').read()).hexdigest()}")


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else '.')
