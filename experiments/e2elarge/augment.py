"""Per-image edit chains: 1-3 edits for the configured share of images (decision 361).

`plan_chain` draws concrete parameters from a seeded stream (plan time, no image read); `apply_chain` applies the planned
ops to bytes. Five ops reuse `curation.ground_truth.transforms.apply_transform` (resize, reencode, crop, blur,
watermark); border, caption strip, screenshot frame, colour shift, rotation and format change are added here. Every
op yields PNG except `reencode` and `format_change`, so the extension of the last op names the file's extension.
Caption and watermark text come from the folder metadata handed in by the layout; this module holds no text.
"""

from __future__ import annotations

import io
import math
from collections.abc import Mapping, Sequence
from typing import Any

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from curation.ground_truth.rng import Stream
from curation.ground_truth.transforms import (
    TransformSkip,
    apply_transform,
    format_extension,
    validate_format,
)

PNG_EXT = ".png"


def _pick(stream: Stream, rng: Sequence[Any]) -> Any:
    """A uniform value in [low, high]: an integer when both ends are, else a float rounded to 3 places."""
    lo, hi = rng
    if isinstance(lo, int) and isinstance(hi, int):
        return lo + stream.below(hi - lo + 1)
    return round(lo + (hi - lo) * (stream.below(1_000_001) / 1_000_000), 3)


def _weighted(stream: Stream, weights: Mapping[str, float]) -> str:
    total = sum(weights.values())
    x = stream.below(1_000_000) / 1_000_000 * total
    acc = 0.0
    last = ""
    for name in sorted(weights):
        if weights[name] <= 0:
            continue
        last = name
        acc += weights[name]
        if x < acc:
            return name
    return last


def _op_params(op: str, cfg: Mapping[str, Any], stream: Stream, text: str) -> dict[str, Any]:
    if op == "resize":
        return {"long_side": _pick(stream, cfg["long_side"]), "resample": cfg["resample"]}
    if op == "reencode":
        return {
            "format": cfg["format"],
            "quality": _pick(stream, cfg["quality"]),
            "generations": _pick(stream, cfg["generations"]),
        }
    if op == "crop":
        return {"keep_fraction": _pick(stream, cfg["keep_fraction"])}
    if op == "blur":
        kind = stream.choice(cfg["kinds"])
        if kind == "gaussian":
            return {"kind": kind, "radius": _pick(stream, cfg["radius"])}
        return {
            "kind": kind,
            "length_px": _pick(stream, cfg["length_px"]),
            "angle_degrees": _pick(stream, cfg["angle_degrees"]),
        }
    if op == "watermark":
        return {
            "kind": "text",
            "texts": [text],
            "font_size_fraction": _pick(stream, cfg["font_size_fraction"]),
            "opacity": _pick(stream, cfg["opacity"]),
            "position": stream.choice(cfg["position"]),
            "color": list(cfg["color"]),
            "rotation_degrees": _pick(stream, cfg["rotation_degrees"]),
        }
    if op == "border":
        return {
            "fraction": _pick(stream, cfg["fraction"]),
            "style": stream.choice(cfg["styles"]),
            "color": [stream.below(256) for _ in range(3)],
        }
    if op == "caption":
        return {
            "text": text,
            "strip_fraction": _pick(stream, cfg["strip_fraction"]),
            "font_size_fraction": cfg["font_size_fraction"],
            "position": stream.choice(cfg["position"]),
        }
    if op == "screenshot_frame":
        return {"bar_fraction": _pick(stream, cfg["bar_fraction"]), "style": stream.choice(cfg["styles"])}
    if op == "color_shift":
        mode = stream.choice(cfg["modes"])
        out: dict[str, Any] = {"mode": mode}
        if mode == "shift":
            out["shift"] = [_pick(stream, cfg["shift"]) for _ in range(3)]
        elif mode == "contrast":
            out["contrast"] = _pick(stream, cfg["contrast"])
        return out
    if op == "rotate":
        if cfg["right_angles"] and stream.below(1_000_000) / 1_000_000 >= cfg["tilt_share"]:
            return {"right_angle": int(stream.choice(cfg["right_angles"]))}
        return {
            "tilt_degrees": _pick(stream, cfg["tilt_degrees"]),
            "fill": [stream.below(256) for _ in range(3)],
        }
    if op == "format_change":
        return {"format": stream.choice(cfg["formats"]), "quality": _pick(stream, cfg["quality"])}
    raise ValueError(f"unknown edit op {op!r}")


