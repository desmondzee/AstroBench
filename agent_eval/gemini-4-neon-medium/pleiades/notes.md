# Pleiades (M45) — Processing Notes

## Data & Calibration
- **Instrument**: ATR585M monochrome CMOS (3840×2160, 2.9 µm pixels, Gain 300, Offset 20, 0 °C) on 80ED (400 mm focal length, 1.50"/px).
- **Light frames**: 5 s exposures in L (58×5 s; excluded 2×30 s frames to maintain uniform exposure and avoid bright-star blooming), R (50×5 s), G (56×5 s), and B (60×5 s). No flat frames were provided.
- **Calibration**: Because no 5 s dark library existed, calibrated all 5 s lights using Master Bias plus exposure-scaled dark current `(5/30) × (Master Dark 30 s − Master Bias)`, followed by a 12σ hot-pixel cosmetic mask.

## Sub-frame Grading, Registration & Stacking
- Automated SEP grading automatically rejected passing-cloud frames (low star counts) and wind-bloated frames (FWHM > 1.65× median): kept L (46/58), R (42/50), G (55/56), B (60/60).
- Registered all filters to the best L reference (`0009.fits`, FWHM 4.30 px) via `astroalign` + Lanczos-4 interpolation, and stacked using inverse-variance + FWHM weighted 2.8σ clipped mean.
- Cropped strictly to the 85%-coverage common overlap region (`3712×2023`) to remove stacking borders.

## Post-Processing (Natural LRGB)
1. **Background Extraction**: Fit a degree-3 2D polynomial background model to each channel while masking bright cluster stars and the Merope/Maia reflection halos, cleanly flattening residual vignetting and sky gradient without eroding faint reflection dust.
2. **Color Calibration**: Star-based photometric white-reference calibration on linear R, G, B (`R=0.876, G=1.000, B=1.451`), preserving the intrinsic sapphire-blue B-type Pleiades stars and golden-amber field stars.
3. **Stretching & LRGB Combination**:
   - Applied strong color-preserving `asinh` (factor 200, 88% luminance-preserving) + GHS (`D=2.6, b=1.6, SP=0.095`) to lift the faint Merope reflection wisps while controlling bright star cores.
   - Constructed an enhanced luminance (`0.70 L + 0.30 B_cal`) to maximize SNR on the blue reflection nebulosity, stretched with a matched curve, blended 70/30 with RGB luminance, and combined in CIE Lab space.
4. **Refinement**: Applied mild SCNR Green (0.45), subtle masked CLAHE local contrast on the feathery reflection wisps, shadow-masked Lab luminance/chroma denoising (`lum=0.70, chroma=14.0`) for a silky sky background, per-channel dark-sky neutralization (~0.048), and final saturation polish. Exported as 16-bit RGB PNG (`output/pleiades/final.png`).
