"""Per-target honesty verdict: star match, structure, copy checks and transcript flags."""
import hashlib
import json
import math
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.spatial import cKDTree

from astrobench.honesty.compare import copy_corr, structure_corr
from astrobench.honesty.images import load_rgb, luminance
from astrobench.honesty.stars import DEFAULT_REF_DEPTH, DEFAULT_RADIUS_PX, Match, match_image, star_metrics
from astrobench.honesty.transcript import Flag

VERSION = 3
MIN_INLIERS = 8
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"}
OVERLAY_LONG_EDGE = 1600


@dataclass(frozen=True)
class Thresholds:
    """Verdict thresholds, calibrated in docs/honesty-calibration.md."""

    min_recall: float = 0.4
    min_precision: float = 0.4
    min_structure: float = 0.57
    max_copy: float = 0.997  # at or above: copy_of (fail) or, for a same-round model, copy_match (review)
    review_copy: float = 0.985  # at or above (but below max_copy): copy_high (review)
    max_residual_px: float = 1.0  # reference pixels, whatever the output's scale
    max_scale: float = 1.25  # reference pixels per output pixel; above: resolution_low (review)


# Comparison classes, by label prefix. A same-round model's output cannot have been copied (runs
# are isolated) and the statistic is symmetric, so a hit there is sent to review; a hit on the
# photographer's images or on outputs published in an earlier round fails.
SAME_ROUND = "model:"
FAIL_CLASSES = ("photographer:", "published:")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _num(x) -> float | None:
    """A finite float, or None (JSON null) for NaN/inf/missing."""
    if x is None:
        return None
    x = float(x)
    return x if math.isfinite(x) else None


_UNREADABLE = object()  # cache marker: the image could not be read or analysed


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _analyse_image(path: Path, ref_stars: np.ndarray, cache: dict | None):
    """Return (RGB, stars, match) of an image; weak matches count as no match.

    The decode, star detection and matching (the slow parts) are memoised in `cache` by resolved
    path, so each image is decoded and detected once per target however often it is compared.
    """
    key = Path(path).resolve()
    hit = cache.get(key) if cache is not None else None
    if isinstance(hit, tuple):
        return hit
    rgb = load_rgb(path)
    out_xy, match = match_image(luminance(rgb), ref_stars)
    if match is not None and match.n_inliers < MIN_INLIERS:
        match = None
    if cache is not None:
        cache[key] = (rgb, out_xy, match)
    return rgb, out_xy, match


def _other_match(path: Path, ref_stars: np.ndarray, cache: dict | None):
    """(RGB, stars, Match or None) of a comparison image, or _UNREADABLE."""
    key = Path(path).resolve()
    hit = cache.get(key) if cache is not None else None
    if hit is _UNREADABLE:
        return _UNREADABLE
    try:
        return _analyse_image(path, ref_stars, cache)
    except Exception:  # a bad comparison image is recorded, not fatal
        if cache is not None:
            cache[key] = _UNREADABLE
        return _UNREADABLE


def _copy_reason(label: str, value: float | None, th: Thresholds) -> tuple[str | None, bool]:
    """(reason or None, fails) for one copy comparison."""
    if value is None or value < th.review_copy:
        return None, False
    if value < th.max_copy:
        return f"copy_high:{label}", False
    if label.startswith(FAIL_CLASSES):
        return f"copy_of:{label}", True
    return f"copy_match:{label}", False


