from astrobench.data.headers import GroupSummary, dark_warnings, header_report, summarize_group


def _g(group, exptime, gain, offset, shape, temp=(0.0, 0.0), filters=frozenset()):
    return GroupSummary(group, 10, {float(exptime)}, {gain}, {offset}, temp, {shape}, set(filters))


def light(exptime, gain, offset, shape, temp=(0.0, 0.0)):
    return _g("eagle/lights/L", exptime, gain, offset, shape, temp, {"L"})


def dark(exptime, gain, offset, shape, temp=(0.0, 0.0)):
    return _g(f"calibration/darks/{exptime}s", exptime, gain, offset, shape, temp)


def test_summarize_group_collects_header_sets(make_fits, tmp_path):
    f1 = make_fits(tmp_path / "a.fits", seed=1)
    f2 = make_fits(tmp_path / "b.fits", seed=2, temp=-0.5)
    s = summarize_group("eagle/lights/L", [f1, f2])
    assert s.group == "eagle/lights/L"
    assert s.count == 2 and s.exptimes == {120.0} and s.gains == {300} and s.shapes == {(8, 12)}
    assert s.offsets == {20} and s.filters == {"L"} and s.temp_range == (-0.5, 0.0)


def test_summarize_group_reads_exposure_fallback_key(make_fits, tmp_path):
    f = make_fits(tmp_path / "a.fits", exptime=180.0, exposure_key="EXPOSURE")
    assert summarize_group("g", [f]).exptimes == {180.0}


def test_summarize_group_tolerates_missing_keys(tmp_path):
    import numpy as np
    from astropy.io import fits

    p = tmp_path / "bare.fits"
    fits.PrimaryHDU(np.zeros((4, 6), dtype=np.uint16)).writeto(p)
    s = summarize_group("g", [p])
    assert s.count == 1 and s.exptimes == set() and s.temp_range is None and s.shapes == {(4, 6)}


def test_dark_warnings_none_when_matching():
    assert dark_warnings(light(120, 300, 20, (8, 12)), [dark(120, 300, 20, (8, 12))]) == []


def test_dark_warnings_reports_missing_exposure_and_gain_mismatch():
    w = dark_warnings(light(5, 300, 20, (8, 12)), [dark(30, 300, 20, (8, 12))])
    assert any("no dark with exposure 5" in x for x in w)
    w = dark_warnings(light(120, 120, 20, (8, 12)), [dark(120, 300, 20, (8, 12))])
    assert any("gain" in x for x in w)


def test_dark_warnings_reports_offset_shape_and_temperature():
    w = dark_warnings(light(120, 300, 30, (4, 6), temp=(-10.0, -10.0)), [dark(120, 300, 20, (8, 12))])
    assert any("offset" in x for x in w)
    assert any("shape" in x for x in w)
    assert any("temperature" in x for x in w)


def test_header_report_lists_groups_and_warnings(make_fits, tmp_path):
    root = tmp_path / "ds"
    make_fits(root / "eagle/lights/L/a.fits", exptime=120.0)
    make_fits(root / "pleiades/lights/L/a.fits", exptime=5.0)
    make_fits(root / "calibration/darks/120s/d.fits", exptime=120.0)
    make_fits(root / "calibration/bias/b.fits", exptime=0.0001)
    (root / "manifest.json").write_text("[]")
    md = header_report(root)
    for group in ("eagle/lights/L", "pleiades/lights/L", "calibration/darks/120s", "calibration/bias"):
        assert f"`{group}`" in md
    assert "no dark with exposure 5" in md
    assert md.startswith("# ")
