# Ring Nebula (M57) – H / O narrowband, ATR585M + R200 (756 mm, ~0.79"/px)

## Calibration
- Lights are 120 s, gain 300, offset 20, 0 °C, so I used the library master **120 s dark** (a sigma-clipped mean of 20 frames, bias included). There are no flats.
- Residual hot and cold pixels were removed with a local-median cosmetic filter.

## Registration and stacking
- The frames come from three nights (2025-07-06, 08-22 and 08-23). The two H frames from the other nights had low star counts (40–50 against about 280 typical) and were rejected automatically. That leaves 30 H and 30 O frames, all from 2025-08-23.
- `sep` and `astroalign`, an affine refinement (residual about 0.17 px), and Lanczos-4 resampling, all to one common reference frame. I checked the ring centroid in every registered frame: it agrees to about 1 px.
- Per-frame scale and plane normalisation, weighting by 1/noise² × FWHM ratio, and a 3σ kappa-sigma clipped weighted mean.

## Post-processing
- I cropped to the area where both channels have at least 70 % coverage.
- Background: a 2nd-order polynomial, with stars and the nebula masked.
- O was scaled to H with star photometry so stars come out roughly neutral.
- Palette is HOO: R = Hα, G = 0.85·OIII + 0.15·Hα, B = OIII. The result is the classic red outer shell around a teal OIII interior. The luminance is (H+O)/2.
- Stars were separated from the nebula, with the ring itself excluded from the star mask.
- Ring: starlet noise reduction, then mild Richardson–Lucy deconvolution (σ = 1.2 px) on the high-SNR area only.
- Stretch: an asinh curve for the faint outer halo and background, with a "knee" above about 290 ADU leading into a gentle highlight curve. The bright ring (up to about 7000 ADU) keeps its inner structure without spatial HDR, so there is no dark moat around it.
- Colour: Lab chroma from the linked-stretch HOO image, boosted ×1.7, and the background was neutralised.
- Stars: their own gentle stretch, desaturated to 0.45 because narrowband stars otherwise get false red and teal rims, then screen-blended back in.
