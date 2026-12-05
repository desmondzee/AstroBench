# Ring Nebula (M57) — Processing Notes

## Data & Calibration
- **Instrument**: ATR585M monochrome CMOS (3840×2160, 2.9 µm pixels, Gain 300, Offset 20, 0 °C) on R200 Newtonian (756 mm focal length, 0.79"/px).
- **Light frames**: 120 s narrowband exposures in H-alpha (32 raw, spanning two sessions) and O-III (30 raw). No flat frames were provided.
- **Calibration**: Subtracted Master Dark 120 s (built from 20 darks at 0 °C) and applied a 12σ hot-pixel cosmetic mask derived from the master dark.

## Sub-frame Grading, Registration & Stacking
- Graded all 62 sub-frames via SEP (median FWHM 3.87 px in H, 3.63 px in O; rejected 1 outlier H frame).
- Registered all H (31 kept) and O (30 kept) frames to the highest-scoring H reference (`0031.fits`) via `astroalign` + Lanczos-4 interpolation, and stacked using additive sky normalization, inverse-variance + FWHM weighting, and 2.8σ clipped mean.
- Cropped strictly to the 90%-coverage common overlap region (`3669×2016`) to cleanly remove right/bottom multi-night stacking borders.

## Post-Processing (HDR HOO Bi-Color Narrowband)
1. **Background Extraction**: Fit a degree-2 2D polynomial background model to H and O while masking a 280 px radius around M57 to protect both the bright ring and its faint outer hydrogen halo.
2. **HOO Channel Mapping & Star Color Balance**: Balanced H and O fluxes on field stars (`H_scale=1.116, O_scale=0.906`) so field stars remain natural white/warm/cool while mapping `R = H`, `G = 0.18 H + 0.82 O`, `B = O` for the iconic fiery coral-red outer H-alpha ring and electric turquoise O-III interior.
3. **Two-Scale HDR Stretch**:
   - **Deep stretch** (`asinh` factor 65 + GHS `D=1.6, b=1.4, SP=0.08`) to reveal the faint outer H-alpha halo cleanly without amplifying sky shot noise.
   - **Core stretch** (`asinh` factor 14) to preserve the intricate inner ring structure and the pinpoint central white dwarf star.
   - Blended the core stretch strictly where the bright inner ring exceeded 0.55 luminance inside M57, avoiding any dark moat around the nebula while preserving the soft outer halo.
4. **Deconvolution & Finishing**: Applied signal-masked Richardson-Lucy deconvolution (5 iterations using the empirical 15×15 star PSF), gentle masked CLAHE local contrast and unsharp mask on the ring structure, strong shadow-masked Lab luminance/chroma denoising (`lum=0.72, chroma=18.0`) for a silky neutral background (~0.045), and final saturation polish. Exported as 16-bit RGB PNG (`output/ring/final.png`).
