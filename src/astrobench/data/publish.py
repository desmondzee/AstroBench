"""Publish the packed dataset to Hugging Face and render the dataset card and agent-facing data.md."""
from __future__ import annotations

import json
import re
from pathlib import Path

from astrobench.data.pack import FITS_SUFFIXES

ROOT_FILES = {"README.md", "manifest.json"}
HUB_FILES = {".gitattributes"}  # created and kept by the Hub itself
RAW_IMAGETYPES = {"light", "flat", "dark", "bias"}
_IMAGETYP_SUFFIX = re.compile(r"\s+(frame|field)$")
_PROCESSED_HISTORY = re.compile(r"stack|integrat|combin", re.IGNORECASE)
COMBINE_KEYS = ("NCOMBINE", "STACKCNT")
IGNORED_PREFIXES = (".cache/huggingface/",)  # upload_folder's own state, never uploaded
_PLACEHOLDER = re.compile(r"\{\{[^}]*\}\}")


def _fill(template: str, values: dict[str, str]) -> str:
    out = template
    for key, value in values.items():
        out = out.replace("{{" + key + "}}", value)
    if left := _PLACEHOLDER.findall(out):
        raise ValueError(f"unfilled placeholders: {sorted(set(left))}")
    return out


def render_data_md(template: str, repo_id: str, revision: str) -> str:
    return _fill(template, {"HF_REPO": repo_id, "REVISION": revision})


def _dataset_files(dataset_root: Path) -> list[str]:
    rels = (p.relative_to(dataset_root).as_posix() for p in dataset_root.rglob("*") if p.is_file())
    return sorted(r for r in rels if not r.startswith(IGNORED_PREFIXES))


def assert_publishable(dataset_root: Path) -> None:
    """Raise ValueError listing every file that is not raw FITS, or README.md / manifest.json at the root."""
    bad = [r for r in _dataset_files(Path(dataset_root))
           if r not in ROOT_FILES and Path(r).suffix.lower() not in FITS_SUFFIXES]
    if bad:
        raise ValueError("not publishable (only raw .fit/.fits, README.md, manifest.json): "
                         + ", ".join(bad))


def check_manifest(dataset_root: Path) -> list[dict]:
    """Every FITS file on disk is in manifest.json and vice versa (catches stale files from old packs)."""
    dataset_root = Path(dataset_root)
    manifest = json.loads((dataset_root / "manifest.json").read_text())
    listed = {m["dest"] for m in manifest}
    on_disk = {r for r in _dataset_files(dataset_root) if r not in ROOT_FILES}
    problems = [f"not in manifest: {r}" for r in sorted(on_disk - listed)]
    problems += [f"missing on disk: {r}" for r in sorted(listed - on_disk)]
    if problems:
        raise ValueError("manifest.json does not match the dataset: " + "; ".join(problems))
    return manifest


def _header_problems(path: Path) -> list[str]:
    from astropy.io import fits

    try:
        h = fits.getheader(path)
    except Exception as e:  # noqa: BLE001 - any parse failure means the file can't be vetted
        return [f"unreadable FITS header ({type(e).__name__}: {e})"]
    problems = []
    naxis = h.get("NAXIS")
    if naxis != 2:  # raw mono and one-shot-colour (Bayer mosaic) frames are both 2-D
        problems.append(f"NAXIS={naxis} (raw frames are 2-D)")
    for key in COMBINE_KEYS:
        v = h.get(key)
        if v is not None:
            try:
                combined = int(v) > 1
            except (TypeError, ValueError):
                combined = True
            if combined:
                problems.append(f"{key}={v} (combined frame)")
    for line in h.get("HISTORY", []) if "HISTORY" in h else []:
        if _PROCESSED_HISTORY.search(str(line)):
            problems.append(f"HISTORY mentions stacking/integration: {str(line).strip()!r}")
            break
    if "IMAGETYP" in h:
        kind = _IMAGETYP_SUFFIX.sub("", " ".join(str(h["IMAGETYP"]).split()).lower())
        if kind not in RAW_IMAGETYPES:
            problems.append(f"IMAGETYP={h['IMAGETYP']!r} (not a raw light/flat/dark/bias)")
    return problems


