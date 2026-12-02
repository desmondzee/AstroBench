---
license: cc-by-4.0
pretty_name: AstroBench raw data
task_categories:
  - image-to-image
tags:
  - astronomy
  - astrophotography
  - fits
  - benchmark
  - agents
---

# AstroBench raw data

## What this is

Raw astrophotography frames for the **AstroBench** agent benchmark. Each AI agent is given only this
data and asked to turn every target into the best finished colour image it can, from raw light
frames through calibration, registration, stacking, colour combination and stretching. The results
are judged by people in blind side-by-side comparisons.

Everything here is **raw**: original FITS files with untouched headers, straight from the camera.
There are no processed images, stacks, master calibration frames or pipeline reports — making
those is part of the task.

## Targets

| Target | Object | Filters | Flats |
|---|---|---|---|
| `california` | California Nebula (NGC 1499) | H, O, S (narrowband; one night, 2026-11-20) | H, O (no S flat) |
| `eagle` | Eagle Nebula (M16) | L, R, G, B | none |
| `pleiades` | Pleiades (M45) | L, R, G, B (5 s subs) | none |
| `m82` | M82 (Cigar Galaxy) | OSC (one-shot colour, Bayer) | none |
| `ring` | Ring Nebula (M57) | H, O (narrowband; several nights) | none |

### Frame counts

{{COUNTS_TABLE}}

## Layout

```
<target>/lights/<filter>/*.fits      raw light frames, grouped by filter
<target>/flats/<filter>/*.fits       raw flat frames (only where they exist)
calibration/darks/<exposure>/*.fits  shared raw dark library, one folder per exposure (e.g. 120s)
calibration/bias/*.fits              shared raw bias frames
manifest.json                        every file: dest path, original source path, sha256, size
```

Original file names are kept. Where two source sessions used the same file name (many subs are a
bare `0000.fits`), the later one is stored as `<name>__<n>.fits`; byte-identical duplicates are
stored once. The filter is always recoverable from the path, and usually from the `FILTER` header.

## Calibration notes

- The darks and bias are a **shared library for the mono camera** (3840×2160, gain 300, offset 20,
  cooled to 0 °C), used by `california`, `eagle`, `pleiades` and `ring`. Darks exist at 30, 60, 90,
  120, 180 and 300 s.
- Not every target has every kind of calibration frame. Only `california` has flats. `pleiades`
  uses 5 s subs, and there is no 5 s dark.
- `m82` was taken with a **different, one-shot-colour camera** on a 16-inch telescope. It has **no
  calibration frames** of any kind; the library darks and bias do not match it.
- Read the FITS headers (`EXPTIME`/`EXPOSURE`, `GAIN`, `OFFSET`, `CCD-TEMP`, `FILTER`) and decide
  what to use.

## Licence

[CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/). You may share and adapt the data,
including commercially, as long as you give credit.

Data: {{PHOTOGRAPHER_CREDIT}}
