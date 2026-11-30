# ADR-017: Benchmark the RUL method on NASA C-MAPSS

Status: accepted
Date: 2026-11-30
Decision owner: project owner (asked for it after the mentor mentioned the NASA dataset)
Guide refs: section 5.6 (simulation realism: "calibrate against NASA C-MAPSS for RUL"), D8

## Context

Our motor models (ADR-010) are trained and scored on our own simulator. Their scores show that
the models learned the simulator. They do not show whether the method is any good. C-MAPSS
(NASA Ames, Saxena and Goebel 2008) is the standard public benchmark for remaining useful life:
run-to-failure histories of simulated turbofan engines, 21 sensors, 4 subsets (FD001 to FD004)
with 1 or 6 operating regimes and 1 or 2 fault modes, and an official test set with true RUL.

The data is a US government release marked for public access on data.gov, with a requested
citation and no license restriction stated. It is downloaded from NASA's mirror of the
Prognostics Data Repository.

## Options considered

| | Option | Pros | Cons |
|---|---|---|---|
| Best-quality | Replace the motor RUL model with a sequence model (LSTM/CNN) trained on C-MAPSS and adapt it to motors | Closest to recent papers | Engines are not motors (different sensors and physics), so the model can't serve our plant; adds PyTorch (ADR-010 rejected it) |
| **Balanced (chosen)** | An offline benchmark: run the *same recipe* as the motor models (window features + LightGBM) on C-MAPSS, score it on the official test set, publish the results next to published numbers | Gives one externally comparable number for our method; no new dependencies; the live system is unchanged | Shows the method works, not that our motor model is accurate on real motors |
| Simplest | Cite C-MAPSS in the docs only | No work | Nothing measured |

## Decision

`make benchmark-cmapss` (`ml/src/ml_training/cmapss.py`):
- Downloads the dataset once into `data/cmapss/` (gitignored). The download is checked against a
  pinned SHA-256 hash, and only the expected file names are extracted.
- Per subset: k-means finds the operating regimes from the 3 settings; each sensor is z-scored
  within its regime (fitted on training engines only); constant sensors are dropped.
- Features at each cycle: the last-5 mean, plus the 30-cycle mean, std and slope per sensor, plus
  the engine's age. The target is RUL capped at 125 cycles (the usual convention).
- The number of trees is chosen on held-out *training engines* (never rows of an engine that is
  also in training). The model is then refit on all training engines and scored **once** on the
  official test engines. Reported as the mean of 3 seeds, with the spread.
- Two baselines on the same features (linear regression, predict-the-mean) show how much the
  model adds.
- Results are committed in `ml/benchmarks/cmapss/` (README with tables, `results.json`).

## Results (2026-11-30)

RMSE in cycles, with the NASA score in brackets. Lower is better for both.

| | FD001 | FD002 | FD003 | FD004 |
|---|---|---|---|---|
| This project | 11.34 (195) | 12.89 (752) | 11.97 (256) | 14.08 (913) |
| Linear baseline | 16.86 | 16.59 | 17.48 | 20.26 |
| Li et al. 2018, CNN | 12.6 (273) | 22.4 (10412) | 12.6 (284) | 23.3 (12466) |
| Da Costa et al. 2019, LSTM + attention | 14.0 (320) | 17.7 (2102) | 12.7 (223) | 20.2 (3100) |

The published values come from Table 7 of the Serradilla et al. 2020 survey. The three seeds
differ by at most 0.8 RMSE.

## Why we chose this

- It answers the honest question ("is the method any good?") with a number others can check.
- It reuses the motor pipeline's approach and libraries, so it adds no new dependencies.
- Not the sequence-model option: engines are not motors, so it couldn't improve the live system.
  ADR-010's reasons against PyTorch still hold.

## Caveats (say these out loud)

- C-MAPSS is itself simulated, by NASA's engine model.
- The survey covers work up to 2019. Newer deep models report lower errors, so our result is
  "competitive with published results", not "state of the art".
- Most of the gain on FD002 and FD004 comes from per-regime normalisation, a known technique.
- Papers cap the truth differently (115 to 135). Against the uncapped truth our RMSE is
  12.7, 25.6, 13.7 and 26.3: young test engines can't be told apart from new ones.

## When to revisit

- When real motor run-to-failure data becomes available: benchmark on that instead.
- If the mentor wants a sequence model, add it here first, where it can be compared fairly.

## Consequences

- Good: one external, reproducible number for the RUL method; a talking point with evidence.
- Bad: about 20 s of CPU per run; needs internet the first time. It is not run in CI, because CI
  should not depend on a third-party download.
- Follow-up: the unit tests (`ml/tests/test_cmapss.py`) cover targets, regime normalisation,
  look-back-only features, scoring and the engine-level split, using tiny hand-made data.

## References

- NASA data.gov entry: https://data.nasa.gov/dataset/c-mapss-aircraft-engine-simulator-data
- Download (NASA PCoE mirror): https://phm-datasets.s3.amazonaws.com/NASA/6.+Turbofan+Engine+Degradation+Simulation+Data+Set.zip
- A. Saxena, K. Goebel, D. Simon, N. Eklund, "Damage Propagation Modeling for Aircraft Engine
  Run-to-Failure Simulation", PHM08 (scoring function).
- O. Serradilla, E. Zugasti, U. Zurutuza, "Deep learning models for predictive maintenance: a
  survey, comparison, challenges and prospect", arXiv:2010.03207, Table 7.
