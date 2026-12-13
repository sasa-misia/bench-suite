"""data.dataframe: a polars ETL pipeline (Parquet write/read, filter+group-by, join, sort)."""

from __future__ import annotations

from typing import Any

from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Metric, Outcome
from benchsuite.core.timing import PeakRss, StageTimes, repeat_stages, timed
from benchsuite.parameters.data import (
    DATA_SEED,
    DATAFRAME_CATEGORIES,
    DATAFRAME_FILTER_DISCOUNT,
    DATAFRAME_KEYS,
    DATAFRAME_MAX_DISCOUNT,
    DATAFRAME_MAX_QUANTITY,
    DATAFRAME_PRICE_LOGNORMAL,
    DATAFRAME_ROWS,
    DATAFRAME_RUNS,
    DATAFRAME_TIME_SPAN_S,
    RSS_SAMPLE_S,
)

BYTES_PER_MB = 1e6
MS_PER_S = 1000.0

# (stage key, title): order of the pipeline.
STAGES = (
    ("write_parquet", T("data.dataframe.metric.write_parquet")),
    ("read_parquet", T("data.dataframe.metric.read_parquet")),
    ("filter_groupby", T("data.dataframe.metric.filter_groupby")),
    ("join", T("data.dataframe.metric.join")),
    ("sort", T("data.dataframe.metric.sort")),
)


def make_tables(rows: int, keys: int, categories: int, seed: int) -> tuple[Any, Any]:
    """Deterministic fact table (orders-like) and dimension table (one row per key)."""
    import numpy as np  # noqa: PLC0415
    import polars as pl  # noqa: PLC0415

    rng = np.random.default_rng(seed)
    labels = np.array([f"cat_{i:03d}" for i in range(categories)])
    facts = pl.DataFrame(
        {
            "key": rng.integers(0, keys, rows, dtype=np.int64),
            "category": labels[rng.integers(0, categories, rows)],
            "quantity": rng.integers(1, DATAFRAME_MAX_QUANTITY, rows, dtype=np.int32),
            "price": rng.lognormal(*DATAFRAME_PRICE_LOGNORMAL, rows),
            "discount": rng.uniform(0, DATAFRAME_MAX_DISCOUNT, rows),
            "ts": rng.integers(0, DATAFRAME_TIME_SPAN_S, rows, dtype=np.int64),
        }
    ).with_columns(pl.col("category").cast(pl.Categorical))
    dim = pl.DataFrame(
        {
            "key": np.arange(keys, dtype=np.int64),
            "region": labels[rng.integers(0, categories, keys)],
            "score": rng.standard_normal(keys),
        }
    )
    return facts, dim


def _pass(facts: Any, dim: Any, parquet: str) -> StageTimes:
    import polars as pl  # noqa: PLC0415

    out: dict[str, float] = {}
    out["write_parquet"] = timed(lambda: facts.write_parquet(parquet))
    holder: dict[str, Any] = {}
    out["read_parquet"] = timed(lambda: holder.setdefault("df", pl.read_parquet(parquet)))
    df = holder["df"]
    revenue = pl.col("price") * pl.col("quantity") * (1 - pl.col("discount"))
    out["filter_groupby"] = timed(
        lambda: (
            df.filter(pl.col("discount") < DATAFRAME_FILTER_DISCOUNT)
            .group_by("category")
            .agg(
                revenue.sum().alias("revenue"),
                pl.col("quantity").mean().alias("avg_qty"),
                pl.col("key").n_unique().alias("customers"),
                pl.len().alias("orders"),
            )
        )
    )
    out["join"] = timed(
        lambda: (
            df.join(dim, on="key", how="inner")
            .group_by("region")
            .agg(revenue.sum(), pl.col("score").mean())
        )
    )
    out["sort"] = timed(lambda: df.sort(["category", "price"], descending=[False, True]))
    return out


def run(ctx: Context) -> Outcome:
    import polars as pl  # noqa: PLC0415

    rows, keys = ctx.param(DATAFRAME_ROWS), ctx.param(DATAFRAME_KEYS)
    facts, dim = make_tables(rows, keys, DATAFRAME_CATEGORIES, DATA_SEED)
    parquet = str(ctx.work_dir / "facts.parquet")
    with PeakRss(RSS_SAMPLE_S) as rss:
        stages = repeat_stages(ctx, lambda: _pass(facts, dim, parquet), ctx.param(DATAFRAME_RUNS))
    totals = [sum(stages[k][i] for k, _ in STAGES) for i in range(len(stages["sort"]))]
    metrics = [
        Metric.of("total", T("data.dataframe.metric.total"), "s", Better.LOWER, totals),
        *(Metric.of(key, title, "s", Better.LOWER, stages[key]) for key, title in STAGES),
        Metric.of(
            "peak_memory",
            T("data.dataframe.metric.peak_memory"),
            "MB",
            Better.INFO,
            rss.peak_delta_bytes / BYTES_PER_MB,
            note=T("data.dataframe.note.peak_memory", period_ms=RSS_SAMPLE_S * MS_PER_S),
        ),
        Metric.of(
            "throughput",
            T("data.dataframe.metric.throughput"),
            "rows/s",
            Better.HIGHER,
            [rows / t for t in totals],
        ),
    ]
    info = {
        "workload": {
            "rows": rows,
            "keys": keys,
            "categories": DATAFRAME_CATEGORIES,
            "seed": DATA_SEED,
        },
        "polars_version": pl.__version__,
        "threads": pl.thread_pool_size(),
        "parquet_mb": round((ctx.work_dir / "facts.parquet").stat().st_size / BYTES_PER_MB, 1),
    }
    return Outcome(metrics=metrics, info=info)
