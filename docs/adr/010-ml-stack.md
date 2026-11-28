# ADR-010: scikit-learn + LightGBM + SHAP, versioned model files

Status: accepted
Date: 2026-11-29
Decision owner: project owner (delegated to Claude, ADR-008 working mode)
Guide ref: D8

## Context

M2 needs anomaly detection, fault classification, severity, remaining useful life (RUL) and a
health score, with explanations a maintenance engineer can read. Training data comes from the
simulator (labelled run-to-failure episodes). Inputs are windowed features (ADR-011), a few dozen
numbers per motor every 10 seconds, so the data is small and tabular.

Concepts:
- **Isolation Forest** finds anomalies by how easily a point can be isolated by random splits;
  odd points need few splits. It trains on healthy data only, so it also flags faults it has never seen.
- **Gradient boosting** (LightGBM) builds many small decision trees, each fixing the previous ones'
  errors. It is usually the most accurate method for tabular data and trains in seconds.
- **SHAP** explains one prediction by how much each feature pushed it up or down, e.g.
  "vibration_rms +0.41, temperature_slope +0.12", which becomes the human-readable explanation.
- A **model registry** records which model version is deployed and how it was trained.

## Options considered

| Label | Option | Pros | Cons |
|---|---|---|---|
| Best-quality | scikit-learn + LightGBM, PyTorch sequence model (LSTM/TCN) for RUL, MLflow tracking server and registry, ONNX serving | State of the art for RUL on long sequences; full experiment history and UI | PyTorch and MLflow add GBs of images and a server to run; sequence models need far more data than our simulator gives meaning to |
| **Balanced (chosen)** | **scikit-learn 1.9.1** (Isolation Forest, pipelines), **LightGBM 4.7.0** (fault class, severity, RUL), **SHAP 0.54.1** (explanations); models saved as versioned files with a JSON model card | Accurate on tabular data; trains in seconds on a laptop; explanations built in; one small dependency set | No experiment-tracking UI; sequence effects only through window features (slopes) |
| Simplest | Fixed thresholds (ISO 10816 vibration zones, temperature limits) | Transparent, no training | Can't classify faults or estimate RUL; that's the point of the brief |

Licenses: scikit-learn BSD-3-Clause, LightGBM MIT, SHAP MIT. All three verified to install and
run on Python 3.14 on 2026-11-29 (LightGBM ships a Python-version-independent wheel).

## Decision

- Anomaly: Isolation Forest trained on healthy windows; score scaled to 0–1.
- Fault class (none, bearing_wear, overheating, imbalance, electrical): LightGBM classifier.
- Severity (0–1 effect level of the fault): LightGBM regressor, mapped to low/medium/high.
- RUL (hours until the fault reaches full severity): LightGBM regressor, only when a fault is predicted.
- Health score (0–100): a documented formula combining anomaly and severity, not a learned model,
  so its meaning is stable.
- Explanation: top SHAP contributions of the fault classifier, as text.
- Models are saved to `ml/models/<version>/` with a `model_card.json`
  (training data seed and size, feature list, metrics on a held-out set, git commit). The ML service
  loads one version, named by configuration, and reports it in every prediction.
- Evaluation uses held-out **episodes** (split by episode, never by row), so windows of the same
  run never appear in both training and test data ("leakage").
- Rule fallback: ISO 10816 thresholds are also reported, so a reviewer can compare model vs rule.

## Amendment (2026-11-29): fault decision threshold

On the live stack a healthy motor's windows sometimes sat near a class boundary, so a ~50 % fault
guess flipped its status to "watch" for one window. A fault is now reported only when the
classifier's probability is at least 0.6 (`FAULT_DECISION_THRESHOLD`); below that the window is
reported as "none" with its probability. A deterministic rule decides; the model proposes.

## Why this (and not the alternatives)

- Not best-quality: sequence models and MLflow cost much more than they return on simulated data
  with clear signatures; ADR-008 keeps the prototype lean.
- Not simplest: thresholds cannot answer "which fault?" or "how long left?".

## When to revisit

- Real plant data arrives (noisier, longer histories): add MLflow tracking first (a day), then consider
  a sequence model for RUL if LightGBM's error is too high.
- More models or a team of data scientists: MLflow registry. Cost: a day; model files map directly.

## Consequences

- Good: fast training, explanations, small runtime.
- Bad: the models learn the simulator's physics; their accuracy on real motors is unknown. The model card says so.
- Follow-up: drift monitoring is out of scope for the prototype (ADR-008).

## References

- scikit-learn 1.9.1: https://pypi.org/project/scikit-learn/ · release highlights 1.8: https://scikit-learn.org/stable/auto_examples/release_highlights/plot_release_highlights_1_8_0.html
- LightGBM 4.7.0: https://pypi.org/project/lightgbm/
- SHAP 0.54.1: https://pypi.org/project/shap/
- MLflow 3.18.0: https://pypi.org/project/mlflow/
- ISO 10816 vibration severity zones (as used in the simulator, ADR-008 scope)
