"""Star detection with SEP (Source Extractor as a library)."""
import numpy as np
import sep


def detect_stars(img: np.ndarray, max_stars: int = 300) -> np.ndarray:
    """Return (N, 2) float x,y positions of the brightest stars, sorted by flux descending."""
    data = np.ascontiguousarray(img, dtype=np.float64)
    bkg = sep.Background(data, bw=64, bh=64)
    data = data - bkg.back()
    objs = sep.extract(data, 5.0, err=bkg.globalrms, minarea=5)
    objs = objs[(objs["flag"] & sep.OBJ_TRUNC) == 0]
    objs = objs[np.argsort(-objs["flux"])][:max_stars]
    return np.column_stack([objs["x"], objs["y"]]).astype(float)
