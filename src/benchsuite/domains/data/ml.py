"""data.ml: scikit-learn training of gradient boosting and random forest on tabular data."""

from __future__ import annotations

import time
from typing import Any

from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Metric, Outcome
from benchsuite.parameters.data import (
    DATA_SEED,
    HGB_MAX_ITER,
    ML_FEATURES,
    ML_INFORMATIVE,
    ML_RUNS,
    ML_SAMPLES,
    ML_TEST_FRACTION,
    RF_MAX_DEPTH,
    RF_SAMPLE_FRACTION,
    RF_TREES,
)


def _dataset(samples: int) -> tuple[Any, Any, Any, Any]:
    from sklearn.datasets import make_classification  # noqa: PLC0415
    from sklearn.model_selection import train_test_split  # noqa: PLC0415

    x, y = make_classification(
        n_samples=samples,
        n_features=ML_FEATURES,
        n_informative=ML_INFORMATIVE,
        random_state=DATA_SEED,
    )
    parts: tuple[Any, Any, Any, Any] = tuple(
        train_test_split(x, y, test_size=ML_TEST_FRACTION, random_state=DATA_SEED)
    )
    return parts


def run(ctx: Context) -> Outcome:
    import sklearn  # noqa: PLC0415
    from sklearn.ensemble import (  # noqa: PLC0415
        HistGradientBoostingClassifier,
        RandomForestClassifier,
    )
    from threadpoolctl import threadpool_info  # noqa: PLC0415

    samples = ctx.param(ML_SAMPLES)
    runs = ctx.param(ML_RUNS)
    x_train, x_test, y_train, y_test = _dataset(samples)
    hgb = HistGradientBoostingClassifier(
        max_iter=HGB_MAX_ITER, early_stopping=False, random_state=DATA_SEED
    )
    rf = RandomForestClassifier(
        n_estimators=RF_TREES,
        max_depth=RF_MAX_DEPTH,
        max_samples=RF_SAMPLE_FRACTION,
        n_jobs=-1,
        random_state=DATA_SEED,
    )

    def fit_seconds(model: Any) -> float:
        start = time.perf_counter()
        model.fit(x_train, y_train)
        return time.perf_counter() - start

    def predict_rate(model: Any) -> float:
        start = time.perf_counter()
        model.predict(x_test)
        return len(x_test) / (time.perf_counter() - start)

    hgb_fit = ctx.repeat(lambda: fit_seconds(hgb), runs)
    hgb_pred = ctx.repeat(lambda: predict_rate(hgb), runs)
    hgb_acc = float(hgb.score(x_test, y_test))
    rf_fit = ctx.repeat(lambda: fit_seconds(rf), runs, warmup=0)  # each fit is ~10 s
    rf_pred = ctx.repeat(lambda: predict_rate(rf), runs)
    rf_acc = float(rf.score(x_test, y_test))
    metrics = [
        Metric.of("hgb_fit", T("data.ml.metric.hgb_fit"), "s", Better.LOWER, hgb_fit),
        Metric.of(
            "hgb_predict", T("data.ml.metric.hgb_predict"), "rows/s", Better.HIGHER, hgb_pred
        ),
        Metric.of("rf_fit", T("data.ml.metric.rf_fit"), "s", Better.LOWER, rf_fit),
        Metric.of("rf_predict", T("data.ml.metric.rf_predict"), "rows/s", Better.HIGHER, rf_pred),
    ]
    info = {
        "workload": {
            "samples": samples,
            "features": ML_FEATURES,
            "informative": ML_INFORMATIVE,
            "test_fraction": ML_TEST_FRACTION,
            "hgb_iterations": HGB_MAX_ITER,
            "rf_trees": RF_TREES,
            "rf_max_depth": RF_MAX_DEPTH,
            "rf_sample_fraction": RF_SAMPLE_FRACTION,
            "seed": DATA_SEED,
        },
        "train_rows": len(x_train),
        "test_rows": len(x_test),
        "hgb_accuracy": hgb_acc,
        "rf_accuracy": rf_acc,
        "sklearn_version": sklearn.__version__,
        "threadpools": [
            {k: p.get(k) for k in ("user_api", "internal_api", "num_threads")}
            for p in threadpool_info()
        ],
    }
    return Outcome(metrics=metrics, info=info)
