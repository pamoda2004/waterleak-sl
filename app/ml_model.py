"""ML priority model (proposal section 4.5, layer 3).

* A Random Forest is first trained on SYNTHETIC data (clearly labelled as synthetic - no real
  labelled dataset exists). The synthetic labels come from the rule-based score plus some noise.
* Every officer override is saved in the `feedback` table. Retraining adds those real
  examples (human-in-the-loop), each counted 5 times so they matter more than synthetic rows.
* The ML band is ADVISORY only: the rule-based score stays the official one (proposal 4.5).
"""
import random
from pathlib import Path

import joblib
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import train_test_split

from .priority import BANDS, SENSITIVE_SCORE, priority

MODEL_PATH = Path(__file__).resolve().parent.parent / "data" / "priority_model.joblib"
FEEDBACK_WEIGHT = 5
_model = None


def features(severity, road, sensitive, report_count, days_pending):
    return [severity, 1 if road == "main" else 0, SENSITIVE_SCORE.get(sensitive, 0), report_count, days_pending]


def synthetic_data(n=800, seed=42):
    """SYNTHETIC training rows. Label = rule band, with 10% of labels moved one band (noise)."""
    rnd = random.Random(seed)
    X, y = [], []
    for _ in range(n):
        sev = rnd.randint(0, 100)
        road = rnd.choice(["main", "side"])
        sens = rnd.choice(["none", "none", "school", "hospital"])
        count = rnd.randint(1, 8)
        days = round(rnd.uniform(0, 10), 1)
        band = priority(sev, road, sens, count, days)[1]
        if rnd.random() < 0.10:
            i = BANDS.index(band) + rnd.choice([-1, 1])
            band = BANDS[max(0, min(3, i))]
        X.append(features(sev, road, sens, count, days))
        y.append(band)
    return X, y


def train(feedback_rows=()):
    """Train on synthetic data + officer feedback. Returns a small report dict."""
    global _model
    X, y = synthetic_data()
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=1)
    for f in feedback_rows:
        sens = {100: "hospital", 80: "school"}.get(f["sensitive_score"], "none")
        row = features(f["severity"], "main" if f["road_main"] else "side", sens,
                       f["report_count"], f["days_pending"])
        X_train += [row] * FEEDBACK_WEIGHT
        y_train += [f["officer_band"]] * FEEDBACK_WEIGHT
    model = RandomForestClassifier(n_estimators=100, max_depth=6, random_state=1)
    model.fit(X_train, y_train)
    MODEL_PATH.parent.mkdir(exist_ok=True)
    joblib.dump(model, MODEL_PATH)
    _model = model
    return {"synthetic_rows": len(X), "feedback_rows": len(feedback_rows),
            "test_accuracy_on_synthetic": round(model.score(X_test, y_test), 3)}


def load():
    global _model
    if _model is None:
        if MODEL_PATH.exists():
            _model = joblib.load(MODEL_PATH)
        else:
            train()
    return _model


def predict_band(severity, road, sensitive, report_count, days_pending):
    return str(load().predict([features(severity, road, sensitive, report_count, days_pending)])[0])
