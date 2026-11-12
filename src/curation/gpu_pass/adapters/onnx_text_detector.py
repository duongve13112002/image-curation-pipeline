"""`onnx_text_detector`: a DB text detector (PP-OCRv6 det) exported to ONNX, run with `onnxruntime`; it answers with the
fraction of each image that text covers (T-008b, decision 142, R-032).

Detection gives an area, never content: the adapter reads a probability map and measures it, nothing is recognised or
read. The artifact is read, never assumed: the graph must have one float input `(batch, 3, height, width)` with dynamic
sides and one float output `(batch, 1, height, width)`; a file that says otherwise is refused at load. The input is the
S2 thumbnail resized without padding to multiples of the detector's stride (`preprocess.multiple_of_size`), so images
of different shapes are run in one batch per shape. The map of a shape group must come back at the input's size and
inside [0, 1] (a finite value outside is a contract error; a non-finite map drops that image as `bad_output`).

The fraction comes from the registry's `postprocess` block (`area_mode`):
- `map`: the share of map pixels above `binarize_thresh`. DB maps are shrunk text kernels, so this under-estimates the
  area by a roughly constant factor; the S5 cut point is fitted on this signal, so a monotone bias is absorbed.
- `boxes`: the union of the detector's boxes. Contours of the binarised map, each taken as its minimum-area rectangle
  (PaddleX `DBPostProcess` `boxes_from_bitmap`), dropped when the short side is below `min_box_side` or the mean map
  value inside the rectangle is below `box_thresh`, grown on every side by `area * unclip_ratio / perimeter` (the DB
  unclip distance; PaddleX unclips the same rectangle with pyclipper and keeps the minimum-area rectangle of the
  result, which is the grown rectangle, see N166), and rasterised into one mask so that overlaps count once.

OpenCV is used on in-memory arrays only (no image decoding), so the decode pass's pixel guard is not involved. The
execution provider and the "requested provider must be the one running" rule are shared with `onnx_detector`
(`_onnx_runtime`); onnxruntime's device memory is invisible to torch, so `peak_vram_mb` is None."""

from __future__ import annotations

import gc
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from curation.gpu_pass.errors import ModelContractError, ModelLoadError
from curation.gpu_pass.settings import ModelSpec, PostprocessSpec

from ._onnx_runtime import open_session

_INPUT_RANK = 4  # (batch, 3, height, width)
_CHANNELS = 3
_OUTPUT_CHANNELS = 1  # protocol-bound: a DB head answers one probability channel
# protocol-bound: the column and the score signal of this adapter
SIGNAL = "text_area_ratio"


class OnnxTextDetectorAdapter:
    def __init__(self, spec: ModelSpec) -> None:
        if spec.onnx is None or spec.postprocess is None:  # the settings refuse this; a hand-built spec too
            raise ModelLoadError(f"models.{spec.model_id}.onnx and .postprocess are required")
        self._spec = spec
        self._post: PostprocessSpec = spec.postprocess
        self.labels: tuple[str, ...] | None = (SIGNAL,)
        self._session: Any = None
        self._input_name = ""
        self._output_name = ""

    def load(self, files: Mapping[str, Path], device: str) -> None:
        where = f"models.{self._spec.model_id}"
        (path,) = files.values()  # the settings allow one file
        session = open_session(self._spec, path, device)
        try:
            self._check_graph(session, where)
        except BaseException:
            del session
            raise
        self._session = session

    def _check_graph(self, session: Any, where: str) -> None:
        inputs, outputs = session.get_inputs(), session.get_outputs()
        if len(inputs) != 1 or len(outputs) != 1:
            raise ModelLoadError(
                f"{where}: expected one input and one output, got {len(inputs)} and {len(outputs)}"
            )
        shape = list(inputs[0].shape)
        if len(shape) != _INPUT_RANK or shape[1] != _CHANNELS or inputs[0].type != "tensor(float)":
            raise ModelLoadError(
                f"{where}: the input must be a float (batch, 3, height, width), got {inputs[0].type} {shape}"
            )
        if isinstance(shape[2], int) or isinstance(shape[3], int):
            raise ModelLoadError(
                f"{where}: the input has a fixed height or width {shape[2:]}; the no-padding resize needs dynamic sides"
            )
        out_shape = list(outputs[0].shape)
        if (
            len(out_shape) != _INPUT_RANK
            or out_shape[1] != _OUTPUT_CHANNELS
            or outputs[0].type != "tensor(float)"
        ):
            raise ModelLoadError(
                f"{where}: the output must be a float (batch, 1, height, width) map, got {outputs[0].type} {out_shape}"
            )
        self._input_name, self._output_name = inputs[0].name, outputs[0].name

    def run(self, batch: Sequence[np.ndarray]) -> np.ndarray:
        assert self._session is not None
        by_shape: dict[tuple[int, ...], list[int]] = {}
        for i, a in enumerate(batch):
            by_shape.setdefault(tuple(np.asarray(a).shape), []).append(i)
        out = np.full((len(batch), 1), np.nan, dtype=np.float32)
        for shape, rows in by_shape.items():
            x = np.stack([np.asarray(batch[i], dtype=np.float32) for i in rows])
            maps = np.asarray(self._session.run([self._output_name], {self._input_name: x})[0], np.float32)
            if maps.shape != (len(rows), _OUTPUT_CHANNELS, shape[-2], shape[-1]):
                raise ModelContractError(
                    f"models.{self._spec.model_id}: output shape {maps.shape} is not "
                    f"({len(rows)}, 1, {shape[-2]}, {shape[-1]}) for the input {x.shape}"
                )
            finite = maps[np.isfinite(maps)]
            if finite.size and (finite.min() < 0.0 or finite.max() > 1.0):
                raise ModelContractError(
                    f"models.{self._spec.model_id}: the map lies in [{finite.min():.4g}, {finite.max():.4g}], "
                    "not in [0, 1]"
                )
            for k, i in enumerate(rows):
                out[i, 0] = text_area_fraction(maps[k, 0], self._post)
        return out

    def peak_vram_mb(self) -> float | None:
        return None  # onnxruntime's device memory is invisible to torch; see the module docstring

    def unload(self) -> None:
        self._session = None
        gc.collect()


