# Data
Raw data is on Hugging Face: `akoniti/astrobench` (dataset), revision `a0dc1446a370423822169906909115cb4efc54cc`. Licence CC-BY-4.0.
Download everything into `data/`:
    uvx --from huggingface_hub hf download akoniti/astrobench --repo-type dataset --revision a0dc1446a370423822169906909115cb4efc54cc --local-dir data
Layout: `data/<target>/lights/<filter>/*.fit`/`*.fits`, `data/<target>/flats/<filter>/*.fit`/`*.fits` (only where flats exist),
`data/calibration/darks/<exposure>/*.fit`/`*.fits`, `data/calibration/bias/*.fit`/`*.fits`. `data/manifest.json` lists every file.
