# Cigar Galaxy | M82

I integrated all 25 five-minute colour exposures (125 minutes). The header identifies a ZWO ASI294MC Pro at gain 120, offset 30, with an RGGB mosaic. The shared dark and bias frames belong to a different camera, so I did not use them.

- **Sensor correction:** I rejected isolated hot-pixel excursions separately on each CFA sub-plane before edge-aware demosaicing. An initial stack showed rays from the readout glow. Using the original, unregistered lights, I masked the galaxy and stars, combined the backgrounds in sensor coordinates, and isolated the narrow glow structure at the detector edges. I subtracted only that localized component in the final integration; a full-field empirical correction left an unwanted imprint around the galaxy. No external dark or flat was substituted.
- **Stacking:** The camera angle changes by roughly 180 degrees partway through. Star-matched affine transforms registered both orientations on the same native grid. I normalized stellar throughput and sky level, then combined with noise/seeing weights and pixelwise outlier rejection. The common-coverage crop is 3856 x 2756.
- **Colour:** I masked the galaxy while modelling the residual broad sky in each channel. Using the first frame's WCS, I matched measured stellar aperture fluxes to Gaia DR3 BP-RP. A solar-like neutral point gave RGB gains of 1.279, 1.000 and 1.658.
- **Finish:** The relatively broad stellar profiles put a limit on recoverable detail. I used an empirical PSF and damped iterative restoration in the galaxy region, then compressed the broad bright disk separately from the smaller-scale dust-lane contrast. The stretch leaves the fainter outer disk visible without turning the nucleus uniformly white.

Source: `akoniti/astrobench`, revision `a0dc1446a370423822169906909115cb4efc54cc`, CC BY 4.0. All galaxy structure and stellar profiles come from the raw frames.
