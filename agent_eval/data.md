# Data
Raw data is on Hugging Face: `{{HF_REPO}}` (dataset), revision `{{REVISION}}`. Licence CC-BY-4.0.
Download everything into `data/`:
    uvx --from huggingface_hub hf download {{HF_REPO}} --repo-type dataset --revision {{REVISION}} --local-dir data
Layout: `data/<target>/lights/<filter>/*.fits`, `data/<target>/flats/<filter>/*.fits` (only where flats exist),
`data/calibration/darks/<exposure>/*.fits`, `data/calibration/bias/*.fits`. `data/manifest.json` lists every file.
