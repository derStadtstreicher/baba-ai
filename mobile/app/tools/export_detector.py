"""Export the PC pipeline's detector (weights/HBP_active.pt, Ultralytics YOLO26n) for the app.

Writes app/src/main/assets/detect/baba_detect_384x640.tflite:
  LiteRT float32, input [1, 384, 640, 3] NHWC RGB 0..1 (a 16:9 frame letterboxed to 640 x 360
  plus 12 px grey top and bottom), output [1, 300, 6] end-to-end (one-to-one head, no NMS):
  x1, y1, x2, y2 (input pixels), score, class (0 Hoop, 1 Ball, 2 Player).

The checkpoint's head is set to end-to-end (nms=False), the input is made channels-last
(Ultralytics' LiteRT export keeps PyTorch's NCHW), and the metadata.json that Ultralytics
appends as a zip is cut off again (the app reads nothing from it; it holds local paths).

Needs ultralytics 8.4 with litert-torch / ai-edge-litert in a separate venv, e.g.
    python3 -m venv /media/.../live-detection-tmp/venv
    venv/bin/pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
    venv/bin/pip install ultralytics==8.4.189 "litert-torch>=0.10.0" "ai-edge-litert>=2.3.0"
    venv/bin/python mobile/app/tools/export_detector.py weights/HBP_active.pt mobile/app/app/src/main/assets/detect/
"""

import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

import litert_torch
import torch
from ultralytics import YOLO

H, W = 384, 640
NAME = f"baba_detect_{H}x{W}.tflite"


class ChannelsLast(torch.nn.Module):
    """Takes NHWC and hands NCHW to the model; the converter folds the transpose into the graph."""

    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, x):
        return self.model(x.permute(0, 3, 1, 2))


def main(src: str, out_dir: str) -> None:
    convert = litert_torch.convert

    def convert_nhwc(model, args, *a, **k):
        return convert(ChannelsLast(model).eval(), (args[0].permute(0, 2, 3, 1).contiguous(),), *a, **k)

    litert_torch.convert = convert_nhwc
    with tempfile.TemporaryDirectory(dir=Path(out_dir).parent) as tmp:
        pt = Path(tmp) / "model.pt"
        shutil.copy(src, pt)
        model = YOLO(str(pt))
        print("names:", model.names)
        f = Path(model.export(format="litert", imgsz=[H, W], nms=False))  # nms=False: end-to-end head
        data = f.read_bytes()
        with zipfile.ZipFile(f) as z:  # appended metadata.json
            cut = min(i.header_offset for i in z.infolist())
        assert data[cut : cut + 4] == b"PK\x03\x04"
        dst = Path(out_dir) / NAME
        dst.write_bytes(data[:cut])
        print(f"{dst}: {cut} bytes")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
