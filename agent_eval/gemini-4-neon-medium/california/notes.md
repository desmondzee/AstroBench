# California Nebula (NGC 1499) — Processing Notes

## Data & Calibration
- **Instrument**: ATR585M monochrome CMOS (3840×2160, 2.9 µm pixels, Gain 300, Offset 20, 0 °C) on 80ED (400 mm focal length, 1.50"/px).
- **Light frames**: 180 s exposures in narrowband H-alpha (25 raw), O-III (10 raw), and S-II (10 raw).
- **Master Calibration**:
  - Built Master Bias (50 frames) and Master Dark 180 s (20 frames) via 3-iteration 3σ-clipped mean.
  - Built Master Flats for H (20/21 valid frames; rejected `0000 (20).fits` which was severely underexposed at median 1901 ADU vs ~33,000 ADU) and O (6/6 frames), subtracting bias + exposure-scaled dark current prior to normalization and sigma-clipping.
  - Visual inspection of Master Flat H and Master Flat O confirmed identical vignetting and dust mote positions (dust on sensor window/flattener rather than filter wheel). Therefore, Master Flat H (higher SNR, 656 nm vs 672 nm) was also applied to S-II lights, cleanly removing all dust motes.
  - Cosmetic hot-pixel correction (12σ threshold from Master Dark 180 s) applied to all calibrated frames.

## Sub-frame Grading, Registration & Stacking
- Measured background median, RMS, star count, FWHM, and eccentricity on every sub-frame via SEP.
- Rejected saturated frame `H/0004.fits` (median 65,535 ADU) and unaligned frame `H/0005.fits`.
- Registered all H (23 kept), O (10 kept), and S (10 kept) frames to the highest-scoring H reference (`0002(1).fits`, FWHM 3.58 px) using `astroalign` similarity/affine transforms and Lanczos-4 resampling.
- Stacked with additive background normalization, inverse-variance + FWHM weighting, and 3-iteration 2.8σ Winsorized sigma-clipped mean.
- Cropped strictly to the valid common overlap region (`3743×1936`) to remove stacking edges.

## Post-Processing (Refined SHO Hubble Palette)
1. **Background Extraction**: Degree-2 2D polynomial background model fit with an automatic H-alpha nebula exclusion mask so diffuse emission was preserved.
2. **Channel Stretching & Denoising**: Applied Generalized Hyperbolic Stretch (GHS) independently to H, S, and O to match dynamic range without blowing out the bright northern shock front; applied star-preserving bilateral denoising to reduce narrowband noise in lower-SNR S and O channels.
3. **SHO Palette & SCNR**: Mapped S-II, H-alpha, and O-III into a refined Hubble Palette (copper-gold/amber ionization ridges with subtle cool slate-teal interior contrast). Applied SCNR Green (0.68) to remove raw SHO green dominance and inverted-SCNR Magenta (0.85) to eliminate magenta narrowband star halos.
4. **Synthetic Luminance & Detail**: Constructed a high-SNR synthetic luminance (`0.78 H + 0.22 S`), applied signal-masked Richardson-Lucy deconvolution (4 iterations using the empirical 15×15 star PSF), and combined with SHO chroma in CIE Lab space.
5. **Finishing**: Subtle masked CLAHE local contrast, gentle unsharp mask on bright filaments, shadow-masked Lab luminance/chroma denoising, per-channel dark-sky neutralization (~0.048), and final tonal/saturation polish. Exported as 16-bit RGB PNG (`output/california/final.png`).