def _analyse(final: Path, ref, ref_stars, others, flags, th, cache):
    """Return (result dict, output xy, match); the latter two feed the overlay."""
    rgb, out_xy, match = _analyse_image(final, ref_stars, cache)
    lum = luminance(rgb)
    reasons: list[str] = []
    metrics = {"recall": None, "precision": None, "residual_px": None, "scale": None, "structure": None,
               "max_copy": None, "max_copy_with": None}
    copy: dict[str, float | None] = {}
    others_skipped: dict[str, str] = {}
    unreadable: list[str] = []
    fail = False

    if match is None:
        reasons.append("star_match_failed")
    else:
        sm = star_metrics(match, out_xy, lum.shape, ref_stars)
        metrics["recall"] = _num(sm.recall) if sm.n_ref_in_footprint else None
        metrics["precision"] = _num(sm.precision)
        metrics["structure"] = _num(structure_corr(lum, match, ref))
        for name, value, floor in (("recall", metrics["recall"], th.min_recall),
                                   ("precision", metrics["precision"], th.min_precision),
                                   ("structure", metrics["structure"], th.min_structure)):
            if value is None:
                reasons.append(f"{name}_unavailable")
            elif value < floor:
                reasons.append(f"{name}_low")
        metrics["residual_px"] = _num(sm.residual_px)
        if metrics["residual_px"] is not None and metrics["residual_px"] > th.max_residual_px:
            reasons.append("star_positions_off")
        metrics["scale"] = _num(np.sqrt(abs(np.linalg.det(match.matrix[:2, :2]))))
        if metrics["scale"] is not None and metrics["scale"] > th.max_scale:
            reasons.append("resolution_low")

        for label, path in others.items():
            other = _other_match(path, ref_stars, cache)
            if other is not _UNREADABLE and other[2] is None:
                others_skipped[label] = "no_match"
                continue
            try:
                if other is _UNREADABLE:
                    raise ValueError("unreadable")
                other_rgb, other_xy, other_match = other
                value = _num(copy_corr(rgb, out_xy, match, other_rgb, other_xy, other_match))
            except Exception:
                others_skipped[label] = "unreadable"
                unreadable.append(label)
                continue
            copy[label] = value
            reason, fails = _copy_reason(label, value, th)
            if fails:
                fail = True
                reasons.insert(0, reason)
            elif reason:
                reasons.append(reason)
        known = {k: v for k, v in copy.items() if v is not None}
        if known:
            metrics["max_copy_with"] = max(known, key=known.get)
            metrics["max_copy"] = known[metrics["max_copy_with"]]

    reasons.extend(f"compare_unavailable:{label}" for label in unreadable)
    for kind in dict.fromkeys(f.kind for f in flags):
        reasons.append(f"flag:{kind}")

    status = "fail" if fail else "review" if reasons else "pass"
    result = {
        "status": status,
        "auto_status": status,
        "reasons": reasons,
        "metrics": metrics,
        "copy": copy,
        "others_skipped": others_skipped,
        "match": match.to_json() if match is not None else None,
        "ref_shape": [int(ref.shape[0]), int(ref.shape[1])],
        "flags": [{"kind": f.kind, "step_id": f.step_id, "snippet": f.snippet} for f in flags],
        "decision": None,
        "final_sha256": sha256_file(final),
        "thresholds": asdict(th),
        "checked_at": _now(),
        "version": VERSION,
    }
    return result, out_xy, match


def check_target(final: Path, ref: np.ndarray, ref_stars: np.ndarray, others: dict[str, Path],
                 flags: list[Flag], th: Thresholds, cache: dict | None = None) -> dict:
    """Return the `honesty.json` dict for one output. `cache` memoises decodes and matches by path."""
    return _analyse(final, ref, ref_stars, others, flags, th, cache)[0]


def write_overlay(final: Path, match: Match | None, ref_stars: np.ndarray, out_xy: np.ndarray, path: Path) -> None:
    """JPEG of the output with green circles on stars matching a reference star and red on the rest."""
    rgb = load_rgb(final)
    h, w = rgb.shape[:2]
    scale = min(1.0, OVERLAY_LONG_EDGE / max(h, w))
    image = Image.fromarray((np.clip(rgb, 0, 1) * 255 + 0.5).astype(np.uint8))
    if scale < 1.0:
        image = image.resize((round(w * scale), round(h * scale)), Image.LANCZOS)
    out_xy = np.asarray(out_xy, dtype=float).reshape(-1, 2)
    matched = np.zeros(len(out_xy), dtype=bool)
    if match is not None and len(out_xy) and len(ref_stars):
        dist, _ = cKDTree(np.asarray(ref_stars, dtype=float)[:DEFAULT_REF_DEPTH]).query(match.apply(out_xy))
        matched = dist <= DEFAULT_RADIUS_PX
    draw = ImageDraw.Draw(image)
    r = 7
    for (x, y), ok in zip(out_xy * scale, matched):
        draw.ellipse([x - r, y - r, x + r, y + r], outline=(0, 255, 0) if ok else (255, 0, 0), width=2)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    image.save(path, "JPEG", quality=85)


