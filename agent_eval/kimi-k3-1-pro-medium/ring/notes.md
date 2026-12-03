# Ring Nebula (M57)

## Calibration and integration
- Used median masters from 50 bias frames and 20 matching 120 s dark frames from the shared ATR585M library. No flats were available.
- Integrated 31/32 H frames (62 min) and 30/30 O frames (60 min). One H frame failed reliable registration and was excluded.
- Similarity registration accounted for the approximately 180-degree field rotation between sessions. Frames were sky-normalized and combined with iterative 4.0/3.5/3.0 sigma rejection and a clipped mean. O was then aligned to H.
- Cropped low-coverage session/dither margins only. Final dimensions are 3724 x 2066 pixels.

## Colour and finishing
- Removed robust second-degree two-dimensional sky models from H and O.
- Used an HOO rendering with O reduced to 0.72 of its normalized intensity: R = H, G = 0.12 H + 0.88 x (0.72 O), B = 0.72 O. This retained more shell dynamic range than the initial brighter cyan mapping.
- Applied a linked-luminance midtone stretch with a 0.035 sky level, unit saturation, gentle denoising, highlight roll-off, and fine/medium-scale contrast enhancement.
- The central star and its wings are genuinely strong in the stack; no artificial dark hole or synthetic shell detail was introduced.
- `final.png` is a regular 16-bit RGB PNG at the cropped stack's full resolution. No external image or generative detail was used.
