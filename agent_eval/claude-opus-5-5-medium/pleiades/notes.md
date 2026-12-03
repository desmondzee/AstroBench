# Pleiades (M45) – L, R, G, B, 5 s subs, ATR585M + 80ED (400 mm, ~1.5"/px)

## Calibration
- The subs are 5 s, and there is no 5 s dark in the library. At 0 °C the dark current over 5 s is negligible, so I subtracted the **master bias** (a sigma-clipped mean of 50 frames) and then removed residual hot pixels with a local-median cosmetic filter.
- The L folder holds two 30 s subs. I excluded them so that every frame in the stack has the same exposure and calibration.
- There are no flats; vignetting and gradients were handled by the background model.

## Frame selection, registration and stacking
- Part of the session was hit by cloud or haze, with star counts dropping from about 180 to under 10. Frames with fewer than 20 detected stars were not registered. Frames with fewer than 60 % of the median star count, or 1.4× the median FWHM, were rejected. The final stacks use L 43, R 38, G 52 and B 54 frames.
- Registration used `sep` and `astroalign`, refined to an affine fit and resampled with Lanczos-4. Normalisation (scale and plane) went to the best frame per filter, followed by a weighted 3σ kappa-sigma clipped mean.

## Post-processing
- I cropped to the area where every channel has at least 70 % coverage.
- Background: a 2nd-order polynomial fitted to the darkest 20 % of star-masked tiles, per channel.
- Colour calibration: photometry of 359 stars, scaled so the median star is white. The R, G and B PSFs were matched to the widest FWHM.
- Luminance is an SNR-weighted combination of L and the synthetic luminance R+G+B, which cuts noise by about 30 %.
- I tried a star-separated workflow. It left the brightest saturated members as hard discs with odd cores, so I used a single-image workflow instead:
  - starlet noise reduction;
  - an asinh stretch for the faint reflection nebulosity, with a "knee" above about 180 ADU. The knee switches to a much gentler curve so the bright stars are not bloated.
- Colour: a linked stretch of RGB taken into Lab, with lightness replaced by the processed luminance. Chroma was smoothed (σ = 2 px) and boosted ×2, and it fades out near white so saturated star cores stay neutral. The background was neutralised.
