# M82 (Cigar Galaxy)

## Calibration and integration
- The ASI294MC Pro OSC frames have no matching calibration frames. The mono-camera bias/dark library was deliberately not used. All 25 supplied 300 s frames were integrated (125 min).
- Registration used demosaiced grayscale only for transform estimation. The approximately 180-degree meridian-flipped subsequence was pre-rotated before residual matching; final rotation and nonzero-transform checks rejected ambiguous solutions.
- The similarity transform was applied independently to the four raw RGGB Bayer planes at half resolution. The planes were sky-scaled and stacked with iterative 4.0/3.5/3.0 sigma rejection. The resulting Bayer stack was demosaiced once, avoiding repeated full-colour interpolation.
- Cropped low-coverage meridian/dither edges and the narrow residual blue sensor/stack edge. Final dimensions are 3808 x 2768 pixels.

## Colour and finishing
- Removed third-degree two-dimensional sky models separately from R/G/B to accommodate the stronger uncorrected sky gradient.
- Measured 54 unsaturated field stars for white balance, giving R/G/B gains of 1.9940/1.0000/1.1276.
- Used a linked-luminance midtone stretch with a 0.025 sky level and 1.35 saturation, followed by mild denoising and fine/medium-scale contrast enhancement. Extended galaxy highlights were not desaturated.
- `final.png` is a regular 16-bit RGB PNG at the cropped stack's full resolution. No mismatched calibration, external image, or generative detail was used.
