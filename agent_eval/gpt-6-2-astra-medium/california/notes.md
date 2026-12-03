# California Nebula | NGC 1499

This is an emission-line colour image, not broadband RGB. Hydrogen supplies most of the shape and fine structure. I mapped the hydrogen-dominated gas to rose and the relatively sulfur-rich ridges toward gold. The oxygen stack contained good stars but very little diffuse structure; pushing it to the brightness of hydrogen would mostly have amplified noise.

- **Integration:** 23 H-alpha, 10 [S II] and 10 [O III] lights at 180 s, or 129 minutes before weighting. Two additional H frames did not yield a reliable star match.
- **Calibration:** The ATR585M lights match the gain-300, offset-20, 180 s dark library. I used a clipped-mean master dark, without subtracting bias twice, and a long-dark defect map. I dark-corrected and individually normalized the flats: 20 H and six O flats passed the illumination check. One H flat was much too dim. There was no S flat, so I did not transfer another filter's dust pattern to S.
- **Registration and sky:** I matched stellar centroids, fitted affine transforms, and resampled each exposure to the H reference. Relative stellar flux, noise and image width determined normalization and weights; pixelwise outliers were rejected. The nebula fills most of the frame, so I used only a weak plane based on low-signal sky samples rather than a flexible background map.
- **Finish:** I estimated compact stellar light separately for the colour mix, so the line-ratio palette would not turn every star gold. I smoothed chroma more than luminance, applied damped restoration with a PSF measured from this field, and used an asinh stretch with local contrast on the broad filaments. The 3768 x 1964 output is a native-scale, common-coverage crop.

Source: `akoniti/astrobench`, revision `a0dc1446a370423822169906909115cb4efc54cc`, CC BY 4.0. All image signal is from the supplied exposures.