def text_area_fraction(prob: np.ndarray, post: PostprocessSpec) -> float:
    """The share of the map's area that text covers, in [0, 1]; NaN when the map has a non-finite value (the pass then
    drops the image as `bad_output`). `prob` is one `(height, width)` probability map."""
    p = np.ascontiguousarray(prob, dtype=np.float32)
    if p.ndim != 2 or p.size == 0:
        raise ModelContractError(f"a probability map must be (height, width) with pixels, got {p.shape}")
    if not np.isfinite(p).all():
        return math.nan
    binary = p > post.binarize_thresh
    if post.area_mode == "map":
        return float(binary.mean())
    return _boxes_fraction(p, binary, post)


def _boxes_fraction(p: np.ndarray, binary: np.ndarray, post: PostprocessSpec) -> float:
    height, width = p.shape
    contours, _ = cv2.findContours(binary.astype(np.uint8) * 255, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    mask = np.zeros((height, width), dtype=np.uint8)
    for contour in contours[: post.max_candidates]:
        (cx, cy), (w, h), angle = cv2.minAreaRect(contour)
        if min(w, h) < post.min_box_side:
            continue
        corners = cv2.boxPoints(((cx, cy), (w, h), angle))
        if _box_score(p, corners) < post.box_thresh:
            continue
        # DB unclip distance of a rectangle: area * ratio / perimeter; a rectangle grows by it on every side
        grow = (w * h) * post.unclip_ratio / (2.0 * (w + h))
        grown = cv2.boxPoints(((cx, cy), (w + 2.0 * grow, h + 2.0 * grow), angle))
        cv2.fillPoly(mask, [np.rint(grown).astype(np.int32)], 1)
    return float(np.count_nonzero(mask)) / float(height * width)


def _box_score(p: np.ndarray, corners: np.ndarray) -> float:
    """The mean map value inside the rectangle (PaddleX `box_score_fast`: the mean over the rectangle's polygon within
    its bounding box)."""
    height, width = p.shape
    x0 = max(0, min(math.floor(float(corners[:, 0].min())), width - 1))
    x1 = max(0, min(math.ceil(float(corners[:, 0].max())), width - 1))
    y0 = max(0, min(math.floor(float(corners[:, 1].min())), height - 1))
    y1 = max(0, min(math.ceil(float(corners[:, 1].max())), height - 1))
    mask = np.zeros((y1 - y0 + 1, x1 - x0 + 1), dtype=np.uint8)
    local = (corners - np.asarray([x0, y0], dtype=np.float32)).astype(np.int32)
    cv2.fillPoly(mask, [local], 1)
    return float(cv2.mean(p[y0 : y1 + 1, x0 : x1 + 1], mask)[0])
