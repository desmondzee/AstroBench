# Eagle Nebula (M16)

## Calibration and integration
- Used the shared ATR585M calibration library: median masters from 50 bias frames and 20 matching 120 s dark frames. Every light was dark-subtracted; no flats were available.
- Integrated every supplied frame: L 20 x 120 s (40 min), R 10 x 120 s (20 min), G 11 x 120 s (22 min), and B 20 x 120 s (40 min), for 122 min total.
- Registered each filter with high-pass stellar source matching and similarity transforms, then normalized sky levels and used iterative 4.0/3.5/3.0 sigma rejection with a clipped mean.
- Aligned R/G/B to L and cropped to the well-covered common stack area. The final dimensions are 3275 x 1924 pixels.

## Colour and finishing
- Removed robust second-degree two-dimensional sky models from L/R/G/B.
- Measured aperture fluxes from 1,025 isolated, unsaturated stars. Initial R/G/B white-balance gains were 0.8045/1.0000/1.5183. A restrained 0.95/1.02/0.85 colour trim avoided an excessively magenta emission-nebula rendering.
- Matched L to the RGB luminance and blended 68% L with 32% RGB luminance while retaining RGB chroma.
- Used a linked-luminance midtone stretch with a 0.04 sky level and 0.90 saturation, followed by mild denoising and multiscale local contrast. No highlight desaturation was applied to the extended nebula.
- `final.png` is a regular 16-bit RGB PNG at the cropped stack's full resolution. No external image or generative detail was used.
