# Pleiades | M45

The bright stars are well recorded, but the reflection nebulosity is faint against a strong sky gradient. I treated compact stars and extended dust at different spatial scales rather than sharpening the noise in the five-second exposures.

- **Integration:** L: 52 x 5 s and 2 x 30 s; R: 45 x 5 s; G: 56 x 5 s; B: 60 x 5 s. Total accepted exposure: 18 min 45 s. Frames that did not register reliably were left out.
- **Calibration:** Matching ATR585M bias and dark frames were available but no target flats. For five-second lights I used the master bias plus 5/30 of the bias-subtracted 30 s dark signal. For 30 s lights I subtracted the full master dark directly. A longer dark identified persistently bad pixels.
- **Registration and sky:** I registered on stars across all four filters, normalized by exposure and relative stellar flux, and combined with noise/seeing weights and outlier rejection. I fitted a broad cubic gradient to tile statistics, excluding the central cluster region from the fit so as not to fit away the Merope nebulosity.
- **Colour and detail:** A Gaia DR3 stellar BP-RP fit placed a solar-like star at neutral, giving RGB gains of 0.840, 1.000 and 1.246. L, scaled RGB intensity, and some additional blue-band signal form the displayed luminance. I estimated the extended signal around masked star cores, smoothed it at a scale supported by the short integration, and recombined the measured stellar profiles. I used a gentle asinh stretch, not deconvolution, for this target. The faintest haze is less certain than the bright reflection fans.

Final size: 3740 x 2044; only low-coverage stacking edges were trimmed. Source: `akoniti/astrobench`, revision `a0dc1446a370423822169906909115cb4efc54cc`, CC BY 4.0. The catalogue was used only for photometry and matching.
