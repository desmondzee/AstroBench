# Pleiades (M45)

- Integrated 46/60 L, 40/50 R, 52/56 G, and 57/60 B frames for 255, 200, 260, and 285 s respectively. Most frames were 5 s, but the L headers identify two 30 s lights, one of which passed quality screening. I rejected exposures with very low relative throughput, unusually broad or elongated stars, or inadequate registration.
- The ATR585M lights match the gain-300, offset-20, 0 °C, 1×1 calibration library. There are no matched 5 s darks, so I used the 50-frame median bias for the 5 s data rather than scaling a longer dark. The retained 30 s luminance frame used the matched 20-frame master dark. No flats were supplied.
- I registered on stellar centroids and integrated each filter with transparency normalization and a weighted clipped mean. The common-coverage crop is 3715 × 2035 native pixels.
- I modeled the broad sky gradient from outside the central reflection nebulosity and used the unsaturated field stars to balance RGB. I combined separate luminance with RGB luminance, denoised faint diffuse structure at multiple scales, and stretched the stars separately so that the blue dust around Merope and the other bright stars could be lifted without blowing out the field. The diffuse dust is limited by the short integration; I did not try to force the faintest mottling into visible structure.

Raw data by [Liu Hao](https://starlightnights.netlify.app), distributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
