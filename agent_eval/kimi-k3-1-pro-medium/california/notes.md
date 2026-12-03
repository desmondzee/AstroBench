# California Nebula (NGC 1499)

## Calibration and integration
- Used all available calibration frames from the matching ATR585M camera: a median master bias from 50 frames and a median 180 s master dark from 20 frames. The lights were dark-subtracted without a second bias subtraction because the dark already contains the bias pedestal.
- Built separate H and O master flats from 21 and 6 frames. Each flat was bias-subtracted, normalized, and median-combined; a handful of nonfinite/hot flat pixels were replaced by a local median. H and O lights were divided by their corresponding flat. No S flat exists, so no unrelated flat was borrowed for S.
- Registered with high-pass-filtered stellar asterisms and similarity transforms. The early three-frame H sequence has a genuinely different field orientation from the later sequence. The later orientation was used as the common reference to retain the maximum well-covered field.
- Used 23/25 H frames (69.0 min), 10/10 O frames (30.0 min), and 10/10 S frames (30.0 min). Two H frames failed reliable star matching and were excluded. Frames were sky-scaled and combined with iterative 4.0/3.5/3.0 sigma rejection followed by a mean.
- Aligned O and S to the common H/O field and cropped only low-coverage dither/rotation margins. Final stacked dimensions are 3766 x 2011 pixels.

## Colour and finishing
- Inspected HOO, SHO, and blended mappings. S was genuinely weak and the SHO version was dominated by green H, so the final uses the cleaner H/O data: R = H, G = 0.18 H + 0.82 O, B = 0.04 H + 0.96 O.
- Removed a robust second-degree two-dimensional sky model independently from each channel, using grid statistics with bright-source rejection.
- Normalized the narrowband channels on smoothed nebular signal, applied a linked-luminance midtone stretch, and used an anchored 0.45 gamma curve with a 0.04 background level. Saturation was 1.10.
- Applied mild noise suppression and restrained fine/medium-scale contrast enhancement. No external image, synthesized structure, or generative detail was used.
- `final.png` is a regular 16-bit RGB PNG at the cropped stack's full resolution.
