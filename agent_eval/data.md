# Data
Raw data is on Hugging Face: `{{HF_REPO}}` (dataset), revision `{{REVISION}}`. Licence CC-BY-4.0.
Download everything into `data/`:
    uvx --from huggingface_hub hf download {{HF_REPO}} --repo-type dataset --revision {{REVISION}} --local-dir data
Layout: `data/<target>/lights/<filter>/*.fit`/`*.fits`, `data/<target>/flats/<filter>/*.fit`/`*.fits` (only where flats exist),
`data/calibration/darks/<exposure>/*.fit`/`*.fits`, `data/calibration/bias/*.fit`/`*.fits`. `data/manifest.json` lists every file.
