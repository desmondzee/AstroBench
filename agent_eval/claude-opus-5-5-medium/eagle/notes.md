# Eagle Nebula (M16) – L, R, G, B, ATR585M + R200 (760 mm, ~0.79"/px)

## Calibration
- All lights 120 s, gain 300, offset 20, 0 °C, so I used the master **120 s dark** from the library (a sigma-clipped mean of 20 frames, bias included).
- There are no flats for this target. Vignetting was handled later by the background model.
- Isolated hot and cold pixels left after the dark were replaced by the local median.

## Registration and stacking
- I used `sep` for star detection and `astroalign` triangle matching, refined to an affine fit using about 450 stars (residual about 0.09 px). All filters were registered to one reference, G/0004, and resampled with Lanczos-4.
- Frames were rejected automatically when their star count was below 60 % of the filter median or their FWHM was above 1.4× the median. That removed 1 B, 1 G and 2 L frames.
- Each frame was normalised (scale and plane) to the filter's best frame, weighted by 1/noise² × FWHM ratio, and combined with a 3σ kappa-sigma clipped weighted mean.

## Post-processing
- I cropped to the area where every channel has at least 70 % coverage.
- Background and vignetting: a 2nd-order polynomial fitted to the darkest 20 % of star-masked 64 px tiles, done per channel.
- Colour calibration: aperture photometry of 400 unsaturated stars. R, G and B were scaled so the median star comes out white (G×1.15, B×1.50).
- The R, G and B PSFs were matched by blurring each channel to the widest FWHM, so stars don't get coloured rims.
- Star separation (a starlet-based star mask and normalised-convolution fill) splits the image into nebula and star layers.
- Nebula: starlet noise reduction. L is the luminance, with an asinh stretch and multiscale local contrast. The largest scales were compressed to 0.7 (mild HDR) so the bright core and the Pillars keep their detail.
- Colour: the RGB was given a linked stretch, then converted to Lab. Its lightness was replaced by the processed L, and its chroma was smoothed and boosted ×1.3. Blue was trimmed slightly (0.88) on the nebula layer, and the background was neutralised.
- Stars: a denoised star layer with its own gentle stretch and star colours from RGB, screen-blended back in.
