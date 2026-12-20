import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "drift_study"))
import drift_study as ds  # noqa: E402


def _tracks(seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for reg, (la0, la1, lo0, lo1) in list(ds.REGIONS.items())[:2]:
        for k in range(16):
            year = 2021 if k < 10 else 2022
            t = pd.date_range(f"{year}-03-01", periods=400, freq="h", tz="UTC")
            ve, vn = np.zeros(400), np.zeros(400)
            ve[0], vn[0] = rng.normal(0, 0.2, 2)
            for i in range(1, 400):  # red-noise velocity, memory about a day
                ve[i] = ve[i - 1] * 0.96 + rng.normal(0, 0.04)
                vn[i] = vn[i - 1] * 0.96 + rng.normal(0, 0.04)
            lat, lon = np.empty(400), np.empty(400)
            lat[0], lon[0] = (la0 + la1) / 2, (lo0 + lo1) / 2
            for i in range(1, 400):
                lat[i], lon[i] = ds.move(lat[i - 1], lon[i - 1], ve[i - 1], vn[i - 1], 3600.0)
            dl = t[200].isoformat() if k % 2 else None
            rows += [
                {
                    "ID": f"{reg}{k}",
                    "time": ti.isoformat(),
                    "latitude": a,
                    "longitude": b,
                    "ve": c,
                    "vn": d,
                    "drogue_lost_date": dl,
                    "region": reg,
                }
                for ti, a, b, c, d in zip(t, lat, lon, ve, vn)
            ]
    return pd.DataFrame(rows)


def test_run(tmp_path):
    res = ds.run(_tracks(), str(tmp_path), n_boot=20)
    assert res["test_year"] == 2022 and len(res["regions"]) == 2
    R = next(iter(res["regions"].values()))["by_horizon"]
    # with velocity memory, persistence beats standing still at short range, and errors grow with time
    assert R["6"]["persist"]["median_km"] < R["6"]["lkp"]["median_km"]
    assert R["72"]["damped"]["median_km"] > R["6"]["damped"]["median_km"]
    assert 0 <= R["24"]["damped"]["coverage_of_train_radius90"] <= 1
    assert res["transfer"]["72"]
    ds.figure(res, str(tmp_path / "f.png"))


def test_gc_km():
    assert abs(ds.gc_km(0, 0, 0, 1) - 111.19) < 0.1
