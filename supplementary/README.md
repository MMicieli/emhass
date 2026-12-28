# Supplementary evidence: Python 3.14 Docker runtime (EMHASS #1220, PR #141)

Prepared 2026-12-28. Supplements the main package (`emhass_1220_python314_docker_qualification_20261228`, commit `987cc602` on branch `archive/1220-python314-docker-qualification`), which is unchanged. Nothing here has been submitted upstream. The candidate (one line, `.python-version` 3.12 -> 3.14, PR #141, commit `a69fdea0`) and the Uvicorn candidate stay separate.

## 1. Models saved with older libraries, restored on 3.12 (today) and 3.14 (candidate)

**Method.** Models are saved on Python 3.12.16 by an OLD environment, then the whole data folder (models, signatures, signing key) is restored by the CURRENT code and libraries under Python 3.12.16 (what a rebuilt 3.12 image does today) and Python 3.14.10 (the candidate; these are the interpreters the images contain). The old environment restoring its own models is the control: all 7 models are `LOADED_MATCH` in both scenarios, so the experiment is valid. Each model is classified, not merely passed or failed. Production path throughout (`debug=False`, signed pickle).

Two scenarios:
- **prev**: the previous release's actual code (EMHASS v0.20.0, commit `02717ec4`, 2026-12-06) with its libraries as of release day (skforecast 0.19.1, scikit-learn 1.9.1, numpy 2.5.5, pandas 3.1.2, scipy 1.18.1). Models saved by v0.20.0-era images are what existing users hold.
- **floor**: current code at its oldest supported libraries (numpy 2.0.2, pandas 2.3.3, scipy 1.15.3, scikit-learn 1.6.1, skforecast 0.28.0). `skforecast 0.28.0` itself requires `pandas>=2.3` and `scikit-learn>=1.6`, which are the effective floors.
- Current: numpy 2.5.5, pandas 3.1.2, scipy 1.18.1, scikit-learn 1.10.0, skforecast 0.28.0.

Two scenarios tried first were unusable and are not evidence: a 1 September cutoff cannot satisfy the project's own requirements (`skforecast>=0.28.0` was published 2026-12-17; `aiohttp>=3.14.5` on 2026-10-11), and `--resolution lowest-direct` lowers unpinned dependencies to unsupported versions (jinja2 2.0). Run 52245031223 (lock jobs failed; its Docker inventory jobs succeeded and are used in section 2) and run 52246471856 (lock failure) are kept only for the record.

**Result (run 52247006834).**

| Model | prev: today (3.12) | prev: candidate (3.14) | floor: today (3.12) | floor: candidate (3.14) |
|---|---|---|---|---|
| LinearRegression | refused, refit guidance | same | loaded, matches | same |
| ElasticNet | refused, refit guidance | same | loaded, matches | same |
| KNeighborsRegressor | refused, refit guidance | same | loaded, matches | same |
| MLPRegressor | refused, refit guidance | same | loaded, matches | same |
| RandomForestRegressor | **crashed (TypeError)** | same | **crashed (TypeError)** | same |
| GradientBoostingRegressor | **crashed (TypeError)** | same | refused, refit guidance | same |
| Regressor (MLRegressor) | loaded, matches | same | loaded, matches | same |

- **No Python 3.14-specific difference in any of the 14 model/scenario comparisons**: outcomes and error messages are identical on 3.12 and 3.14, and where models loaded, predictions are identical (difference 0).
- **No incorrect forecast was produced.** Every model that loaded reproduced its reference exactly (difference 0 on current libraries; at most 4.5e-13 for the control). Failures were refusals or crashes, never wrong numbers.
- **Safe refusal with guidance (existing behaviour, `MLForecaster.OTHER_VERSION_TEXT`):** for the previous release's models, `"... was saved with another version of skforecast and cannot be loaded (No module named 'skforecast.preprocessing.preprocessing'). Run forecast-model-fit to fit it again"`. Every skforecast model saved by v0.20.0-era images therefore needs a refit after upgrading, whatever the Python version.
- **Not safe in the sense asked: unguided crashes (existing, not caused by 3.14).** `RandomForestRegressor` (both scenarios) and `GradientBoostingRegressor` (prev) raise `TypeError: __cinit__() takes exactly 4 positional arguments (3 given)` out of `forecast_model_predict`, from scikit-learn's compiled tree class. The loader only catches `ImportError` and `AttributeError`, so the user sees a raw TypeError with no refit message. The behaviour is identical on 3.12 today. No production code was changed. A maintainer-side improvement (treat it as another-version model and give the refit message) belongs in a separate issue and is not part of this candidate.
- **Loaded with a version warning:** in the floor scenario five models (four forecaster models and the regressor) loaded despite scikit-learn 1.6.1 -> 1.10.0, emitting `InconsistentVersionWarning`; predictions matched exactly here, but scikit-learn does not guarantee pickles across versions, so "loaded with a warning" is not the same as "safe".
- **Limits:** seven models, one synthetic load history, one prediction window; AMD64 runners only; v0.20.0 and its December libraries are one sample of "older release"; a model that loads is not shown to be correct in general.

## 2. Packages actually installed inside the images (run 52245031223)
`importlib.metadata` inside each built image, not the copied lockfiles. Baseline = Python 3.12.16, candidate = Python 3.14.10.
- **AMD64:** 77 vs 77 Python packages; the only difference is `quart` 0.22.0 -> 0.23.1. Debian packages 119 vs 119, 0 differ. On disk: root filesystem 1190 vs 1193 MB (+3 MB, +0.25%), venv 867 vs 867 MB, Python install 104 vs 108 MB.
- **ARM64:** 77 vs 77 Python packages; only `quart` differs. Debian packages 118 vs 118, 0 differ. Root filesystem 983 vs 985 MB (+2 MB), venv 680 vs 680 MB.
- This measures what the main README could only infer and replaces the vacuous lockfile comparison. The +0.5% figure in the main README is compressed size; the uncompressed total is +0.25%.
- `quart` 0.23.1 requires Python >= 3.13 (0.22.0: >= 3.11). Its release notes list ASGI request and websocket handling changes with backpressure, merged request/websocket/app contexts ("could be a breaking change if the other contexts where used directly") and dropped support for Python < 3.13. EMHASS source does not use those contexts directly (searched `src/` at upstream master). The Gunicorn/Uvicorn lifecycle runs recorded for the other candidate passed all 32 checks with both versions (3.12 rows on 0.22.0, 3.13 and 3.14 rows on 0.23.1). A disclosure, not a demonstrated problem.

## 3. Independent review conditions (from the review of the main package)
| Condition | Status |
|---|---|
| Maintainer agreement before the PR | **Open: operator action.** Last upstream word: "retain 3.12-3.14 for now" (2026-12-22). No upstream contact was made. |
| Older-library pickle check | **Done (section 1).** No 3.14-specific difference. A pre-existing unguided-crash behaviour for some scikit-learn models is documented for the maintainers; it is not a 3.14 regression. |
| Correct README claims (identical libraries; vacuous lock comparison; compressed size) | Done in the main README; section 2 now measures the installed set. |
| CI 3.14.4 vs image 3.14.10 | The new runs use 3.12.16 and 3.14.10 exactly (the interpreters in the images). The earlier cross-version run used 3.14.4. |
| List unaffected hard-coded versions | Done in the main README. |
| macOS | NOT_RUN (no runner allocated); never counted as passed. |

## Evidence
- `oldlibs_run_52247006834/`: per-job outcomes (`classify-*/outcomes.json`), resolved libraries (`uvlock-*/key-versions.txt`, lockfiles), the saving runs' summaries, `verdict/verdicts.md|json`. The CI `models/` folders are omitted (each holds a throwaway signing key).
- `image_inventory_run_52245031223/`: inventories (JSON), Debian lists, disk sizes and the diff, both architectures.
- `harness/`: the temporary harness and workflow (fork branch `preflight/evidence-1220-oldlibs-8caa4fecf644`). Never for upstream.
- `SHA256SUMS.txt` (LF, no BOM). Scanned for local paths, email addresses and token-shaped strings.
