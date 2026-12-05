# Ring Nebula (M57) processing notes

Input data were 32 H-alpha and 30 O III mono frames, each 120 s. All frames were calibrated with the shared master bias and exposure-matched dark library; no flats were available. Each sequence was star-registered, cubic-warped and sigma-rejection averaged, then the H and O masters were aligned to one another.

The two emission-line masters were background-subtracted with smooth low-quantile additive models and combined as red = H, green = 0.22 H + 0.78 O, blue = O. This bicolour mapping gives the hydrogen-dominated outer shell a warm orange/red rim while the oxygen-rich interior remains cyan/blue. Linear highlights were softly compressed before the generalized hyperbolic stretch so the bright shell retained some colour separation rather than collapsing immediately to white.

Because no flats exist, the extreme field edges had residual illumination/registration artefacts. The final crop removes those defective edge strips; the nebula remains at the true scale of the wide stacked field. Processing used mild local contrast, luminance sharpening, noise-pedestal subtraction and masked noise reduction in the sky. A final display gamma of 0.78 was applied. No detail was imported, invented or generated; the central star and shell structure visible in the output are present in the stacked H/O data.