def plan_chain(aug: Mapping[str, Any], stream: Stream, text: str) -> list[dict[str, Any]]:
    """1-3 distinct ops (count by `ops_per_image_weights`), each with concrete parameters."""
    count = int(_weighted(stream.child("count"), aug["ops_per_image_weights"]))
    weights = {name: cfg["weight"] for name, cfg in aug["ops"].items() if cfg["weight"] > 0}
    chain: list[dict[str, Any]] = []
    for i in range(min(count, len(weights))):
        op = _weighted(stream.child("op", str(i)), weights)
        weights.pop(op)
        chain.append(
            {"op": op, "params": _op_params(op, aug["ops"][op], stream.child("params", str(i)), text)}
        )
    return chain


def planned_extension(chain: Sequence[Mapping[str, Any]], original_ext: str) -> str:
    """The extension the last op of the chain writes (the file's own when the chain is empty)."""
    if not chain:
        return original_ext.lower()
    last = chain[-1]
    if last["op"] in ("reencode", "format_change"):
        return str(format_extension(validate_format(last["params"]["format"])))
    return PNG_EXT


# ---- ops added here ----------------------------------------------------------------------------------------------
def _open_working(data: bytes) -> Image.Image:
    try:
        im = Image.open(io.BytesIO(data))
        if getattr(im, "n_frames", 1) > 1:
            raise TransformSkip("animated or multi-frame source")
        im.load()
    except TransformSkip:
        raise
    except Exception as exc:
        raise TransformSkip(f"cannot decode: {type(exc).__name__}") from None
    return im if im.mode in ("RGB", "RGBA") else im.convert("RGBA" if "A" in im.getbands() else "RGB")


def _png(im: Image.Image) -> bytes:
    out = io.BytesIO()
    im.save(out, format="PNG", compress_level=6)
    return out.getvalue()


