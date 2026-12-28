#!/usr/bin/env python3
"""Cross-interpreter evidence for the Python 3.14 Docker runtime upgrade (EMHASS #1220).

Evidence harness for a preflight branch. It is not part of the upstream change.

Modes (all use the repository's own entry points, on bundled local data, with the clock frozen):
  save     fit representative forecasting models, persist them with the production code path, record
           reference predictions, run day-ahead and MPC optimisations for timing and memory
  load     restore persisted models from another run, predict through the production load path, and
           compare with the reference predictions recorded when they were saved
  compare  compare the optimisation outputs of two ``save`` runs

Every outcome is a PASS or FAIL with the observed values in ``results.json``.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.metadata as md
import json
import logging
import os
import pathlib
import pickle
import platform
import shutil
import statistics
import sys
import tempfile
import time
import warnings

import numpy as np
import orjson
import pandas as pd
import time_machine

from emhass import utils
from emhass.command_line import (
    dayahead_forecast_optim,
    forecast_model_fit,
    forecast_model_predict,
    naive_mpc_optim,
    regressor_model_fit,
    regressor_model_predict,
    set_input_data_dict,
)

ROOT = pathlib.Path(__file__).resolve().parents[2]
FROZEN = pd.Timestamp("2026-12-01 12:00:00", tz="UTC").to_pydatetime()
SKLEARN_MODELS = [
    "LinearRegression",
    "ElasticNet",
    "KNeighborsRegressor",
    "RandomForestRegressor",
    "GradientBoostingRegressor",
    "MLPRegressor",
]
REGRESSOR = ("LassoRegression", "xver_heating_hours")
RTOL, ATOL = 1e-6, 1e-6  # numerical tolerance for predictions and optimisation outputs
OPTIM_REPEATS = 5
results: list[dict] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    results.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}", flush=True)


def peak_rss_mb() -> float | None:
    try:
        import resource

        kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(kb / 1024, 1) if sys.platform != "darwin" else round(kb / 1048576, 1)
    except ImportError:  # Windows: only for local smoke tests
        try:
            import psutil

            return round(psutil.Process().memory_info().peak_wset / 1048576, 1)
        except Exception:  # noqa: BLE001
            return None


def environment() -> dict:
    pkgs = ("numpy", "pandas", "scipy", "scikit-learn", "skforecast", "cvxpy", "highspy", "orjson")
    return {
        "python": sys.version.split()[0],
        "implementation": platform.python_implementation(),
        "machine": platform.machine(),
        "pickle_default_protocol": pickle.DEFAULT_PROTOCOL,
        **{p: md.version(p) for p in pkgs},
    }


def make_conf(work: pathlib.Path) -> dict:
    data = work / "data"
    shutil.copytree(ROOT / "data", data, dirs_exist_ok=True)
    root = ROOT / "src" / "emhass"
    return {
        "data_path": data,
        "root_path": root,
        "config_path": ROOT / "config.json",
        "defaults_path": root / "data" / "config_defaults.json",
        "associations_path": root / "data" / "associations.csv",
    }


async def base_params(conf: dict, logger) -> dict:
    config = await utils.build_config(conf, logger, conf["defaults_path"])
    _, secrets = await utils.build_secrets(conf, logger, no_response=True)
    return await utils.build_params(conf, secrets, config, logger)


def synthetic_load() -> pd.DataFrame:
    """Fixed, seeded load history ending just before the frozen clock."""
    idx = pd.date_range(end="2026-12-01 11:30", periods=48 * 10, freq="30min")
    rng = np.random.default_rng(42)
    hours = idx.hour + idx.minute / 60
    base = 400 + 300 * np.sin((hours - 6) / 24 * 2 * np.pi) + 80 * (idx.dayofweek >= 5)
    values = np.clip(base + rng.normal(0, 25, len(idx)), 50, None)
    return utils.set_df_index_freq(
        pd.DataFrame({"sensor.power_load_no_var_loads": values}, index=idx)
    )


def fit_runtime(name: str) -> dict:
    return {
        "historic_days_to_retrieve": 20,
        "model_type": f"xver_{name}",
        "var_model": "sensor.power_load_no_var_loads",
        "sklearn_model": name,
        "num_lags": 48,
        "split_date_delta": "48h",
        "perform_backtest": False,
    }


async def prepared_input(conf, logger, name, action):
    """Input dict for a forecasting action, with the synthetic history in place."""
    params = await base_params(conf, logger)
    params["optim_conf"]["load_forecast_method"] = "skforecast"
    df = synthetic_load()
    with (conf["data_path"] / f"xver_{name}.pkl").open(
        "wb"
    ) as f:  # the fixture file the action reads
        pickle.dump((df, None, None, None), f)
    input_data_dict = await set_input_data_dict(
        conf,
        "profit",
        orjson.dumps(params).decode(),
        orjson.dumps(fit_runtime(name)).decode(),
        action,
        logger,
        get_data_from_file=True,
    )
    input_data_dict["df_input_data"] = df
    return input_data_dict


def regressor_runtime(model: str, model_type: str) -> dict:
    return {
        "csv_file": "heating_prediction.csv",
        "features": ["degreeday", "solar"],
        "target": "hour",
        "regression_model": model,
        "model_type": model_type,
        "timestamp": "timestamp",
        "date_features": ["month", "day_of_week"],
        "mlr_predict_entity_id": "sensor.predicted_hours_test",
        "mlr_predict_unit_of_measurement": "h",
        "mlr_predict_friendly_name": "Predicted hours",
        "new_values": [12.79, 4.766, 1, 2],
    }


async def regressor_input(conf, logger, action):
    params = await base_params(conf, logger)
    runtime = regressor_runtime(*REGRESSOR)
    params["passed_data"] = runtime
    return await set_input_data_dict(
        conf,
        "profit",
        orjson.dumps(params).decode(),
        orjson.dumps(runtime).decode(),
        action,
        logger,
        get_data_from_file=True,
    )


def sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def describe_shipped_pickles(conf: dict) -> dict:
    """Load the data pickles that ship in the image and describe what came out."""
    out = {}
    for name in ("long_train_data.pkl", "test_df_final.pkl"):
        path = conf["data_path"] / name
        with path.open("rb") as f:
            obj = pickle.load(f)  # noqa: S301 - the repository's own fixture files
        frames = [
            o for o in (obj if isinstance(obj, tuple) else (obj,)) if isinstance(o, pd.DataFrame)
        ]
        out[name] = {
            "sha256": sha256(path),
            "frames": [
                {"shape": list(f.shape), "columns": [str(c) for c in f.columns][:6]} for f in frames
            ],
        }
    return out


async def run_save(out: pathlib.Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    work = pathlib.Path(tempfile.mkdtemp(prefix="xver-"))
    conf = make_conf(work)
    logger, _ = utils.get_logger("xver", conf, save_to_file=False)
    summary: dict = {"environment": environment(), "models": {}, "timing": {}}
    models_dir = out / "models"
    models_dir.mkdir(exist_ok=True)
    reference: dict[str, list[float]] = {}

    with time_machine.travel(FROZEN, tick=False):
        for name in SKLEARN_MODELS:
            t0 = time.perf_counter()
            # debug=False is the production path: the model is saved signed and read back verified
            input_data_dict = await prepared_input(conf, logger, name, "forecast-model-fit")
            await forecast_model_fit(input_data_dict, logger, debug=False)
            fit_s = time.perf_counter() - t0
            pkl = conf["data_path"] / f"xver_{name}_mlf.pkl"
            input_data_dict = await prepared_input(conf, logger, name, "forecast-model-predict")
            pred = await forecast_model_predict(input_data_dict, logger, debug=False)
            if pred is None:
                record(
                    f"save: {name} fitted, persisted and predicted", False, "predict returned None"
                )
                continue
            reference[name] = [float(v) for v in pred.to_numpy()]
            summary["models"][name] = {
                "pickle_sha256": sha256(pkl),
                "pickle_bytes": pkl.stat().st_size,
                "fit_seconds": round(fit_s, 2),
                "predictions": len(pred),
            }
            record(
                f"save: {name} fitted, persisted and predicted",
                len(pred) > 0 and pred.notna().all(),
                f"{len(pred)} predictions, {pkl.stat().st_size} bytes",
            )
        # regressor model (persisted the same way, different class)
        input_data_dict = await regressor_input(conf, logger, "regressor-model-fit")
        await regressor_model_fit(input_data_dict, logger, debug=False)
        rpkl = conf["data_path"] / f"{REGRESSOR[1]}_mlr.pkl"
        input_data_dict = await regressor_input(conf, logger, "regressor-model-predict")
        rpred = await regressor_model_predict(input_data_dict, logger, debug=False)
        reference["regressor"] = [float(v) for v in np.atleast_1d(np.asarray(rpred, dtype=float))]
        summary["models"]["regressor"] = {
            "pickle_sha256": sha256(rpkl),
            "pickle_bytes": rpkl.stat().st_size,
        }
        record(
            "save: regressor model fitted, persisted and predicted",
            len(reference["regressor"]) > 0,
            f"{reference['regressor']}",
        )

        summary["shipped_pickles"] = describe_shipped_pickles(conf)
        record(
            "save: shipped data pickles load", True, json.dumps(summary["shipped_pickles"])[:160]
        )

        # optimisation: equivalence, timing and memory
        optim_actions = (
            ()
            if os.environ.get("XVER_MODELS_ONLY") == "1"
            else ("dayahead-optim", "naive-mpc-optim")
        )
        for action in optim_actions:
            durations: list[float] = []
            frame = None
            for _ in range(OPTIM_REPEATS):
                params = await base_params(conf, logger)
                params["optim_conf"].update({"set_use_pv": True, "set_use_battery": True})
                n = 48
                hours = np.arange(n) / 2
                runtime = {
                    "pv_power_forecast": [
                        float(max(0.0, 3000 * np.sin((h - 6) / 12 * np.pi))) for h in hours
                    ],
                    "load_power_forecast": [
                        float(500 + 300 * np.sin((h - 6) / 24 * 2 * np.pi)) for h in hours
                    ],
                    "load_cost_forecast": [float(0.20 + 0.08 * (17 <= h < 21)) for h in hours],
                    "prod_price_forecast": [0.07] * n,
                }
                if action == "naive-mpc-optim":
                    runtime.update({"prediction_horizon": 24, "soc_init": 0.5, "soc_final": 0.5})
                params["passed_data"] = runtime
                t0 = time.perf_counter()
                input_data_dict = await set_input_data_dict(
                    conf,
                    "profit",
                    orjson.dumps(params).decode(),
                    orjson.dumps(runtime).decode(),
                    action,
                    logger,
                    get_data_from_file=True,
                )
                fn = dayahead_forecast_optim if action == "dayahead-optim" else naive_mpc_optim
                frame = await fn(input_data_dict, logger, debug=True)
                durations.append(time.perf_counter() - t0)
            assert frame is not None
            frame.to_csv(out / f"optim_{action}.csv", float_format="%.12g")
            summary["timing"][action] = {
                "first_run_s": round(durations[0], 3),
                "median_s": round(statistics.median(durations), 3),
                "min_s": round(min(durations), 3),
                "runs": [round(d, 3) for d in durations],
                "rows": len(frame),
                "status": sorted({str(s) for s in frame.get("optim_status", pd.Series(["?"]))}),
            }
            record(
                f"save: {action} produced a plan",
                len(frame) > 0 and frame.isna().sum().sum() == 0,
                f"{len(frame)} rows, status {summary['timing'][action]['status']}, "
                f"first {durations[0]:.2f}s, median {statistics.median(durations):.2f}s",
            )

    summary["peak_rss_mb"] = peak_rss_mb()
    # The whole data folder, as an image upgrade keeps it: models, signatures and the signing key.
    shutil.copytree(conf["data_path"], models_dir, dirs_exist_ok=True)
    (out / "reference_predictions.json").write_text(json.dumps(reference))
    (out / "summary.json").write_text(json.dumps(summary, indent=2))


async def run_load(models: pathlib.Path, reference_file: pathlib.Path, out: pathlib.Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    reference = json.loads(reference_file.read_text())
    saved = json.loads((reference_file.parent / "summary.json").read_text())
    work = pathlib.Path(tempfile.mkdtemp(prefix="xver-load-"))
    conf = make_conf(work)
    logger, _ = utils.get_logger("xver", conf, save_to_file=False)
    env = environment()
    differing = {
        k: (saved["environment"][k], env[k])
        for k in ("numpy", "pandas", "scikit-learn", "skforecast")
        if saved["environment"][k] != env[k]
    }
    record(
        "load: library versions are identical to the saving run",
        not differing,
        f"{differing or 'identical'}",
    )
    # Restore the saved data folder over a fresh one: models, signatures and signing key together.
    shutil.copytree(models, conf["data_path"], dirs_exist_ok=True)
    errors: list[str] = []

    class Capture(logging.Handler):
        def emit(self, rec):  # a failed restore is logged and returns None
            if rec.levelno >= logging.ERROR:
                errors.append(rec.getMessage()[:300])

    logger.addHandler(Capture())
    with time_machine.travel(FROZEN, tick=False):
        for name in SKLEARN_MODELS:
            input_data_dict = await prepared_input(conf, logger, name, "forecast-model-predict")
            errors.clear()
            try:
                pred = await forecast_model_predict(input_data_dict, logger, debug=False)
            except Exception as exc:  # noqa: BLE001 - a restore failure is the finding
                record(
                    f"load: {name} restored and predicted",
                    False,
                    f"{type(exc).__name__}: {exc}"[:200],
                )
                continue
            if pred is None:
                record(
                    f"load: {name} restored and predicted", False, f"returned None; {errors[:2]}"
                )
                continue
            got = np.asarray(pred.to_numpy(), dtype=float)
            want = np.asarray(reference[name], dtype=float)
            if name == SKLEARN_MODELS[0]:
                # Control: the tolerance must be tight enough to flag a 0.1% change in a prediction.
                record(
                    "load control: a 0.1% perturbation of the reference would be detected",
                    not np.allclose(got * 1.001, want, rtol=RTOL, atol=ATOL),
                    f"tolerance rtol={RTOL}, atol={ATOL}",
                )
            ok = got.shape == want.shape and np.allclose(got, want, rtol=RTOL, atol=ATOL)
            diff = float(np.max(np.abs(got - want))) if got.shape == want.shape else float("nan")
            record(
                f"load: {name} restored and predicts like the saving interpreter",
                bool(ok),
                f"max abs diff {diff:.3g} over {len(got)} predictions",
            )
        try:
            input_data_dict = await regressor_input(conf, logger, "regressor-model-predict")
            errors.clear()
            rpred = await regressor_model_predict(input_data_dict, logger, debug=False)
            if rpred is None or rpred is False:
                record(
                    "load: regressor model restored and predicted",
                    False,
                    f"returned {rpred}; {errors[:2]}",
                )
                (out / "summary.json").write_text(json.dumps({"environment": env}, indent=2))
                return
            got = np.atleast_1d(np.asarray(rpred, dtype=float))
            want = np.asarray(reference["regressor"], dtype=float)
            ok = got.shape == want.shape and np.allclose(got, want, rtol=RTOL, atol=ATOL)
            record(
                "load: regressor model restored and predicts like the saving interpreter",
                bool(ok),
                f"{got.tolist()} vs {want.tolist()}",
            )
        except Exception as exc:  # noqa: BLE001
            record(
                "load: regressor model restored and predicted",
                False,
                f"{type(exc).__name__}: {exc}"[:200],
            )
    (out / "summary.json").write_text(
        json.dumps({"environment": env, "saved_by": saved["environment"]}, indent=2)
    )


GUIDANCE = (
    "fit it again",
    "fit again",
    "forecast-model-fit",
    "regressor-model-fit",
    "refit",
    "re-fit",
)


async def run_classify(
    models: pathlib.Path, reference_file: pathlib.Path, out: pathlib.Path
) -> None:
    """Restore models saved elsewhere (possibly with older libraries) and classify what happens.

    Outcomes: LOADED_MATCH, LOADED_DIFFERENT (restored but predicts differently: unsafe unless the
    difference is explained), REFUSED_SAFELY (not loaded, error names a refit), REFUSED_NO_GUIDANCE,
    CRASHED (an exception escaped). Nothing here is a pass or fail; the workflow compares outcomes.
    """
    out.mkdir(parents=True, exist_ok=True)
    reference = json.loads(reference_file.read_text())
    saved = json.loads((reference_file.parent / "summary.json").read_text())
    conf = make_conf(pathlib.Path(tempfile.mkdtemp(prefix="xver-classify-")))
    logger, _ = utils.get_logger("xver", conf, save_to_file=False)
    shutil.copytree(models, conf["data_path"], dirs_exist_ok=True)
    errors: list[str] = []

    class Capture(logging.Handler):
        def emit(self, rec):
            if rec.levelno >= logging.ERROR:
                errors.append(rec.getMessage()[:300])

    logger.addHandler(Capture())
    outcomes: dict[str, dict] = {}
    predictions: dict[str, list[float]] = {}

    def judge(name: str, pred, caught) -> None:
        warned = sorted({w.category.__name__ for w in caught})
        if pred is None or pred is False:
            guided = any(g in e.lower() for e in errors for g in GUIDANCE)
            outcomes[name] = {
                "outcome": "REFUSED_SAFELY" if guided else "REFUSED_NO_GUIDANCE",
                "errors": errors[:2],
                "warnings": warned,
            }
            return
        got = np.atleast_1d(np.asarray(getattr(pred, "to_numpy", lambda: pred)(), dtype=float))
        want = np.asarray(reference[name], dtype=float)
        predictions[name] = [float(v) for v in got]
        if got.shape != want.shape:
            outcomes[name] = {
                "outcome": "LOADED_DIFFERENT",
                "detail": f"shape {got.shape} vs {want.shape}",
                "warnings": warned,
            }
            return
        diff = float(np.max(np.abs(got - want)))
        rel = diff / max(float(np.max(np.abs(want))), 1e-12)
        match = bool(np.allclose(got, want, rtol=RTOL, atol=ATOL))
        outcomes[name] = {
            "outcome": "LOADED_MATCH" if match else "LOADED_DIFFERENT",
            "max_abs_diff": diff,
            "max_rel_diff": rel,
            "warnings": warned,
        }

    with time_machine.travel(FROZEN, tick=False):
        for name in [*SKLEARN_MODELS, "regressor"]:
            errors.clear()
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                try:
                    if name == "regressor":
                        input_data_dict = await regressor_input(
                            conf, logger, "regressor-model-predict"
                        )
                        pred = await regressor_model_predict(input_data_dict, logger, debug=False)
                    else:
                        input_data_dict = await prepared_input(
                            conf, logger, name, "forecast-model-predict"
                        )
                        pred = await forecast_model_predict(input_data_dict, logger, debug=False)
                except Exception as exc:  # noqa: BLE001 - an escaping exception is the finding
                    outcomes[name] = {
                        "outcome": "CRASHED",
                        "detail": f"{type(exc).__name__}: {exc}"[:300],
                        "warnings": sorted({w.category.__name__ for w in caught}),
                    }
                    print(f"{name}: CRASHED {type(exc).__name__}", flush=True)
                    continue
            judge(name, pred, caught)
            print(
                f"{name}: {outcomes[name]['outcome']} {outcomes[name].get('max_abs_diff', '')} "
                f"{outcomes[name].get('warnings', '')}",
                flush=True,
            )
    (out / "outcomes.json").write_text(
        json.dumps(
            {
                "environment": environment(),
                "saved_by": saved["environment"],
                "outcomes": outcomes,
                "predictions": predictions,
            },
            indent=2,
        )
    )


def run_compare(a: pathlib.Path, b: pathlib.Path, out: pathlib.Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    sa = json.loads((a / "summary.json").read_text())
    sb = json.loads((b / "summary.json").read_text())
    differing = {
        k: (sa["environment"][k], sb["environment"][k])
        for k in ("numpy", "pandas", "scipy", "scikit-learn", "skforecast", "cvxpy", "highspy")
        if sa["environment"][k] != sb["environment"][k]
    }
    record("compare: library versions are identical", not differing, f"{differing or 'identical'}")
    for action in ("dayahead-optim", "naive-mpc-optim"):
        fa = pd.read_csv(a / f"optim_{action}.csv", index_col=0)
        fb = pd.read_csv(b / f"optim_{action}.csv", index_col=0)
        same_shape = fa.shape == fb.shape and list(fa.columns) == list(fb.columns)
        num = fa.select_dtypes("number").columns
        diff = (
            float(np.nanmax(np.abs(fa[num].to_numpy() - fb[num].to_numpy())))
            if same_shape
            else float("nan")
        )
        equal_status = same_shape and (
            fa.get("optim_status") is None or fa["optim_status"].equals(fb["optim_status"])
        )
        record(
            f"compare: {action} plans match between interpreters",
            bool(same_shape and equal_status and diff <= ATOL),
            f"shape {fa.shape} vs {fb.shape}, max abs diff {diff:.3g}",
        )
        ta, tb = sa["timing"][action], sb["timing"][action]
        print(
            f"timing {action}: A first {ta['first_run_s']}s median {ta['median_s']}s | B first {tb['first_run_s']}s median {tb['median_s']}s"
        )
    print(f"peak RSS MB: A {sa['peak_rss_mb']} | B {sb['peak_rss_mb']}")
    for name in sa["models"]:
        ma, mb = sa["models"][name], sb["models"][name]
        print(f"pickle bytes {name}: A {ma['pickle_bytes']} | B {mb['pickle_bytes']}")
    (out / "comparison.json").write_text(json.dumps({"a": sa, "b": sb}, indent=2))


def finish(out: pathlib.Path) -> int:
    failed = [r for r in results if r["result"] == "FAIL"]
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(
        json.dumps({"environment": environment(), "results": results}, indent=2)
    )
    print(f"{len(results) - len(failed)} passed, {len(failed)} failed")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as fh:
            fh.write(
                f"### {' '.join(sys.argv[1:2])} on Python {environment()['python']}: "
                f"{len(results) - len(failed)} passed, {len(failed)} failed\n\n"
            )
            fh.write("| result | check | detail |\n|---|---|---|\n")
            for r in results:
                fh.write(f"| {r['result']} | {r['check']} | {str(r['detail'])[:200]} |\n")
    return 1 if failed else 0


def main() -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("save")
    s.add_argument("--out", type=pathlib.Path, required=True)
    ld = sub.add_parser("load")
    ld.add_argument("--models", type=pathlib.Path, required=True)
    ld.add_argument("--reference", type=pathlib.Path, required=True)
    ld.add_argument("--out", type=pathlib.Path, required=True)
    cl = sub.add_parser("classify")
    cl.add_argument("--models", type=pathlib.Path, required=True)
    cl.add_argument("--reference", type=pathlib.Path, required=True)
    cl.add_argument("--out", type=pathlib.Path, required=True)
    c = sub.add_parser("compare")
    c.add_argument("a", type=pathlib.Path)
    c.add_argument("b", type=pathlib.Path)
    c.add_argument("--out", type=pathlib.Path, required=True)
    args = p.parse_args()
    if args.mode == "save":
        asyncio.run(run_save(args.out))
    elif args.mode == "load":
        asyncio.run(run_load(args.models, args.reference, args.out))
    elif args.mode == "classify":
        asyncio.run(run_classify(args.models, args.reference, args.out))
        return 0  # outcomes are findings, not pass/fail: the workflow's summary step judges them
    else:
        run_compare(args.a, args.b, args.out)
    return finish(args.out)


if __name__ == "__main__":
    sys.exit(main())