def check_headers(dataset_root: Path, rel_paths) -> None:
    """Raise ValueError listing every FITS file whose header says it is not a single raw frame:
    not 2-D, NCOMBINE/STACKCNT > 1, HISTORY mentioning stacking/integration, or an IMAGETYP other
    than light/flat/dark/bias ("Light Frame", "Flat Field", "BIAS", ... are fine)."""
    dataset_root = Path(dataset_root)
    bad = []
    for rel in rel_paths:
        if problems := _header_problems(dataset_root / rel):
            bad.append(f"{rel}: {'; '.join(problems)}")
    if bad:
        raise ValueError(f"{len(bad)} file(s) are not raw frames:\n" + "\n".join(bad))


def verify_remote(api, repo_id: str, revision: str, manifest: list[dict]) -> None:
    """The repo at `revision` must hold exactly the manifest files, README.md and manifest.json."""
    expected = {m["dest"] for m in manifest} | ROOT_FILES
    remote = set(api.list_repo_files(repo_id, repo_type="dataset", revision=revision)) - HUB_FILES
    if remote != expected:
        extra, missing = sorted(remote - expected), sorted(expected - remote)
        raise RuntimeError(f"{repo_id}@{revision} does not match manifest.json: "
                           f"unexpected {extra[:20]}{' ...' if len(extra) > 20 else ''}; "
                           f"missing {missing[:20]}{' ...' if len(missing) > 20 else ''}")


def _exposure_key(label: str):
    m = re.match(r"([\d.]+)", label)
    return (float(m.group(1)) if m else float("inf"), label)


def _fmt_counts(counts: dict[str, int], key=None) -> str:
    if not counts:
        return "—"
    return " · ".join(f"{k} {counts[k]}" for k in sorted(counts, key=key))


def counts_table(manifest: list[dict]) -> str:
    """Markdown frame-count table: one row per target (lights / flats per filter), then the calibration library."""
    targets: dict[str, dict[str, dict[str, int]]] = {}
    darks: dict[str, int] = {}
    bias = 0
    for m in manifest:
        parts = m["dest"].split("/")
        if parts[0] == "calibration":
            if parts[1] == "darks":
                darks[parts[2]] = darks.get(parts[2], 0) + 1
            elif parts[1] == "bias":
                bias += 1
            continue
        slug, kind, filt = parts[0], parts[1], parts[2]
        t = targets.setdefault(slug, {"lights": {}, "flats": {}})
        t[kind][filt] = t[kind].get(filt, 0) + 1

    lines = ["| Target | Lights (frames per filter) | Flats (frames per filter) |", "|---|---|---|"]
    for slug, t in targets.items():
        lines.append(f"| `{slug}` | {_fmt_counts(t['lights'])} | {_fmt_counts(t['flats'])} |")
    lines += ["", "| Calibration | Frames |", "|---|---|"]
    lines.append(f"| Darks (per exposure) | {_fmt_counts(darks, key=_exposure_key)} |")
    lines.append(f"| Bias | {bias} |")
    return "\n".join(lines)


def render_card(template: str, manifest: list[dict], credit: str) -> str:
    if not credit.strip():
        raise ValueError("photographer credit must not be empty")
    return _fill(template, {"COUNTS_TABLE": counts_table(manifest),
                            "PHOTOGRAPHER_CREDIT": credit.strip()})


def publish_dataset(dataset_root: Path, repo_id: str, card: Path, credit: str, api=None) -> str:
    """Vet the files, render the card into dataset_root/README.md, upload the folder (removing remote
    files that are no longer in it), verify the remote file list, and return the resulting commit sha."""
    dataset_root = Path(dataset_root)
    assert_publishable(dataset_root)
    manifest = check_manifest(dataset_root)
    check_headers(dataset_root, [m["dest"] for m in manifest])
    readme = render_card(Path(card).read_text(), manifest, credit)
    (dataset_root / "README.md").write_text(readme)
    if api is None:
        from huggingface_hub import HfApi

        api = HfApi()
    api.create_repo(repo_id, repo_type="dataset", exist_ok=True)
    # delete_patterns="*": a re-publish removes files that are no longer in the folder (the Hub never
    # deletes .gitattributes).
    api.upload_folder(repo_id=repo_id, folder_path=dataset_root, repo_type="dataset",
                      commit_message="Upload AstroBench raw data", delete_patterns="*")
    sha = api.dataset_info(repo_id).sha
    verify_remote(api, repo_id, sha, manifest)
    return sha
