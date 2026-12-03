# Pleiades (M45)

## Calibration and integration
- Used a median master bias from 50 matching ATR585M frames for the 5 s lights; no 5 s dark exists, and dark current over 5 s at 0 C is small. The two exceptional 30 s L frames were instead calibrated with the available 30 s dark and converted to counts per second before integration with the 5 s frames.
- L used all 60 frames: 58 x 5 s plus 2 x 30 s (350 s total). R used 42/50 frames (210 s), G 56/56 (280 s), and B 60/60 (300 s). Eight R frames with unreliable asterism matches were excluded.
- Registered with similarity transforms, normalized exposure and sky level, and stacked with iterative 4.0/3.5/3.0 sigma rejection and a clipped mean. R/G/B were then aligned to L.
- Cropped only low-coverage registration margins. Final dimensions are 3726 x 2034 pixels.

## Colour and finishing
- Removed second-degree two-dimensional sky models from all four channels.
- Used 308 isolated, unsaturated stars for aperture white balance. R/G/B gains were 0.8216/1.0000/1.4639. L was matched to RGB luminance and blended at 68% to improve the short-exposure colour stack without changing its hue.
- Used a linked-luminance stretch, anchored 0.55 gamma, and a 0.06 sky level to reveal the faint reflection nebulosity. Saturation was 1.30.
- Added restrained fine and 12-40 px local contrast, mild denoising, and highlight desaturation to reduce coloured rings around saturated bright stars. These operations only transform measured stack values.
- `final.png` is a regular 16-bit RGB PNG at the cropped stack's full resolution. No external image or generative detail was used.