def _font(size_px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    return ImageFont.load_default(size=max(6, size_px))


def _border(im: Image.Image, p: Mapping[str, Any]) -> Image.Image:
    pad = max(1, round(p["fraction"] * min(im.size)))
    w, h = im.size
    if p["style"] == "solid":
        canvas = Image.new(
            im.mode, (w + 2 * pad, h + 2 * pad), tuple(p["color"]) + ((255,) if im.mode == "RGBA" else ())
        )
    else:
        canvas = im.resize((w + 2 * pad, h + 2 * pad)).filter(ImageFilter.GaussianBlur(max(1, pad / 2)))
    canvas.paste(im, (pad, pad))
    return canvas


def _caption(im: Image.Image, p: Mapping[str, Any]) -> Image.Image:
    w, h = im.size
    strip = max(8, round(p["strip_fraction"] * h))
    size = max(6, round(p["font_size_fraction"] * strip))
    draw = ImageDraw.Draw(im)
    while size > 6:
        left, top, right, bottom = draw.textbbox((0, 0), p["text"], font=_font(size))
        if right - left <= w - 4:
            break
        size -= 1
    left, top, right, bottom = draw.textbbox((0, 0), p["text"], font=_font(size))
    if right - left > w:
        raise TransformSkip("caption text does not fit the image width")
    canvas = Image.new(im.mode, (w, h + strip), (24, 24, 24) + ((255,) if im.mode == "RGBA" else ()))
    y_img = strip if p["position"] == "top" else 0
    canvas.paste(im, (0, y_img))
    y_strip = 0 if p["position"] == "top" else h
    ImageDraw.Draw(canvas).text(
        ((w - (right - left)) // 2 - left, y_strip + (strip - (bottom - top)) // 2 - top),
        p["text"],
        font=_font(size),
        fill=(235, 235, 235),
    )
    return canvas


def _screenshot(im: Image.Image, p: Mapping[str, Any]) -> Image.Image:
    w, h = im.size
    bar = max(8, round(p["bar_fraction"] * h))
    pad = bar if p["style"] == "phone" else 0
    canvas = Image.new(im.mode, (w, h + bar + pad), (236, 236, 240) + ((255,) if im.mode == "RGBA" else ()))
    canvas.paste(im, (0, bar))
    d = ImageDraw.Draw(canvas)
    r = max(2, bar // 5)
    if p["style"] == "browser":
        for i, c in enumerate(((255, 96, 92), (255, 189, 68), (0, 202, 78))):
            d.ellipse((r + i * 3 * r, bar // 2 - r, r + i * 3 * r + 2 * r, bar // 2 + r), fill=c)
        d.rounded_rectangle(
            (12 * r, bar // 2 - r, max(13 * r, w - 2 * r), bar // 2 + r), radius=r, fill=(255, 255, 255)
        )
    else:
        d.rounded_rectangle(
            (w // 2 - 6 * r, bar // 2 - r // 2, w // 2 + 6 * r, bar // 2 + r // 2),
            radius=r,
            fill=(30, 30, 30),
        )
        d.rounded_rectangle(
            (w // 2 - 8 * r, h + bar + pad // 2 - r // 2, w // 2 + 8 * r, h + bar + pad // 2 + r // 2),
            radius=r,
            fill=(60, 60, 60),
        )
    return canvas


def _color(im: Image.Image, p: Mapping[str, Any]) -> Image.Image:
    alpha = im.getchannel("A") if im.mode == "RGBA" else None
    rgb = im.convert("RGB")
    if p["mode"] == "grayscale":
        out = rgb.convert("L").convert("RGB")
    elif p["mode"] == "contrast":
        out = ImageEnhance.Contrast(rgb).enhance(p["contrast"])
    else:
        r, g, b = rgb.split()
        out = Image.merge(
            "RGB",
            tuple(
                c.point(lambda v, s=s: max(0, min(255, v + s)))
                for c, s in zip((r, g, b), p["shift"], strict=True)
            ),
        )
    if alpha is not None:
        out.putalpha(alpha)
    return out


def _rotate(im: Image.Image, p: Mapping[str, Any]) -> Image.Image:
    if "right_angle" in p:
        return im.rotate(p["right_angle"], expand=True)
    fill = tuple(p["fill"]) + ((255,) if im.mode == "RGBA" else ())
    return im.rotate(p["tilt_degrees"], expand=True, resample=Image.Resampling.BICUBIC, fillcolor=fill)


_OWN = {
    "border": _border,
    "caption": _caption,
    "screenshot_frame": _screenshot,
    "color_shift": _color,
    "rotate": _rotate,
}


def apply_edit(op: str, params: Mapping[str, Any], data: bytes, stream: Stream) -> tuple[bytes, str]:
    """One planned op on image bytes. Returns (bytes, extension); `TransformSkip` when the image cannot take it."""
    if op in _OWN:
        return _png(_OWN[op](_open_working(data), params)), PNG_EXT
    if op == "resize":
        size = Image.open(io.BytesIO(data)).size
        scale = min(1.0, params["long_side"] / max(size))
        out, ext, _ = apply_transform(
            "resize", {"scale": scale, "resample": params["resample"]}, data, stream
        )
        return out, ext
    if op == "reencode":
        cur = data
        ext = PNG_EXT
        for _ in range(params["generations"]):
            cur, ext, _ = apply_transform(
                "reencode", {"format": params["format"], "quality": params["quality"]}, cur, stream
            )
        return cur, ext
    if op == "format_change":
        out, ext, _ = apply_transform(
            "reencode", {"format": params["format"], "quality": params["quality"]}, data, stream
        )
        return out, ext
    if op in ("crop", "blur", "watermark"):
        out, ext, _ = apply_transform(op, params, data, stream)
        return out, ext
    raise ValueError(f"unknown edit op {op!r}")


def apply_chain(
    chain: Sequence[Mapping[str, Any]], data: bytes, ext: str, stream: Stream
) -> tuple[bytes, str, list[dict[str, Any]]]:
    """Apply the planned ops in order. An op the image cannot take is recorded as skipped and the chain goes on."""
    done: list[dict[str, Any]] = []
    for i, step in enumerate(chain):
        try:
            data, ext = apply_edit(step["op"], step["params"], data, stream.child("apply", str(i)))
            done.append({"op": step["op"], "params": step["params"], "applied": True})
        except TransformSkip as exc:
            done.append({"op": step["op"], "params": step["params"], "applied": False, "skipped": str(exc)})
        except (OSError, ValueError, OverflowError) as exc:  # a decoder or encoder limit of this one image
            done.append(
                {
                    "op": step["op"],
                    "params": step["params"],
                    "applied": False,
                    "skipped": f"{type(exc).__name__}: {exc}",
                }
            )
    return data, ext, done


def ceil_div(a: int, b: int) -> int:
    return math.ceil(a / b)
