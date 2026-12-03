# California Nebula (NGC 1499) – H / O / S narrowband, ATR585M + 80ED (400 mm, ~1.5"/px)

## Calibration
- Headers checked: all lights 180 s, gain 300, offset 20, sensor at 0 °C, which matches the shared library.
- Master dark: sigma-clipped mean of the twenty 180 s library darks. I subtracted it directly from the lights (the dark already contains the bias).
- Master flats for H and O: each flat had the master bias subtracted (the flats are 8–17 s and there are no matching flat-darks, but dark current at 0 °C over that time is negligible) and was then normalised by its median. The flats were combined with a sigma-clipped mean and the result normalised again.
- There is no S flat. The H and O flats are almost identical (the same dust donuts and the same vignetting), so I applied the **H flat to the S frames**.
- Isolated hot and cold pixels left after dark subtraction were replaced with the local 3×3 median.

## Frame selection and registration
- Five H frames from 01:11–01:55 (`0002`–`0006` without the "(1)" suffix) have header pointing 5° away from the rest. I rejected `0004` because it is saturated (the sky sits at 65 000 ADU). `0002` and `0003` registered with a 116° rotation and a 4700 px shift, meaning a different framing, so I rejected them. `0005` failed to register and `0006` was 300 px off, so I rejected those too. That leaves 20 H, 10 O and 10 S frames.
- Stars were detected with `sep`. Each frame was matched to one common reference frame (S/0000) using triangle matching with `astroalign`, refined to a full affine fit over hundreds of stars (median residual about 0.15–0.2 px), and resampled with Lanczos-4.

## Stacking
- Within each filter, every frame was normalised to that filter's best frame. A robust fit `frame = a·ref + plane` on 32×32-binned medians removes transparency (a) and gradient (plane) differences.
- Each frame was weighted by 1/noise² × FWHM_ref/FWHM, then combined with a kappa-sigma clip (3σ on the MAD) and a weighted mean.

## Post-processing (all in Python: numpy, opencv, sep)
- I cropped to the area where every channel has at least 60 % frame coverage, which removes only the stacking edges.
- Background: the nebula fills most of the field, so I used a conservative model. It is a plane for H and S and a 2nd-order surface for O, fitted to the darkest 15 % of star-masked tiles.
- Stars were separated by building a star mask from the starlet small-scale layers and filling the masked pixels by normalised convolution plus matched noise. The nebula and the stars were then processed separately.
- Nebula: multiscale (starlet) soft-threshold noise reduction. Luminance comes from Hα with an asinh stretch, mild multiscale local-contrast boost and a gentle S-curve.
- Colour: Hα drives red. The green channel is set from the local S/H ratio, so SII-rich regions turn orange and SII-poor regions stay deep red. A small constant blue gives the natural Hα/Hβ magenta-red. OIII is essentially absent in this target: at 10 × 180 s it is at noise level, so I kept it out of the nebula colour.
- Stars: a starlet-denoised star layer, stretched gently, with low saturation, recombined using a screen blend.

## Intermediates
Master flats and dark, a calibrated single sub, per-filter stacks, background models, the star mask, the starless image, palette trials (`combo_*`) and final previews and crops.
