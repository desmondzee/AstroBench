# Eagle Nebula | M16

I used broadband LRGB to preserve the contrast between the pink emission, dark pillars and central star cluster. The input pointings shift substantially between filter sequences; the framing follows their usable overlap, not an enlargement of the pillars.

- **Integration:** 20 L, 10 R, 11 G and 20 B frames at 120 s: 122 minutes total before weighting. I subtracted a clipped master of the matching ATR585M gain-300, offset-20 darks, used the long dark to locate bad pixels, and did not apply a flat from a different field.
- **Stacking:** I matched stellar centroids to one L frame and fitted an affine transformation for each exposure. Within each filter I normalized for background, exposure and measured stellar throughput. Inverse noise variance and stellar width downweighted poorer frames; a robust per-pixel rejection pass suppressed transients.
- **Colour:** I fitted a gentle sky surface while excluding the main bright nebula. I matched stars to Gaia DR3 through VizieR and fitted the measured aperture-flux ratios against BP-RP. A solar-like BP-RP of 0.82 served as the neutral point; the resulting relative RGB gains were 0.749, 1.000 and 0.962. The catalogue supplied colours and positions, not image pixels.
- **Finish:** I combined the L stack with scaled RGB intensity, modestly reduced the contribution of compact stars, and restored luminance with a field-star PSF. An asinh stretch and local contrast around the dust lanes keep the bright cluster and the surrounding gas readable together. Final size: 3272 x 1920 at the original pixel scale.

Source: `akoniti/astrobench`, revision `a0dc1446a370423822169906909115cb4efc54cc`, CC BY 4.0.
