from pathlib import Path

import numpy as np
import pytest
from astropy.io import fits


@pytest.fixture
def make_fits():
    """Write a tiny FITS file with the header keys our data code reads."""

    def _make(path: Path, exptime: float = 120.0, gain: int = 300, offset: int = 20,
              temp: float = 0.0, filt: str = "L", shape: tuple[int, int] = (8, 12), seed: int = 0,
              exposure_key: str = "EXPTIME") -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = np.random.default_rng(seed).integers(0, 65535, size=shape, dtype=np.uint16)
        hdu = fits.PrimaryHDU(data)
        hdu.header[exposure_key] = exptime
        hdu.header["GAIN"] = gain
        hdu.header["OFFSET"] = offset
        hdu.header["CCD-TEMP"] = temp
        hdu.header["FILTER"] = filt
        hdu.writeto(path, overwrite=True)
        return path

    return _make
