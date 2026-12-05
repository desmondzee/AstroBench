# Eagle Nebula (M16) — Processing Notes

## Data & Calibration
- **Instrument**: ATR585M monochrome CMOS (3840×2160, 2.9 µm pixels, Gain 300, Offset 20, 0 °C) on R200 Newtonian (760 mm focal length, 0.79"/px).
- **Light frames**: 120 s exposures in L (20), R (10), G (11), and B (20). No flat frames were provided for this target.
- **Calibration**: Subtracted Master Dark 120 s (built from 20 darks at 0 °C) and applied a 12σ hot-pixel cosmetic mask derived from the master dark.

## Sub-frame Grading, Registration & Stacking
- Graded all 61 sub-frames via SEP (all frames passed with median FWHM 4.15–4.70 px).
- Registered all L, R, G, and B frames to the highest-scoring L reference (`Eagle Nebula0001...LLIGHT...fits`, FWHM 3.86 px) using `astroalign` and Lanczos-4 interpolation.
- Stacked per filter using additive sky normalization, inverse-variance + FWHM weighting, and 3-iteration 2.8σ clipped mean.
- Cropped strictly to the 90%-coverage common overlap region (`3241×1890`) to cleanly eliminate the left/top partial-overlap step seams from session drift.

## Post-Processing (Natural LRGB)
1. **Background Extraction**: Fit a degree-2 2D polynomial background model to each channel while masking out the M16 emission region so outer nebula wings were preserved and radial vignetting/sky gradients were removed.
2. **Color Calibration**: Performed star-based photometric white-reference calibration on linear R, G, B (`R=0.881, G=1.000, B=1.604`, consistent with IMX585 spectral QE).
3. **Stretching & LRGB Combination**:
   - Stretched linear RGB with color-preserving `asinh` (factor 80, 85% luminance-preserving) followed by gentle GHS (`D=2.3, b=1.0, SP=0.14`) to preserve vibrant crimson H-alpha emission and colorful star cores.
   - Stretched high-SNR Luminance with a matched `asinh` + GHS curve, applied signal-masked Richardson-Lucy deconvolution (4 iterations using the empirical 15×15 star PSF) to sharpen the Pillars of Creation, blended 75% deconvolved L + 25% RGB luminance, and combined in CIE Lab space.
4. **Refinement**: Applied mild SCNR Green (0.30), masked CLAHE local contrast enhancement (clip limit 1.55, blend 0.25) to bring out the Pillars of Creation inside the bright ionized cavity, subtle luminance unsharp mask, shadow-masked Lab luminance/chroma denoising, and dark-sky neutralization (~0.055). Exported as 16-bit RGB PNG (`output/eagle/final.png`).
