# M82 (Cigar Galaxy) – one-shot colour (ZWO ASI294MC Pro, RGGB), ~2708 mm, 300 s subs

The header OBJECT field reads "M81", but the frames clearly show M82, the edge-on starburst galaxy.

## Calibration
- There are no darks, bias or flats for this camera; the shared library is for a different sensor.
- Hot pixels: I took the median of all 25 **unregistered** raw CFA frames, so stars average out because of dithering and the meridian flip, while fixed-pattern defects stay put. Comparing it with a same-colour 5×5 median gave a hot-pixel map. Those pixels were replaced in every sub by the mean of their same-colour neighbours before debayering.
- Debayering: OpenCV edge-aware (EA), RGGB.

## Registration and stacking
- Detection on the debayered luminance (about 90 stars per frame), `astroalign` triangle matching, then an affine refinement. That handled the 180° meridian flip partway through the session. Each RGB channel was resampled with Lanczos-4.
- Per-frame scale and plane normalisation, weights 1/noise² × FWHM ratio, and a 3σ kappa-sigma clipped weighted mean over all 25 frames.

## Artefact handling
- After the flip, 15 frames carry a faint fixed horizontal sensor streak near the left edge. With a majority of frames affected, sigma clipping can't remove it. I removed it with a row-profile correction confined to that strip, star-masked and computed in 50-column blocks.
- General horizontal banding from the missing calibration: I star- and galaxy-masked and filled the image, took a horizontal running median, and subtracted only its high-frequency (row-to-row) part, outside the galaxy.
- Vignetting from the missing flats: a 4th-order polynomial fitted to the masked sky and applied **multiplicatively**, as a synthetic flat. A 96 px DBE-style grid then removed the residual sky. A finer 32 px grid, blended in with a ramp, removed the left-edge amp glow.
- I cropped only to the region with at least 90 % frame coverage, plus a few columns of stacking-edge artefacts.

## Post-processing
- Colour: photometry of the field stars, scaled so the median star is white.
- Luminance is the mean of R, G and B. It got starlet noise reduction, then Richardson–Lucy deconvolution (Gaussian PSF σ = 2.5 px, 25 iterations) applied only where the galaxy has high SNR, through a smooth mask.
- An asinh stretch with the white point set above the galaxy core, then multiscale contrast with the largest scales compressed to 0.6 (HDR) so the dust lanes in the core stay visible.
- Colour: a linked RGB stretch taken into Lab, with lightness replaced. Chroma was smoothed (σ = 4 px), boosted ×2.2 and faded towards white highlights. Saturation was reduced in the faint background to suppress colour noise, and the background was neutralised. The reddish Hα-bright outer disk and the bluish starburst core both come straight from the data.
