# Maritime Search Radius

[![CI](https://github.com/MHKhan50/maritime-search-radius/actions/workflows/ci.yml/badge.svg)](https://github.com/MHKhan50/maritime-search-radius/actions/workflows/ci.yml)

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25137038.svg)](https://doi.org/10.5281/zenodo.25137038)

Research code for **civilian maritime search and rescue** (SAR): a real-data study of how large a search area must be
(results below), and a simulation of cooperative search. Abstract aerial and surface
agents search a 2D grid for drifting persons in the water under intermittent communication and limited energy. The
code does not connect to or control real vehicles or vessels.

**Research question:** how do communication reliability and energy limits change search coverage, discovery rate and
time to discovery, and which coordination policy holds up best?

## Results: how large must a search area be? (real drifter tracks)

**Question.** A rescue plan starts from a last known position (LKP) and a guess of where the person or boat has
drifted since. On real ocean drifters, how far is each simple guess from the true position after 6 to 72 hours, how
large must the search radius be to contain the object 90% of the time, and does a radius worked out for one sea hold
in another?

**Data.** NOAA Global Drifter Program, hourly quality-controlled positions and velocities (Elipot et al. 2016,
`drifter_hourly_qc`, OSMC ERDDAP), 2018 to October 2022, downloaded at run time and not redistributed. Regions:
central Mediterranean (30 drifters), Gulf of Mexico (80) and North Sea and approaches (225). The Bay of Bengal box
gave too few usable tracks and is not reported. 34,511 start points, one every 24 hours along each unbroken track.

**Method.** Forecasts from each start point: *lkp* (no drift), *persist* (velocity at the start, carried forward),
*persist6* (mean velocity over the previous 6 hours) and *damped* (velocity whose memory decays with time scale tau,
fitted per region on 2018-2021: North Sea 3 h, Mediterranean 24 h, Gulf of Mexico 48 h). Error is the great-circle
distance to the true position. 2022 is the test year; the 90% radius is the 90th percentile of test errors, and the
"training radius" the same quantile on 2018-2021. 95% intervals from resampling drifters. Code
`drift_study/drift_study.py`; notebook `notebooks/sar_drift_search_radius_cpu.ipynb`; numbers in
`drift_study/results/summary.json`.

![Median error by forecast, 90% radius by region, and borrowed radii](drift_study/results/drift_search_radius.png)

| Region (test drifters) | Median error at 24 h / 72 h, LKP | Same, damped drift | 90% radius at 24 h / 72 h, damped | Own training radius covers, 72 h |
|---|---|---|---|---|
| Central Mediterranean (5) | 12.9 / 33.3 km | 9.0 / 27.8 km | 18 / 54 km | 94% |
| Gulf of Mexico (35) | 22.0 / 56.5 km | 13.8 / 48.1 km | 31 / 126 km | 89% |
| North Sea and approaches (62) | 11.6 / 28.7 km | 10.8 / 28.0 km | 25 / 65 km | 86% |

**Findings.**

1. **Carrying the current velocity forward helps for hours, then hurts.** Persistence at least halves the error of the LKP at
   6 hours in the Mediterranean and the Gulf, but by 48-72 hours it is worse than assuming no drift at all (pooled
   median 52 km against 40 km at 72 h). In the North Sea, where tidal currents reverse every half day, it is already
   worse than the LKP at 12 hours.
2. **Letting velocity memory decay is the best of the four everywhere.** Damped drift has the lowest median error at
   every horizon in every region (in the Gulf at 6 hours it ties persistence, 2.06 against 2.04 km), but the gain over the LKP shrinks with time and in the North Sea (memory 3 hours) it
   is almost nil: there, beyond a few hours, the last known position is as good a centre as any of these.
3. **One radius does not fit all seas.** To contain 90% of drifters after 72 hours, the Gulf of Mexico needs a radius
   of 126 km against 54 km in the Mediterranean, about five times the search area. A radius set on Mediterranean or
   North Sea data contains only 61% and 58% of Gulf drifters at 72 hours; the Gulf radius contains 99-100% elsewhere,
   which wastes search effort.
4. **Radii from past years run slightly short.** A region's own 90% radius from 2018-2021 contained 83-94% of its 2022
   drifters across horizons, usually a little under the 90% intended.
5. **Drifters that lost their drogue, which ride higher like a raft or a person, drift further from the forecast:**
   at 72 hours in the Gulf, 50 km median error against 37 km for drogued drifters (damped forecast).

**Limits.** Drifters are not people or boats: wind acts on a person or a raft differently (leeway), and no wind data
are used. Undrogued drifters make up 80% of Gulf test cases but 10% in the Mediterranean, which explains part of the
regional difference. The Mediterranean test year has only 5 drifters, so its intervals are wide. The forecasts are
deliberately simple baselines; operational systems (for example SAROPS or OpenDrift) use ocean and wind models.

## What is in the code

| Module | Role |
|---|---|
| `searescue/environment.py` | Grid world, victim placement, agent movement and energy |
| `searescue/coordination.py` | Sweep (lawnmower) paths divided between the team members |
| `searescue/communication.py` | Message passing with delay and random packet loss; agents share the victims they have found |
| `searescue/metrics.py` | Discovery rate, energy remaining |
| `searescue/run_experiment.py` | One simulated mission |
| `searescue/evaluate.py` | Several seeds, summary statistics |

## Run

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m searescue.run_experiment                 # one mission
python -m searescue.evaluate --seeds 1 2 3 4 5 6 7 8 9 10 --communication 0.75
python -m pytest -q                               # 7 tests
```

## Simulator: current status

With the default settings (250 steps, communication reliability 0.75) the team finds all 5 victims in every one of 10
seeds (discovery rate 1.000, mean energy remaining 36.7). The default scenario is therefore too easy to separate
policies: a ceiling effect, not a result. The next step is a harder benchmark (larger grids, drift, fewer steps,
lower reliability) with a sweep over communication reliability and team size, step-to-discovery curves and
confidence intervals across seeds, as set out in `research/PAPER_OUTLINE.md`.

## How to cite

```bibtex
@software{hussain2026maritimesearch,
  author = {Hussain, Muzammal},
  title  = {{Maritime Search Radius: how large must a search area be? Drift forecast error from real ocean drifters}},
  year   = {2026},
  url    = {https://github.com/MHKhan50/maritime-search-radius}
}
```

## Licence

MIT. See `LICENSE`.

## Development

```bash
make install   # dependencies
make test      # unit tests
make lint      # ruff lint and format check
```

Every push runs lint and tests on Python 3.10 and 3.12 (GitHub Actions).

## Authors

**Muzammal Hussain**

Software engineer, data scientist and AI researcher based in Glasgow, United Kingdom (ORCID: [0009-0001-2570-5686](https://orcid.org/0009-0001-2570-5686)).
