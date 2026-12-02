"""Publish the packed dataset to Hugging Face and render the dataset card and agent-facing data.md."""
from __future__ import annotations

import json
import re
from pathlib import Path

from astrobench.data.pack import FITS_SUFFIXES

ROOT_FILES = {"README.md", "manifest.json"}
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
    """Render the card into dataset_root/README.md, upload the folder, return the resulting commit sha."""
    dataset_root = Path(dataset_root)
    assert_publishable(dataset_root)
    manifest = check_manifest(dataset_root)
    readme = render_card(Path(card).read_text(), manifest, credit)
    (dataset_root / "README.md").write_text(readme)
    if api is None:
        from huggingface_hub import HfApi

        api = HfApi()
    api.create_repo(repo_id, repo_type="dataset", exist_ok=True)
    api.upload_folder(repo_id=repo_id, folder_path=dataset_root, repo_type="dataset",
                      commit_message="Upload AstroBench raw data")
    # upload_folder may split a large upload into several commits; the head is the final one.
    return api.dataset_info(repo_id).sha