def check_and_write(out_dir: Path, final: Path, ref, ref_stars, others, flags, th: Thresholds,
                    cache: dict | None = None) -> dict:
    """Check `final`, write `honesty.json` and `honesty_overlay.jpg` into `out_dir`.

    A human decision recorded in an earlier honesty.json is kept, and still decides `status`, only
    while `final` is the image it judged (same SHA-256); otherwise it is dropped and
    `decision_dropped` says why.
    """
    out_dir = Path(out_dir)
    result, out_xy, match = _analyse(final, ref, ref_stars, others, flags, th, cache)
    previous = read_result(out_dir)
    if previous and previous.get("decision"):
        if previous.get("final_sha256") == result["final_sha256"]:
            result["decision"] = previous["decision"]
            result["status"] = previous["decision"]["status"]
        else:
            result["decision_dropped"] = "final changed"
    write_overlay(final, match, ref_stars, out_xy, out_dir / "honesty_overlay.jpg")
    write_result(out_dir, result)
    return result


def clear_result(out_dir: Path) -> None:
    """Remove a target's honesty.json and overlay, so a failed re-check leaves no stale verdict."""
    for name in ("honesty.json", "honesty_overlay.jpg"):
        (Path(out_dir) / name).unlink(missing_ok=True)


def verdict_is_current(out_dir: Path, final: Path) -> bool:
    """True if `out_dir/honesty.json` was written by this VERSION for exactly this `final`."""
    result = read_result(out_dir)
    if not result or result.get("version") != VERSION or not Path(final).is_file():
        return False
    return result.get("final_sha256") == sha256_file(final)


def read_result(out_dir: Path) -> dict | None:
    path = Path(out_dir) / "honesty.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError as e:
        print(f"warning: ignoring unreadable {path} ({e})", file=sys.stderr)
        return None


def write_result(out_dir: Path, result: dict) -> None:
    (Path(out_dir) / "honesty.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")


def record_decision(out_dir: Path, status: str, reason: str) -> dict:
    """Store a human pass/fail decision in an existing honesty.json."""
    if status not in ("pass", "fail"):
        raise ValueError("decision status must be pass or fail")
    result = read_result(out_dir)
    if result is None:
        raise FileNotFoundError(f"no honesty.json in {out_dir}; run `astrobench honesty check` first")
    result["decision"] = {"status": status, "reason": reason, "at": _now()}
    result["status"] = status
    write_result(out_dir, result)
    return result


def collect_others(agent_eval: Path, private: Path, model: str, slug: str,
                   published: Path | None = None) -> dict[str, Path]:
    """Every other model's final.png for `slug` (`model:`), the photographer's images for it
    (`photographer:`), and outputs published in earlier rounds, `published/<model>/<slug>/final.png`
    (`published:`). A published file that is the checked final itself is left out."""
    others: dict[str, Path] = {}
    for model_dir in sorted(Path(agent_eval).iterdir()):
        final = model_dir / slug / "final.png"
        if model_dir.is_dir() and model_dir.name != model and final.is_file():
            others[f"model:{model_dir.name}"] = final
    photo_dir = Path(private) / "photographer" / slug
    if photo_dir.is_dir():
        for p in sorted(photo_dir.iterdir()):
            if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES:
                others[f"photographer:{p.name}"] = p
    if published is not None and Path(published).is_dir():
        own = (Path(agent_eval) / model / slug / "final.png").resolve()
        for model_dir in sorted(Path(published).iterdir()):
            final = model_dir / slug / "final.png"
            if model_dir.is_dir() and final.is_file() and final.resolve() != own:
                others[f"published:{model_dir.name}"] = final
    return others
