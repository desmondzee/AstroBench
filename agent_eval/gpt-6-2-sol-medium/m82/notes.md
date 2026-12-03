# M82 (Cigar Galaxy)

- Integrated all 25 × 300 s lights, for 125 minutes. The headers identify the ASI294MC Pro, RGGB Bayer pattern, gain 120, offset 30, 1×1 sampling, and a −8 °C set point. The shared mono darks and bias do not match this sensor; no matching bias, darks, or flats were supplied. I corrected isolated CFA defects against neighbors of the same phase and demosaiced to linear RGB with edge-aware interpolation.
- I matched stellar centroids across a meridian flip and drift, resampled onto one native-resolution grid, and integrated by transparency- and quality-weighted clipped mean. The well-supported overlap is 3867 × 2731 pixels.
- I fitted the uneven background outside the galaxy, including a smooth residual correction to the broad gradient, and attenuated a narrow flare entering from the right. I used an ensemble of unsaturated field stars for RGB balance. Damped PSF restoration was confined to the high-signal disk, with bright foreground stellar cores protected. A multiscale stretch retains the outer light and warm central emission without flattening the dust lanes. Seeing and tracking limit how much fine structure can be recovered.

Raw data by [Liu Hao](https://starlightnights.netlify.app), distributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
