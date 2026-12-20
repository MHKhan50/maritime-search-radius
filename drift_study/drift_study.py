"""How large must a search area be? Drift prediction error for objects adrift at sea, from real drifter tracks.

A search and rescue plan starts from a last known position (LKP) and a guess of where the object has drifted since.
This study measures, on real ocean drifters, how far each simple guess is from the true position after 6 to 72
hours, how large a search radius must be to contain the object 50% or 90% of the time, and whether a radius set on
one sea and on past years still covers the object in another sea or a later year.

Data: NOAA Global Drifter Program, hourly quality-controlled interpolated positions and velocities (Elipot et al.
2016; dataset drifter_hourly_qc, served by the OSMC ERDDAP), downloaded at run time and not redistributed. Four sea
regions with frequent rescues and many drifters: central Mediterranean, Gulf of Mexico, Bay of Bengal, North Sea and
approaches. Each region has its own box.

Forecasts from a start time t0 (a drifter position, sampled every 24 hours along each track):
  lkp        the last known position (no drift)
  persist    LKP + velocity at t0 x T
  persist6   LKP + mean velocity over the 6 hours before t0 x T
  damped     LKP + v(t0) x tau x (1 - exp(-T/tau)), tau fitted per region on training years (velocity memory decays)
Horizons T: 6, 12, 24, 48, 72 h. Error: great-circle distance (km). Training years are all but the last; the last
year is the test year. 95% intervals from resampling drifters. Drogued and undrogued drifters (drogue lost: the
drifter rides higher, closer to a person or a raft) are reported separately.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import urllib.parse
import urllib.request

import numpy as np
import pandas as pd

SERVERS = (
    "https://osmc.noaa.gov/erddap/tabledap/drifter_hourly_qc.csv",
    "https://erddap.aoml.noaa.gov/gdp/erddap/tabledap/drifter_hourly_qc.csv",
)
REGIONS = {  # lat_min, lat_max, lon_min, lon_max
    "central_mediterranean": (31.0, 38.5, 10.0, 20.0),
    "gulf_of_mexico": (18.0, 30.5, -98.0, -81.0),
    "bay_of_bengal": (5.0, 22.0, 80.0, 95.0),
    "north_sea_approaches": (48.0, 62.0, -12.0, 9.0),
}
YEARS = (2018, 2019, 2020, 2021, 2022)
HORIZONS = (6, 12, 24, 48, 72)
METHODS = ("lkp", "persist", "persist6", "damped")
R_EARTH = 6371.0


def fetch(region: str, year: int, timeout=900) -> pd.DataFrame:
    la0, la1, lo0, lo1 = REGIONS[region]
    end = f"{year + 1}-01-01" if year < 2022 else "2022-10-31"
    q = (
        "ID,time,latitude,longitude,ve,vn,drogue_lost_date"
        f"&time>={year}-01-01T00:00:00Z&time<{end}T00:00:00Z"
        f"&latitude>={la0}&latitude<={la1}&longitude>={lo0}&longitude<={lo1}"
    )
    last = None
    for s in SERVERS:
        try:
            url = s + "?" + urllib.parse.quote(q, safe="=&,:-")
            with urllib.request.urlopen(url, timeout=timeout) as r:
                d = pd.read_csv(io.BytesIO(r.read()), skiprows=[1])  # second line holds units
            d["region"] = region
            return d
        except Exception as e:  # noqa: BLE001
            last = e
            print("  failed", s.split("/")[2], region, year, repr(e)[:160], flush=True)
    raise RuntimeError(f"no server answered for {region} {year}: {last!r}")


def get(out: str, regions=REGIONS, years=YEARS) -> pd.DataFrame:
    os.makedirs(out, exist_ok=True)
    frames = []
    for r in regions:
        for y in years:
            f = os.path.join(out, f"raw_{r}_{y}.csv.gz")
            if os.path.exists(f):
                frames.append(pd.read_csv(f))
                continue
            try:
                d = fetch(r, y)
                d.to_csv(f, index=False, compression="gzip")
                frames.append(d)
                print(r, y, d.shape, "drifters", d.ID.nunique(), flush=True)
            except Exception as e:  # noqa: BLE001
                print("skipped", r, y, repr(e)[:200], flush=True)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def tidy(d: pd.DataFrame) -> pd.DataFrame:
    d = d.copy()
    d["time"] = pd.to_datetime(d["time"], utc=True, errors="coerce")
    dl = pd.to_datetime(d["drogue_lost_date"], utc=True, errors="coerce")
    d["drogued"] = dl.isna() | (d["time"] < dl)
    for c in ("latitude", "longitude", "ve", "vn"):
        d[c] = pd.to_numeric(d[c], errors="coerce")
    d = d.dropna(subset=["time", "latitude", "longitude", "ve", "vn"])
    d = d[(d.ve.abs() < 5) & (d.vn.abs() < 5)]  # m/s; drop fill values
    return d.sort_values(["region", "ID", "time"]).reset_index(drop=True)


def gc_km(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp = p2 - p1
    dl = np.radians(lon2 - lon1)
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * R_EARTH * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


def move(lat, lon, ve, vn, seconds):
    """Flat-earth displacement, fine for up to a few hundred km."""
    dlat = vn * seconds / 1000 / R_EARTH
    dlon = ve * seconds / 1000 / (R_EARTH * np.cos(np.radians(lat)))
    return lat + np.degrees(dlat), lon + np.degrees(dlon)


def cases(d: pd.DataFrame, every_h: int = 24) -> pd.DataFrame:
    """One row per (drifter, start time, horizon) with the true later position, on an unbroken hourly track."""
    out = []
    for (reg, did), g in d.groupby(["region", "ID"], sort=False):
        g = g.set_index("time")
        t = g.index
        if len(t) < 80:
            continue
        idx = {ts: i for i, ts in enumerate(t)}
        lat, lon, ve, vn, dr = (g[c].to_numpy() for c in ("latitude", "longitude", "ve", "vn", "drogued"))
        for i in range(6, len(t), every_h):
            t0 = t[i]
            j6 = idx.get(t0 - pd.Timedelta(hours=6))
            if j6 is None:
                continue
            for h in HORIZONS:
                j = idx.get(t0 + pd.Timedelta(hours=h))
                if j is None:
                    continue
                out.append(
                    (
                        reg,
                        did,
                        t0,
                        t0.year,
                        h,
                        lat[i],
                        lon[i],
                        ve[i],
                        vn[i],
                        ve[j6 : i + 1].mean(),
                        vn[j6 : i + 1].mean(),
                        bool(dr[i]),
                        lat[j],
                        lon[j],
                    )
                )
    return pd.DataFrame(
        out,
        columns=[
            "region",
            "ID",
            "t0",
            "year",
            "h",
            "lat",
            "lon",
            "ve",
            "vn",
            "ve6",
            "vn6",
            "drogued",
            "lat_t",
            "lon_t",
        ],
    )


def predict(c: pd.DataFrame, method: str, tau_h=None):
    s = c.h.to_numpy() * 3600.0
    if method == "lkp":
        return c.lat.to_numpy(), c.lon.to_numpy()
    if method == "persist":
        return move(c.lat.to_numpy(), c.lon.to_numpy(), c.ve.to_numpy(), c.vn.to_numpy(), s)
    if method == "persist6":
        return move(c.lat.to_numpy(), c.lon.to_numpy(), c.ve6.to_numpy(), c.vn6.to_numpy(), s)
    if method == "damped":
        tau = (tau_h if np.isscalar(tau_h) else np.asarray(tau_h)) * 3600.0
        return move(c.lat.to_numpy(), c.lon.to_numpy(), c.ve.to_numpy(), c.vn.to_numpy(), tau * (1 - np.exp(-s / tau)))
    raise ValueError(method)


def err(c, method, tau_h=None):
    la, lo = predict(c, method, tau_h)
    return gc_km(la, lo, c.lat_t.to_numpy(), c.lon_t.to_numpy())


def fit_tau(train: pd.DataFrame, grid=(3, 6, 9, 12, 18, 24, 36, 48, 72, 120)):
    best = min(grid, key=lambda t: np.median(err(train, "damped", t)))
    return float(best)


def boot_q(e, ids, q, n=500, seed=0):
    ud, inv = np.unique(ids, return_inverse=True)
    rows = [np.flatnonzero(inv == k) for k in range(len(ud))]
    rng = np.random.default_rng(seed)
    v = []
    for _ in range(n):
        ix = np.concatenate([rows[k] for k in rng.integers(0, len(ud), len(ud))])
        v.append(np.quantile(e[ix], q))
    return [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))]


def run(d: pd.DataFrame, out: str, n_boot: int = 500) -> dict:
    os.makedirs(out, exist_ok=True)
    C = cases(tidy(d))
    test_year = int(C.year.max())
    res = {"test_year": test_year, "cases": int(len(C)) // len(HORIZONS), "regions": {}, "transfer": {}}
    tau = {}
    r90 = {}
    for reg, c in C.groupby("region"):
        tr, te = c[c.year < test_year], c[c.year == test_year]
        if len(tr) < 50 or len(te) < 50:
            continue
        tau[reg] = fit_tau(tr)
        R = {
            "drifters": int(c.ID.nunique()),
            "test_drifters": int(te.ID.nunique()),
            "tau_h": tau[reg],
            "share_undrogued": float(1 - te.drogued.mean()),
            "by_horizon": {},
        }
        for h in HORIZONS:
            th, trh = te[te.h == h], tr[tr.h == h]
            if len(th) < 20:
                continue
            H = {"n": int(len(th))}
            for m in METHODS:
                e = err(th, m, tau[reg])
                etr = err(trh, m, tau[reg])
                r50, r90_ = float(np.quantile(etr, 0.5)), float(np.quantile(etr, 0.9))
                H[m] = {
                    "median_km": float(np.median(e)),
                    "p90_km": float(np.quantile(e, 0.9)),
                    "median_ci95": boot_q(e, th.ID.to_numpy(), 0.5, n_boot),
                    "p90_ci95": boot_q(e, th.ID.to_numpy(), 0.9, n_boot),
                    "train_radius90_km": r90_,
                    "coverage_of_train_radius90": float((e <= r90_).mean()),
                    "coverage_of_train_radius50": float((e <= r50).mean()),
                }
                for dr in (True, False):
                    sub = th.drogued.to_numpy() == dr
                    if sub.sum() >= 20:
                        H[m]["median_km_" + ("drogued" if dr else "undrogued")] = float(np.median(e[sub]))
            R["by_horizon"][str(h)] = H
            r90.setdefault(h, {})[reg] = H["damped"]["train_radius90_km"]
        res["regions"][reg] = R
        print(
            reg,
            {
                h: round(R["by_horizon"][str(h)]["damped"]["median_km"], 1)
                for h in map(str, HORIZONS)
                if h in R["by_horizon"]
            },
            flush=True,
        )
    # transfer: a 90% radius set on one region's training years, applied to another region's test year
    for h in (24, 72):
        T = {}
        for src, rad in r90.get(h, {}).items():
            T[src] = {}
            for dst in r90[h]:
                te = C[(C.region == dst) & (C.year == test_year) & (C.h == h)]
                T[src][dst] = float((err(te, "damped", tau[dst]) <= rad).mean())
        res["transfer"][str(h)] = T
    with open(os.path.join(out, "summary.json"), "w") as fh:
        json.dump(res, fh, indent=1)
    return res


COL = {"lkp": "#9e9e9e", "persist": "#d62728", "persist6": "#f2c12e", "damped": "#1f5fbf"}
RCOL = {
    "central_mediterranean": "#1f5fbf",
    "gulf_of_mexico": "#d62728",
    "bay_of_bengal": "#7cc47c",
    "north_sea_approaches": "#f2c12e",
}


def figure(res: dict, path: str):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    regs = list(res["regions"])
    fig, ax = plt.subplots(1, 3, figsize=(16, 4.6))
    # 1: median error by method, pooled over regions (mean of regional medians)
    for m in METHODS:
        v = [
            np.mean(
                [
                    res["regions"][r]["by_horizon"][str(h)][m]["median_km"]
                    for r in regs
                    if str(h) in res["regions"][r]["by_horizon"]
                ]
            )
            for h in HORIZONS
        ]
        ax[0].plot(HORIZONS, v, "o-", color=COL[m], label=m)
    ax[0].set_xlabel("hours adrift")
    ax[0].set_ylabel("median error (km)")
    ax[0].legend(frameon=False, fontsize=8)
    ax[0].set_title("Median distance to the true position\n(mean over regions)", fontsize=10)
    # 2: 90% search radius by region (damped)
    for r in regs:
        bh = res["regions"][r]["by_horizon"]
        hs = [h for h in HORIZONS if str(h) in bh]
        ax[1].plot(
            hs,
            [bh[str(h)]["damped"]["p90_km"] for h in hs],
            "o-",
            color=RCOL.get(r, "#9e9e9e"),
            label=r.replace("_", " "),
        )
    ax[1].set_xlabel("hours adrift")
    ax[1].set_ylabel("radius containing 90% (km)")
    ax[1].legend(frameon=False, fontsize=8)
    ax[1].set_title(f"Search radius for 90% containment, damped drift\n(test year {res['test_year']})", fontsize=10)
    # 3: transfer matrix at 72 h
    T = res["transfer"].get("72") or res["transfer"].get("24") or {}
    if T:
        src = list(T)
        M = np.array([[T[s][d] for d in src] for s in src])
        from matplotlib.colors import BoundaryNorm, ListedColormap

        cmap = ListedColormap(["#d62728", "#f2c12e", "#7cc47c", "#1f5fbf"])
        norm = BoundaryNorm([0, 0.7, 0.85, 0.95, 1.0001], 4)
        im = ax[2].imshow(M, cmap=cmap, norm=norm)
        for i in range(len(src)):
            for j in range(len(src)):
                ax[2].text(j, i, f"{M[i, j]:.0%}", ha="center", va="center", fontsize=9, color="black")
        lab = [s.replace("_", "\n") for s in src]
        ax[2].set_xticks(range(len(src)), lab, fontsize=7)
        ax[2].set_yticks(range(len(src)), lab, fontsize=7)
        ax[2].set_xlabel("applied to (test year)")
        ax[2].set_ylabel("90% radius set on (training years)")
        ax[2].set_title("Share of drifters inside a borrowed 90% radius, 72 h", fontsize=10)
        fig.colorbar(im, ax=ax[2], ticks=[0, 0.7, 0.85, 0.95, 1], fraction=0.046)
    for a in ax[:2]:
        a.spines[["top", "right"]].set_visible(False)
        a.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=160)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="drift_study/results")
    ap.add_argument("--boot", type=int, default=500)
    a = ap.parse_args()
    d = get(a.out)
    if d.empty:
        raise SystemExit("No drifter data downloaded: check that Internet is on")
    res = run(d, a.out, a.boot)
    figure(res, os.path.join(a.out, "drift_search_radius.png"))
    print(json.dumps({k: v for k, v in res.items() if k != "regions"}, indent=1))


if __name__ == "__main__":
    main()
