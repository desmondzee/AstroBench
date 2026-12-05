# M82 (Cigar Galaxy) — Processing Notes

## Data & Calibration
- **Instrument**: ZWO ASI294MC Pro one-shot color (OSC) CMOS (4144×2822, 4.63 µm pixels, `BAYERPAT='RGGB'`, Gain 120, Offset 30, −8.9 to −7.3 °C) at ~2708 mm focal length (0.35"/px).
- **Light frames**: 25×300 s OSC exposures (125 min total).
- **Calibration Decision**: Inspected FITS headers and confirmed that the shared calibration library (`ATR585M`, 3840×2160 monochrome) belongs to a completely different camera and sensor geometry, so no mono darks/bias were applied. Instead:
  - Applied per-Bayer-subchannel cosmetic correction (6σ and >250 ADU deviation from 3×3 same-color median) **prior to debayering** so hot/cold pixels could not spread into colored crosses during demosaicing.
  - Debayered using OpenCV edge-aware demosaicing (`COLOR_BAYER_BG2RGB_EA`, verified on a synthetic RGGB test pattern to map `[0,0]=R, [0,1]=G, [1,0]=G, [1,1]=B`).

## Sub-frame Grading, Registration & Stacking
- Graded all 25 debayered frames on luminance via SEP (all 25 passed; median FWHM 13.12 px, expected for oversampled 2708 mm focal length).
- Registered all 25 RGB frames to the highest-scoring reference (`...0009.fit`) via `astroalign` + Lanczos-4 resampling, and stacked R, G, B separately using inverse-variance + FWHM weighted 2.8σ clipped mean.
- Cropped strictly to the 85%-coverage valid overlap region (`3843×2717`) to remove stacking borders.

## Post-Processing (OSC)
1. **Background, Vignetting & Amp Glow Removal**: Built an explicit elliptical exclusion mask centered on M82 (generously covering both the galaxy disk and its perpendicular H-alpha starburst superwind plumes) and fit a 28×20 thin-plate-spline RBF background model (`smoothing=0.03`) to each channel. This cleanly removed the severe uncalibrated radial vignetting and strongly suppressed the left-edge ASI294MC Pro starburst amp glow while preserving M82's outer halo and plumes.
2. **Color Calibration**: Star-based photometric white-reference calibration on background-subtracted linear RGB (`R=1.143, G=1.000, B=2.080`).
3. **Stretching & PSF Deconvolution**:
   - Applied color-preserving `asinh` (factor 200, 88% luminance-preserving) + GHS (`D=2.1, b=1.2, SP=0.14`) to reveal the faint outer disk and crimson starburst plumes without blowing out the core.
   - Estimated the empirical 25×25 star PSF and applied signal-masked Richardson-Lucy deconvolution (9 iterations, 65% blend) to luminance, sharply resolving M82's twisting core dust lanes.
4. **HDR Detail & Finishing**: Applied masked CLAHE local contrast (clip limit 2.2, blend 0.38) and two-scale luminance unsharp masking (`sigma=3.5` and `1.5`), mild SCNR Green (0.45), shadow-masked Lab luminance/chroma denoising (`lum=0.65, chroma=14.0`), per-channel dark-sky neutralization (~0.046), and final saturation polish. Exported as 16-bit RGB PNG (`output/m82/final.png`).
