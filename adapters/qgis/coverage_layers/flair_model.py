# -*- coding: utf-8 -*-
"""The detector by class of FilterMate: FLAIR-HUB (IGN), 15 classes of land cover on an orthophoto.

FLAIR-HUB LC-A RGB, Swin tiny encoder and UPerNet decoder (IGN, Etalab 2.0), exported to ONNX by
``scripts/flair_hub_export_onnx.py`` and run by onnxruntime on the CPU. Trained on the BD ORTHO of IGN at
20 cm. FilterMate does not ship the file. No QGIS import here: pure Python and numpy.

Measured 2026-12-16 on six zones of 1 km2 (``scripts/flair_weights_bench.py``, rule set before the run): on the
three deciding ones, buildings of at least 20 m2 found at an IoU of 0.5 with BD TOPO, precision 0.67 and recall
0.61 (FLAIR-INC U-Net resnet34: 0.61 and 0.58), about a minute a km2 on 4 threads.
"""
import os
import threading
from typing import Any, Callable, Dict, Optional, Tuple

import numpy as np

SOURCE_REPOSITORY = 'IGNF/FLAIR-HUB_LC-A_RGB_swintiny-upernet'
MODEL_FOLDER = 'flair-hub-rgb-15cl-swintiny-upernet'
MODEL_FILE = 'flair-hub-rgb-15cl-swintiny-upernet.onnx'
SIZE = 124890729
SHA256 = '3d2c0fdc158050ec1ebea8057af76afc4cc0e8c95260e81acd3c353a0c077396'  # pragma: allowlist secret
# The HTTPS folder the file is downloaded from, ending with '/': '' while it is hosted nowhere. The panel then offers no
# download, and the user puts the file in the folder of the model.
BASE_URL = ''

INPUT_SIZE = 512
CELL_METRES = 0.2  # of the images it was trained on
# Index of each class in the output, its stable name (the attribute of the objects, the API).
CLASSES: Dict[int, str] = {
    0: 'building', 1: 'greenhouse', 2: 'swimming_pool', 3: 'impervious_surface', 4: 'pervious_surface', 5: 'bare_soil',
    6: 'water', 7: 'snow', 8: 'herbaceous_vegetation', 9: 'agricultural_land', 10: 'plowed_land', 11: 'vineyard',
    12: 'deciduous', 13: 'coniferous', 14: 'brushwood',
}
NOT_TRAINED = slice(15, 19)  # clear cut, ligneous, mixed, undefined: a weight of 0 in training, they must never win
MAX_THREADS = 4


class ModelLoadError(RuntimeError):
    """onnxruntime does not load, or refused the model file: no tile can be read."""


def is_installed(directory: str) -> bool:
    """The model file is there, with the expected size."""
    path = os.path.join(directory, MODEL_FILE)
    return os.path.isfile(path) and os.path.getsize(path) == SIZE


def megabytes() -> int:
    return int(round(SIZE / 1e6))


def download(directory: str, is_canceled: Callable[[], bool], progress: Optional[Callable[[float], None]] = None,
             proxy: Optional[str] = None) -> None:
    """Fetch the model file into ``directory``; it takes its name there once its SHA-256 matches.

    Raises:
        ValueError: While the file is hosted nowhere, or for an address that is not HTTPS.
        ChecksumError: For a file that is not the expected one (``sam_model``).
        Canceled: When ``is_canceled`` turned true (``sam_model``).
    """
    from .sam_model import download_file
    if not BASE_URL:
        raise ValueError('the model file is hosted nowhere yet')
    os.makedirs(directory, exist_ok=True)
    done = [0]

    def on_bytes(count: int) -> None:
        done[0] += count
        if progress is not None:
            progress(min(100.0, 100.0 * done[0] / SIZE))

    download_file(BASE_URL + MODEL_FILE, os.path.join(directory, MODEL_FILE), SHA256, is_canceled, on_bytes, proxy)


def code_of(name: str) -> Optional[int]:
    """The index of a class by its name; None when there is none."""
    return next((code for code, known in CLASSES.items() if known == name), None)


class FlairProvider:
    """Class of each pixel of a square image of :data:`INPUT_SIZE` pixels of 20 cm."""

    input_size = INPUT_SIZE

    def __init__(self, directory: str, threads: Optional[int] = None) -> None:
        """Nothing is loaded here: the model opens at the first :meth:`classify`, in the worker thread."""
        self._path = os.path.join(directory, MODEL_FILE)
        self._threads = threads or min(MAX_THREADS, os.cpu_count() or 1)
        self._lock = threading.Lock()
        self._network: Any = None

    def _open(self) -> None:
        with self._lock:
            if self._network is not None:
                return
            try:
                import onnxruntime
            except Exception as exc:  # ImportError, or the OSError of a library that does not load
                raise ModelLoadError(f'onnxruntime is installed but cannot be loaded: {exc}') from exc
            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = self._threads
            options.inter_op_num_threads = 1
            try:
                self._network = onnxruntime.InferenceSession(self._path, options, providers=['CPUExecutionProvider'])
            except Exception as exc:  # onnxruntime has its own exception types
                raise ModelLoadError(f'the model file cannot be read: {exc}') from exc

    def classify(self, rgb: Any) -> Any:
        """Class indexes (uint8) of an ``input_size`` x ``input_size`` x 3 uint8 image."""
        self._open()
        image = np.asarray(rgb, dtype=np.float32).transpose(2, 0, 1)[None]
        logits = np.array(self._network.run(['logits'], {'image': image})[0][0])
        logits[NOT_TRAINED] = -np.inf
        return logits.argmax(axis=0).astype(np.uint8)


def parse_classes(names: Any) -> Tuple[int, ...]:
    """The indexes of ``names``, in their order, once each.

    Raises:
        ValueError: For a name that is not a class.
    """
    codes = []
    for name in names:
        code = code_of(str(name))
        if code is None:
            raise ValueError(f"unknown class '{name}': one of {', '.join(CLASSES.values())}")
        if code not in codes:
            codes.append(code)
    return tuple(codes)
