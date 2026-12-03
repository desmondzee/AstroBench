# Eagle Nebula (M16)

- Integrated 18/20 L, 10/10 R, 11/11 G, and 20/20 B exposures at 120 s each: 36, 20, 22, and 40 minutes. I discarded two L frames with failed or poorly supported registration and downweighted noisy or low-transparency frames.
- The ATR585M headers match the 120 s, 0 °C, gain-300, offset-20, 1×1 calibration group. I subtracted the 20-frame median dark and corrected persistent isolated bad pixels, without subtracting bias twice. No flats were supplied.
- The filters were pointed at slightly different parts of the field. I registered on stellar centroids, using a quadratic refinement where it improved held-out centroid errors, normalized transparency within each filter, and combined with a weighted clipped mean. The 3251 × 1907 crop retains the well-supported overlap at native sampling.
- I estimated gradients from quieter areas outside the bright nebula, balanced the RGB filters with an ensemble of unsaturated stars, and blended the separate L stack with RGB luminance. I stretched stellar cores separately and enhanced diffuse contrast at several scales to bring out the dark pillars and bright rims. The color comes from broadband RGB, not an assigned narrowband palette.

Raw data by [Liu Hao](https://starlightnights.netlify.app), distributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
