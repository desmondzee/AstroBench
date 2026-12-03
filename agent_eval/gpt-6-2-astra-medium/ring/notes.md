# Ring Nebula | M57

This is a two-line colour image: H-alpha supplies red, and [O III] supplies most of green and blue. The red exterior and blue-green interior reflect different emission distributions in the two stacks. Stellar colours are consequently illustrative, not broadband photometry.

- **Calibration and integration:** 32 H and 30 O lights at 120 s, for 124 minutes before weighting. I used a clipped master of the matching 120 s ATR585M darks and the long-dark defect map. No target flats were supplied.
- **Registration:** I matched field stars to an oxygen reference, including frames taken on the opposite side of the mount flip. I normalized exposures by stellar throughput and background, downweighted noisy or broad-star frames, and rejected pixelwise outliers during combination.
- **Sky and colour:** I fitted a smooth background to each channel while protecting the nebula and its immediate surroundings. I retained most of the line-colour contrast in M57 but restrained saturation in the surrounding star field, where the two narrow filters are a poor measure of true stellar colour.
- **Finish:** I applied noise reduction and field-star-PSF restoration to luminance near the nebula. A two-part brightness curve lifts the weak outer shell while leaving substantial brightness separation inside the much brighter ring. M57 is small at this image scale; I kept the full usable 3696 x 2040 field. The detail previews are inspection crops, not the submitted framing.

Source: `akoniti/astrobench`, revision `a0dc1446a370423822169906909115cb4efc54cc`, CC BY 4.0.
