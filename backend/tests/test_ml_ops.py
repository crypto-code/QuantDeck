"""ML ops: OOF stacking weights, purged OOF folds, versioned artifacts, promotion/rollback,
live prediction monitoring and auto-retrain decisions. Fully offline."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select

from app.config import settings
from app.ml import registry, versioning
from app.ml.ensemble_weights import fold_nnls_weights, shrink_and_cap
from app.models import Bar, JobRun, PredictionLog, TrainingJob
from app.utils import utcnow


@pytest.fixture()
def model_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "model_dir", tmp_path)
    registry.clear_cache()
    yield tmp_path
    registry.clear_cache()


def _ensemble(horizon: int, test_ic: float, ew_ic: float = 0.0) -> dict:
    return {
        "horizon": horizon,
        "selection": "oof_stacked",
        "weights": {"ridge": 0.5, "lightgbm": 0.5},
        "ensemble": {"val": {"ic": 0.05}, "test": {"ic": test_ic, "hit": 0.52}},
        "baselines": {"random_walk": {"ic": 0.0}, "equal_weight": {"ic": ew_ic}},
    }


def _make_version(name: str, horizon: int = 5, test_ic: float = 0.05) -> str:
    root = versioning.versions_dir() / name
    (root / "ridge" / f"h{horizon}").mkdir(parents=True)
    (root / "ridge" / f"h{horizon}" / "model.joblib").write_bytes(name.encode() * 10)
    (root / "ridge" / f"h{horizon}" / "meta.json").write_text(json.dumps({"arch": "ridge", "v": name}))
    (root / f"ensemble_h{horizon}.json").write_text(json.dumps({**_ensemble(horizon, test_ic), "version": name}))
    versioning.write_manifest(root, horizons=[horizon], metrics={})
    return name


# -- ensemble weights ---------------------------------------------------------

def test_shrink_and_cap_invariants():
    folds = [
        {"ridge": 0.9, "lightgbm": 0.07, "histgb": 0.03, "extratrees": 0.0},
        {"ridge": 0.6, "lightgbm": 0.3, "histgb": 0.1, "extratrees": 0.0},
    ]
    out = shrink_and_cap(folds, max_w=0.5, min_w=0.05)
    weights = out["weights"]
    assert sum(weights.values()) == pytest.approx(1.0, abs=1e-5)
    assert max(weights.values()) <= 0.5 + 1e-6
    assert min(weights.values()) >= 0.05 - 1e-6
    assert 0.0 < out["lambda"] <= 1.0
    # shrunk weights below min_w are dropped entirely
    assert all(out["shrunk_weights"][k] >= 0.05 for k in weights)
    assert all(k in weights for k, v in out["shrunk_weights"].items() if v >= 0.05)


def test_shrink_lambda_zero_when_folds_agree():
    fold = {"ridge": 0.4, "lightgbm": 0.35, "histgb": 0.25}
    out = shrink_and_cap([fold, dict(fold), dict(fold)])
    assert out["lambda"] == 0.0
    assert out["weights"] == pytest.approx(fold, abs=1e-6)


def test_shrink_cap_infeasible_and_single_model():
    out = shrink_and_cap([{"ridge": 1.0}, {"ridge": 1.0}])
    assert out["weights"] == {"ridge": 1.0}
    out = shrink_and_cap([{"a": 0.97, "b": 0.03}, {"a": 0.99, "b": 0.01}], max_w=0.5, min_w=0.05)
    # b falls below min_w after shrinkage-or-not; a alone cannot respect the cap -> equal over kept
    assert sum(out["weights"].values()) == pytest.approx(1.0)


def test_fold_nnls_weights_per_fold():
    rng = np.random.default_rng(0)
    y = rng.normal(size=200)
    folds = np.repeat([1, 2], 100)
    oof = {
        "good": (y + rng.normal(scale=0.1, size=200), y, folds),
        "noise": (rng.normal(size=200), y, folds),
    }
    weights = fold_nnls_weights(oof)
    assert len(weights) == 2
    for w in weights:
        assert sum(w.values()) == pytest.approx(1.0)
        assert w["good"] > 0.8


def test_select_ensemble_records_stacking():
    from app.ml.train import _select_ensemble

    rng = np.random.default_rng(3)
    n = 200
    y = rng.normal(size=n)
    preds = {"ridge": y + rng.normal(scale=0.5, size=n), "lightgbm": y + rng.normal(scale=0.7, size=n)}
    folds = np.repeat([1, 2], 150)
    yo = rng.normal(size=300)
    oof = {
        "ridge": (yo + rng.normal(scale=0.5, size=300), yo, folds),
        "lightgbm": (yo + rng.normal(scale=0.7, size=300), yo, folds),
    }
    result = _select_ensemble(preds, preds, y, y, oof_preds=oof)
    # Two similar models: stacking can't beat equal by the required margin -> equal is kept.
    assert result["selection"] == "equal"
    assert result["score_source"] == "oof+val"
    assert result["candidates"]["equal"]["score"]["n"] == 500
    stacking = result["stacking"]
    assert len(stacking["fold_weights"]) == 2 and stacking["lambda"] is not None
    assert stacking["selected"] is False
    assert result["baselines"]["random_walk"]["ic"] == 0.0
    assert "ic" in result["baselines"]["equal_weight"]


def test_select_ensemble_never_picks_single_model_on_noisy_val():
    """A lucky single model on a small validation slice must not displace the blend."""
    from app.ml.train import _select_ensemble

    rng = np.random.default_rng(5)
    n = 120
    y = rng.normal(size=n)
    preds = {
        "ridge": y + rng.normal(scale=0.3, size=n),  # looks great on val
        "lightgbm": rng.normal(size=n),
        "histgb": rng.normal(size=n),
    }
    result = _select_ensemble(preds, preds, y, y)
    assert not result["selection"].startswith("single:")
    assert len(result["weights"]) >= 2


def test_select_ensemble_weighted_blend_is_shrunk_toward_equal():
    from app.ml.train import ENSEMBLE_SHRINK_TO_EQUAL, _select_ensemble

    rng = np.random.default_rng(9)
    n = 400
    y = rng.normal(size=n)
    preds = {"ridge": y + rng.normal(scale=0.3, size=n), "lightgbm": rng.normal(size=n), "histgb": rng.normal(size=n)}
    folds = np.repeat([1, 2], 300)
    yo = rng.normal(size=600)
    oof = {
        "ridge": (yo + rng.normal(scale=0.3, size=600), yo, folds),
        "lightgbm": (rng.normal(size=600), yo, folds),
        "histgb": (rng.normal(size=600), yo, folds),
    }
    result = _select_ensemble(preds, preds, y, y, oof_preds=oof)
    assert result["selection"] not in ("equal",) and not result["selection"].startswith("single:")
    w = result["weights"]
    # Shrinkage keeps every member at a meaningful weight; ridge still leads.
    assert max(w, key=w.get) == "ridge"
    assert min(w.values()) >= ENSEMBLE_SHRINK_TO_EQUAL / 3 * 0.5 - 1e-6 or result["selection"] == "oof_stacked"
    sel = result["candidates"][result["selection"]]
    assert sel["score"]["ic"] - result["candidates"]["equal"]["score"]["ic"] >= 0.01


# -- purged OOF ---------------------------------------------------------------

def test_oof_purge_leaves_horizon_gap(monkeypatch):
    from app.ml import train
    from app.ml.dataset import Panel, SplitBounds

    horizon, window, total = 5, 10, 600
    rng = np.random.default_rng(1)
    days = list(pd.bdate_range("2020-01-01", periods=total).date)
    arrays = [rng.normal(size=(total, 3)).astype(np.float32) for _ in range(2)]
    targets = [rng.normal(size=total).astype(np.float32) for _ in range(2)]
    panel = Panel(
        symbols=["AAA", "BBB"], arrays=arrays, targets=targets, dates=[days, days],
        closes=[np.ones(total, dtype=np.float32)] * 2, feature_cols=["a", "b", "c"],
        splits=[SplitBounds(train_end=450, val_start=450, val_end=520, test_start=520, total=total)] * 2,
        window=window, horizon=horizon, mean=np.zeros(3, np.float32), std=np.ones(3, np.float32),
    )
    seen = []

    def fake_fit_predict(arch, train_set, val_set):
        seen.append(([t for _, t in train_set.pairs], [t for _, t in val_set.pairs]))
        return np.zeros(len(val_set.y))

    monkeypatch.setattr(train, "_oof_fit_predict", fake_fit_predict)

    def _train_ridge():  # name drives the arch lookup
        pass

    pred, actual, fold_ids = train._oof_preds(panel, _train_ridge, "absolute", k=3)
    assert len(seen) == 2
    assert len(pred) == len(actual) == len(fold_ids)
    assert set(np.unique(fold_ids)) == {1, 2}
    for train_t, val_t in seen:
        # last training target spans t..t+h; at least `horizon` purged rows before validation
        assert min(val_t) - (max(train_t) + horizon) > horizon


# -- versioning / registry ----------------------------------------------------

def test_manifest_checksum_mismatch_falls_back(model_dir):
    (model_dir / "ensemble_h5.json").write_text(json.dumps({**_ensemble(5, 0.01), "version": "flat"}))
    _make_version("20300101000000-aaaaaaa")
    versioning.promote("20300101000000-aaaaaaa")
    _make_version("20300102000000-bbbbbbb")
    versioning.promote("20300102000000-bbbbbbb")
    assert registry.artifact_root().name == "20300102000000-bbbbbbb"
    assert registry.ensemble_meta(5)["version"] == "20300102000000-bbbbbbb"

    # corrupt the current version -> previous is used
    (versioning.version_root("20300102000000-bbbbbbb") / "ridge" / "h5" / "model.joblib").write_bytes(b"tampered")
    registry.clear_cache()
    assert registry.active_version() == "20300101000000-aaaaaaa"
    assert any("checksum mismatch" in p for p in registry.root_problems())

    # corrupt the previous too -> legacy flat layout
    (versioning.version_root("20300101000000-aaaaaaa") / "ridge" / "h5" / "meta.json").write_text("{}")
    registry.clear_cache()
    assert registry.artifact_root() == model_dir
    assert registry.ensemble_meta(5)["version"] == "flat"


def test_rollback_round_trip(model_dir):
    (model_dir / "ensemble_h5.json").write_text(json.dumps(_ensemble(5, 0.01)))
    first = versioning.promote(_make_version("20300101000000-aaaaaaa"))
    assert first["previous"] == versioning.LEGACY
    versioning.promote(_make_version("20300102000000-bbbbbbb"))
    assert registry.active_version() == "20300102000000-bbbbbbb"

    result = registry.rollback()
    assert result["version"] == "20300101000000-aaaaaaa"
    assert result["previous"] == "20300102000000-bbbbbbb"
    assert registry.active_version() == "20300101000000-aaaaaaa"

    registry.rollback()  # toggles back
    assert registry.active_version() == "20300102000000-bbbbbbb"

    registry.rollback(versioning.LEGACY)
    assert registry.artifact_root() == model_dir

    with pytest.raises(ValueError):
        registry.rollback("does-not-exist")

    listing = registry.list_versions()
    assert listing["current"] == versioning.LEGACY
    assert {item["version"] for item in listing["items"]} == {"20300101000000-aaaaaaa", "20300102000000-bbbbbbb"}
    assert not list(model_dir.glob(".current.json.*"))  # temp files cleaned up by os.replace


def test_prune_keeps_newest_and_protected(model_dir):
    names = [_make_version(f"203001{d:02d}000000-{d:07d}") for d in range(1, 9)]
    versioning.promote(names[0])
    versioning.promote(names[1])  # current=names[1], previous=names[0]
    removed = versioning.prune(keep=5)
    remaining = {p.name for p in versioning.versions_dir().iterdir()}
    assert names[0] in remaining and names[1] in remaining
    assert set(names[-5:]) <= remaining
    assert set(removed) == set(names[2:3])


def test_promotion_gate_accept_reject():
    incumbent = {5: _ensemble(5, 0.05)}
    ok, reasons = versioning.promotion_gate({5: _ensemble(5, 0.046)}, incumbent)
    assert ok and not reasons
    ok, reasons = versioning.promotion_gate({5: _ensemble(5, 0.04)}, incumbent)
    assert not ok and "incumbent" in reasons[0]
    ok, reasons = versioning.promotion_gate({5: _ensemble(5, -0.01)}, {5: None})
    assert not ok and any("random walk" in r for r in reasons)
    ok, reasons = versioning.promotion_gate({5: _ensemble(5, 0.03, ew_ic=0.04)}, {5: None})
    assert not ok and any("equal-weight" in r for r in reasons)
    ok, _ = versioning.promotion_gate({5: _ensemble(5, 0.03)}, {5: None})
    assert ok


def test_finalize_version_promotes_and_carries_forward(model_dir):
    from app.ml.train import finalize_version

    # incumbent: legacy flat layout with h1 + h5
    for h, ic in ((1, 0.02), (5, 0.05)):
        (model_dir / f"ensemble_h{h}.json").write_text(json.dumps(_ensemble(h, ic)))
        (model_dir / "ridge" / f"h{h}").mkdir(parents=True)
        (model_dir / "ridge" / f"h{h}" / "model.joblib").write_bytes(b"legacy")

    run = versioning.versions_dir() / "20300103000000-ccccccc"
    (run / "ridge" / "h5").mkdir(parents=True)
    (run / "ridge" / "h5" / "model.joblib").write_bytes(b"new")
    trained = {5: _ensemble(5, 0.06)}
    (run / "ensemble_h5.json").write_text(json.dumps(trained[5]))
    profile = {"feature_cols": ["x"], "feature_quantiles": versioning.feature_quantiles(np.arange(100.0)[:, None], ["x"])}
    promotion = finalize_version(run, trained, config={"preset": "fast"}, feature_profile=profile)
    assert promotion["promoted"] and promotion["carried_forward"] == [1]
    assert (run / "ensemble_h1.json").exists() and (run / "ridge" / "h1" / "model.joblib").exists()
    manifest = versioning.read_manifest(run)
    assert manifest["horizons"] == [1, 5] and manifest["trained_horizons"] == [5]
    assert "x" in manifest["feature_quantiles"]
    assert "ridge/h5/model.joblib" in manifest["files"]
    assert versioning.read_current()["version"] == run.name
    assert versioning.verify(run.name)[0]

    worse = versioning.versions_dir() / "20300104000000-ddddddd"
    worse.mkdir(parents=True)
    (worse / "ensemble_h5.json").write_text(json.dumps(_ensemble(5, 0.03)))
    promotion = finalize_version(worse, {5: _ensemble(5, 0.03)})
    assert not promotion["promoted"] and promotion["reasons"]
    assert versioning.read_current()["version"] == run.name


def test_finalize_version_promotes_per_horizon(model_dir):
    """h1 improves, h5 regresses: h1 goes live, h5 keeps serving the incumbent's artifacts,
    a new horizon (h10) that fails with no incumbent is dropped."""
    from app.ml.train import finalize_version

    for h, ic in ((1, 0.02), (5, 0.05)):
        (model_dir / f"ensemble_h{h}.json").write_text(json.dumps(_ensemble(h, ic)))
        (model_dir / "ridge" / f"h{h}").mkdir(parents=True)
        (model_dir / "ridge" / f"h{h}" / "model.joblib").write_bytes(b"legacy")

    run = versioning.versions_dir() / "20300105000000-eeeeeee"
    trained = {1: _ensemble(1, 0.03), 5: _ensemble(5, 0.04), 10: _ensemble(10, -0.01)}
    for h, ens in trained.items():
        (run / "ridge" / f"h{h}").mkdir(parents=True)
        (run / "ridge" / f"h{h}" / "model.joblib").write_bytes(b"new")
        (run / f"ensemble_h{h}.json").write_text(json.dumps(ens))

    promotion = finalize_version(run, trained)
    assert promotion["promoted"] and promotion["partial"]
    assert promotion["promoted_horizons"] == [1] and promotion["rejected_horizons"] == [5, 10]
    assert promotion["horizons"]["1"]["promoted"] and "incumbent" in promotion["horizons"]["5"]["reasons"][0]
    assert promotion["carried_forward"] == [5]
    assert (run / "ridge" / "h1" / "model.joblib").read_bytes() == b"new"
    assert (run / "ridge" / "h5" / "model.joblib").read_bytes() == b"legacy"
    assert json.loads((run / "ensemble_h5.json").read_text())["ensemble"]["test"]["ic"] == 0.05
    assert not (run / "ensemble_h10.json").exists() and not (run / "ridge" / "h10").exists()
    manifest = versioning.read_manifest(run)
    assert manifest["horizons"] == [1, 5] and manifest["trained_horizons"] == [1, 5, 10]
    current = versioning.read_current()
    assert current["version"] == run.name and current["reason"].startswith("partial")
    assert versioning.verify(run.name)[0]


def test_psi_detects_shift():
    rng = np.random.default_rng(5)
    train = rng.normal(size=(5000, 1))
    spec = versioning.feature_quantiles(train, ["x"])["x"]
    same = versioning.psi(spec["edges"], spec["expected"], rng.normal(size=2000))
    shifted = versioning.psi(spec["edges"], spec["expected"], rng.normal(loc=1.0, size=2000))
    assert same < 0.05 and shifted > 0.25


# -- live monitoring ----------------------------------------------------------

def _payload(expected: float, as_of: str = "2030-01-02T20:00:00Z", version: str = "ensemble-v1") -> dict:
    return {
        "model_version": version,
        "expected_return": expected,
        "expected_price": 100.0 * (1 + expected),
        "quantiles": {"q10": expected - 0.05, "q50": expected, "q90": expected + 0.05},
        "as_of": as_of,
    }


async def test_prediction_log_upsert_and_realized_fill(session_factory):
    from app.ml import monitoring

    async with session_factory() as session:
        assert await monitoring.log_prediction(session, "AAA", 5, _payload(0.01))
        assert await monitoring.log_prediction(session, "AAA", 5, _payload(0.02))  # same day -> update
        assert not await monitoring.log_prediction(session, "AAA", 5, {**_payload(0.01), "model_version": "baseline"})
        assert await monitoring.log_prediction(session, "AAA", 1, _payload(0.01))
        rows = list((await session.execute(select(PredictionLog).order_by(PredictionLog.horizon))).scalars())
        assert len(rows) == 2
        h5 = rows[1]
        assert h5.as_of == "2030-01-02" and h5.expected_return == pytest.approx(0.02)
        assert h5.close_at_pred == pytest.approx(100.0)

        # bars: as_of day and 5 sessions after
        days = list(pd.bdate_range("2030-01-02", periods=7).date)
        for i, d in enumerate(days):
            session.add(Bar(symbol="AAA", timeframe="1d", ts=datetime.combine(d, datetime.min.time()), close=100.0 + i))
        await session.commit()

        filled = await monitoring.fill_realized(session, today=days[4])  # only 2-3 completed sessions
        assert filled == 1  # h1 only
        filled = await monitoring.fill_realized(session, today=days[-1] + timedelta(days=1))
        assert filled == 1
        await session.refresh(h5)
        assert h5.realized_return == pytest.approx(105.0 / 100.0 - 1)
        assert h5.realized_at is not None
        assert await monitoring.fill_realized(session, today=days[-1] + timedelta(days=1)) == 0


async def test_live_stats_and_monitoring_cycle(session_factory, model_dir):
    from app.ml import monitoring

    rng = np.random.default_rng(9)
    start = date(2030, 1, 1)
    async with session_factory() as session:
        for i in range(40):
            for j, sym in enumerate(("AAA", "BBB")):
                realized = float(rng.normal(scale=0.02))
                session.add(PredictionLog(
                    symbol=sym, horizon=5, as_of=(start + timedelta(days=i)).isoformat(),
                    model_version="ensemble-v1", expected_return=realized * 0.5 + float(rng.normal(scale=0.005)),
                    q10=-0.03, q90=0.03, close_at_pred=100.0, realized_return=realized,
                ))
        await session.commit()
        stats = await monitoring.live_stats(session, 5)
        assert stats["n"] == 80 and stats["rolling_ic"] > 0.5
        assert stats["ic_lower"] is not None and stats["ic_lower"] < stats["rolling_ic"]
        assert 0 < stats["coverage"] <= 1

        result = await monitoring.monitoring_cycle(session, horizons=(1, 5))
        assert result["horizons"]["5"]["source"] == "live"
        assert result["horizons"]["1"]["source"] == "insufficient"
        assert result["drift"] is None  # no manifest quantiles


async def test_monitoring_endpoint_uses_live_stats(client, session_factory, model_dir):
    (model_dir / "ensemble_h5.json").write_text(json.dumps({
        "ensemble": {"val": {"ic": 0.06}, "test": {"ic": 0.04, "hit": 0.53}},
        "slices": [{"from": "2030-01-01", "to": "2030-02-01", "ic": 0.05, "hit": 0.52, "n": 100}],
    }))
    async with session_factory() as session:
        for i in range(35):
            session.add(PredictionLog(
                symbol="AAA", horizon=5, as_of=(date(2030, 1, 1) + timedelta(days=i)).isoformat(),
                expected_return=0.001 * i, q10=-1, q90=1, realized_return=0.002 * i,
            ))
        await session.commit()
    body = (await client.get("/api/ml/monitoring")).json()
    by_h = {h["horizon"]: h for h in body["horizons"]}
    assert by_h[5]["source"] == "live" and by_h[5]["rolling_ic"] == pytest.approx(1.0)
    assert by_h[5]["n"] == 35 and by_h[5]["coverage"] == 1.0
    assert by_h[1]["status"] == "no_model"


async def test_versions_and_rollback_endpoints_offline_worker(client, model_dir, monkeypatch):
    monkeypatch.setattr(settings, "ml_worker_url", "http://127.0.0.1:9")
    versioning.promote(_make_version("20300101000000-aaaaaaa"))
    versioning.promote(_make_version("20300102000000-bbbbbbb"))
    body = (await client.get("/api/ml/versions")).json()
    assert body["current"] == "20300102000000-bbbbbbb" and body["worker_online"] is False
    r = await client.post("/api/ml/rollback", json={})
    assert r.status_code == 200 and r.json()["version"] == "20300101000000-aaaaaaa"
    r = await client.post("/api/ml/rollback", json={"version": "nope"})
    assert r.status_code == 400


# -- retrain decisions --------------------------------------------------------

def _check(breach: bool, psi: float | None = None, at: datetime | None = None) -> dict:
    return {
        "checked_at": (at or utcnow()).isoformat(),
        "psi": psi,
        "horizons": {"5": {"ic_breach": breach, "source": "live"}, "1": {"ic_breach": False}},
    }


def test_decide_retrain_rules():
    from app.ml.monitoring import decide_retrain

    now = utcnow()
    assert decide_retrain([_check(True), _check(True)], last_retrain_at=None, now=now)[0] is False
    trigger, reason = decide_retrain([_check(True)] * 3, last_retrain_at=None, now=now)
    assert trigger and "h5" in reason
    assert decide_retrain([_check(True), _check(False), _check(True)], last_retrain_at=None, now=now)[0] is False
    trigger, reason = decide_retrain([_check(False, psi=0.4)], last_retrain_at=None, now=now)
    assert trigger and "psi" in reason
    trigger, reason = decide_retrain([_check(False, psi=0.4)], last_retrain_at=now - timedelta(days=1), now=now)
    assert not trigger and reason.startswith("cooldown")
    trigger, _ = decide_retrain([_check(False, psi=0.4)], last_retrain_at=now - timedelta(days=4), now=now)
    assert trigger
    # breach streak from before the last retrain doesn't count
    old = now - timedelta(days=5)
    assert decide_retrain([_check(True, at=old)] * 3, last_retrain_at=now - timedelta(days=4), now=now)[0] is False


async def test_weekly_train_skips_recent_training(session_factory):
    from app.jobs.scheduler import weekly_train_decision

    now = utcnow()
    async with session_factory() as session:
        assert await weekly_train_decision(session, now=now) is None
        session.add(TrainingJob(status="done", finished_at=now - timedelta(days=2), created_at=now - timedelta(days=2)))
        await session.commit()
        assert (await weekly_train_decision(session, now=now)).startswith("skipped")
        assert await weekly_train_decision(session, now=now + timedelta(days=4)) is None


async def test_monitoring_check_triggers_then_cools_down(session_factory, monkeypatch):
    from app.jobs import scheduler
    from app.ml import monitoring

    queued = []

    async def fake_request():
        queued.append(1)
        return "queued"

    results = iter([_check(True), _check(True), _check(True), _check(False, psi=0.5)])

    async def fake_cycle(session, **kwargs):
        return next(results)

    monkeypatch.setattr(scheduler, "_request_training", fake_request)
    monkeypatch.setattr(monitoring, "monitoring_cycle", fake_cycle)
    async with session_factory() as session:
        decisions = []
        for i in range(4):
            out = await scheduler.run_monitoring_check(session, now=utcnow() + timedelta(seconds=i))
            decisions.append(out["decision"])
        assert [d["trigger"] for d in decisions] == [False, False, True, False]
        assert decisions[3]["reason"].startswith("cooldown")
        assert len(queued) == 1
        runs = list((await session.execute(select(JobRun.job, JobRun.status).where(JobRun.job == monitoring.RETRAIN_JOB))).all())
        assert [r.status for r in runs] == ["triggered", "cooldown"]
        checks = list((await session.execute(select(JobRun).where(JobRun.job == monitoring.CHECK_JOB))).scalars())
        assert len(checks) == 4


def test_finalize_version_refuses_non_comparable_universe(model_dir):
    """A small custom-universe experiment must not replace a full-universe model, even with a
    higher test IC (it was scored on different stocks)."""
    from app.ml.train import finalize_version

    full = [f"S{i:03d}" for i in range(100)]
    live = versioning.versions_dir() / "20300106000000-fffffff"
    (live / "ridge" / "h5").mkdir(parents=True)
    (live / "ridge" / "h5" / "model.joblib").write_bytes(b"live")
    (live / "ensemble_h5.json").write_text(json.dumps(_ensemble(5, 0.04)))
    versioning.write_manifest(live, universe_symbols=full, config={"preset": "standard"})
    versioning.promote(live.name)

    small = versioning.versions_dir() / "20300107000000-0000001"
    (small / "ridge" / "h5").mkdir(parents=True)
    (small / "ridge" / "h5" / "model.joblib").write_bytes(b"small")
    (small / "ensemble_h5.json").write_text(json.dumps(_ensemble(5, 0.09)))
    promotion = finalize_version(small, {5: _ensemble(5, 0.09)}, symbols=full[:10])
    assert not promotion["promoted"]
    assert any("not comparable" in r for r in promotion["reasons"])
    assert versioning.read_current()["version"] == live.name

    wide = versioning.versions_dir() / "20300108000000-0000002"
    (wide / "ridge" / "h5").mkdir(parents=True)
    (wide / "ridge" / "h5" / "model.joblib").write_bytes(b"wide")
    (wide / "ensemble_h5.json").write_text(json.dumps(_ensemble(5, 0.05)))
    promotion = finalize_version(wide, {5: _ensemble(5, 0.05)}, symbols=full[:95])
    assert promotion["promoted"]
    assert versioning.read_manifest(wide)["universe_symbols"] == sorted(full[:95])
