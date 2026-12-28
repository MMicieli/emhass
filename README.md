# Qualification evidence: Python 3.14 Docker runtime (EMHASS #1220), separate candidate

Prepared 2026-12-28 for review from another computer. Nothing here has been submitted upstream.
This candidate is independent of the Uvicorn candidate (its own evidence folder). It does not include or depend on it.

## The change
`.python-version`: `3.12` -> `3.14` (one line). The Dockerfile installs the interpreter named in that file (`uv python install`), so this makes Python 3.14 the default runtime of the image. `requires-python` and the supported range (3.12-3.14) are unchanged.

| Item | Where |
|---|---|
| Candidate staged on the fork (based on fork master) | MMicieli/emhass PR #141, branch `preflight/chore-1220-docker-python-314-a69fdea03844`, commit `a69fdea03844ed04666289c18780955d8c87c1b2` |
| Same change based on upstream master 24a0e522 (for the eventual upstream PR) | local branch `chore/1220-docker-python-3.14`, commit `e5c2641d` (see git bundle on H:) |
| Temporary evidence harness (never for upstream) | MMicieli/emhass PR #143, branch `preflight/evidence-1220-py314-crossversion-bf40d88ad933`; copy in `harness/` |
| Diff | `pr141/pr141_candidate.diff` |

## Results

### Persisted models (the upgrade path) - PASS
Seven models (six skforecast load-forecast models and one regressor) were fitted and saved with the **production path** (`debug=False`: signed pickle, HMAC key in the data folder), then the **whole data folder** was carried to another interpreter and loaded with `debug=False`, as an image upgrade keeps the persistent folder. One lockfile for all jobs, so the numerical and model libraries (numpy, pandas, scipy, scikit-learn, skforecast, cvxpy, highspy) were identical on both interpreters. The CI interpreters were CPython 3.12.16 and 3.14.4; the Docker image contains 3.14.10.

| Saved on | Loaded on | Result |
|---|---|---|
| 3.12 | 3.14 (the upgrade) | 9/9 pass, max abs prediction difference 1.4e-13 |
| 3.14 | 3.12 (a rollback) | 9/9 pass, difference 0 |
| 3.12 | 3.12 (control) | 9/9 pass, difference 0 |
| 3.14 | 3.14 (control) | 9/9 pass, difference 1.4e-13 |

Tolerance rtol=atol=1e-6. A control check confirms that a 0.1% perturbation would be detected. All differences are at or below 1.4e-13, about seven orders of magnitude inside the tolerance. They appeared in the two load jobs that ran on 3.14 (including 3.14 to 3.14) and not in the two that ran on 3.12. The cause was not isolated: the load jobs' runner CPU was not recorded (the two save jobs ran on different Xeon models, 6975P-C and 6973P-C), so this cannot be attributed to the interpreter rather than to hardware or BLAS dispatch. Raw data: `ci_run_evidence_52240742524/load-*`.

### Optimisation and forecasting equivalence - PASS
Day-ahead (48 rows) and naive-MPC (24 rows) plans from the same inputs, clock frozen, identical numerical libraries: shape and status identical, max abs difference 0.

**One package differs between the two environments: `quart` 0.22.0 on 3.12 and 0.23.1 on 3.14** (all other 92 packages identical). The project's own `uv.lock` selects `quart 0.22.0` for Python < 3.13 and `0.23.1` for >= 3.13, so moving the Docker runtime to 3.14 also moves the image's web framework (Quart). This is inferred from the lock markers and the harness environments' freeze files; the installed packages inside the images were not compared. Quart's behaviour under EMHASS was not measured separately: the full test suite passes on 3.13 and 3.14 with it, and the Docker start-up tests passed. (`compare_run_locally_from_ci_artifacts/`, see note below.)

### Performance - no measurable difference at this problem size
Median run time, 5 repeats, shared runner, one run: day-ahead 0.072 s (3.12) vs 0.071 s (3.14); MPC 0.035 s vs 0.041 s. Both problems are tiny (48 and 24 steps), so this says nothing about large installations.

### Memory - about 10% higher on 3.14
- Peak RSS of the harness process (7 model fits, 10 optimisations): 304.2 MB (3.12) vs 332.7 MB (3.14), +9.4%.
- Container idle memory (amd64, no network, after initialisation): 210.8 MiB (3.12) vs 232.8 MiB (3.14), +22 MiB, +10.4%; unchanged 30 s later (232.4 MiB).
Single run each on shared runners: indicative. The two measures agree. The container figure is confounded by the `quart` difference above, so it cannot be attributed to the interpreter alone. About 22 MiB matters on small devices such as a Raspberry Pi add-on and should be disclosed to maintainers.

### Docker image (amd64) - essentially the same size
`docker image inspect` size 385,554,245 B (3.12) vs 387,534,386 B (3.14): +1.98 MB, +0.51%. `docker save | gzip` 383,211,656 vs 385,220,791 B: +2.0 MB, +0.52%. **Both figures are compressed sizes**: `inspect` reports about the same number as the gzip of the saved image, while the largest layer is 928 MB uncompressed. The on-disk (uncompressed) size of the largest layer is 928 MB (3.12) vs 927 MB (3.14); a full uncompressed total was not captured. Start-up to /healthz answering (HTTP 503, the documented "no run yet" state): 6.1 s vs 6.4 s, one sample. Interpreters: CPython 3.12.16 and 3.14.10. ARM64 size and memory were not measured.

The "lock-diff" file in `docker-size/` compares the repository's `uv.lock` copied out of each image: the two copies are byte-identical to each other and to the CI lockfile, so it shows nothing about what was installed and **must not be read as evidence that the images hold the same packages**. They do not: see `quart` above.

### PyPI build - PASS
The same two commands as `upload-package-to-pypi.yaml` (`uv lock`, `uv build`), on 3.12 and 3.14: identical wheel name (`emhass-0.21.0-py3-none-any.whl`), every wheel member byte-identical, identical metadata. Nothing was published.

### CI on PR #141 - every non-macOS check passed
- AMD64 and ARM64 Docker builds: built, installed CPython 3.14.10 on both, passed runtime imports, offline start and non-root start.
- CodeCov (reads `.python-version`, ran on CPython 3.14.11): passed, 13,862 passed / 47 skipped in two pytest runs.
- Code Quality Scan (reads `.python-version`), CodeQL, OSV scans: passed.
- Python test matrix: Linux 3.12, 3.13, 3.14 each 13,862 passed / 47 skipped; Windows 3.12 and 3.14 each 13,699 / 210. Same counts on every version.
- Check CEC databases (reads `.python-version`; run manually with workflow_dispatch on the branch): passed.
- macOS jobs (2): cancelled before a runner was allocated (runner=NONE, 0 steps). NOT_RUN, an infrastructure cancellation, never counted as a pass. Not rerun. `gh pr checks` and the overall "Python test" run display these as failed.
- Not run by design: `scan-pr` (skipped), `CodeRabbit` (skipped); `osv-scanner` concluded neutral.

## Workflows that read `.python-version`
| Workflow | Trigger | Effect of 3.14 | Evidence |
|---|---|---|---|
| Dockerfile | image build | the new default runtime | Docker CI + this evidence |
| code-quality.yml | push, PR | ruff, Sourcery on 3.14 | passed |
| codecov.yaml | push, PR | full suite with coverage on 3.14 | passed |
| check-cec-databases.yaml | PR on database paths, push to master, manual | rebuilds and compares decoded tables | passed (manual run on the branch) |
| upload-package-to-pypi.yaml | release published, manual | wheel built on 3.14 | wheel byte-identical to the 3.12 build; not published |
| updatePVLibDB.yaml | monthly cron on the default branch, manual | rebuilds the pvlib databases, **commits and pushes** | reviewed, NOT RUN (it writes to the repository); it uses the same build script the check-cec run exercised |

Reviewed and **unaffected** (hard-coded or explicit versions, not read from `.python-version`): the Python test matrix (explicit 3.12, 3.13, 3.14, macOS and Windows), `upload-package-to-conda.yaml` (`python-version: "3.12"`), `.readthedocs.yaml` (`python: "3.12"`), `.devcontainer` (no Python pin), and `.vscode/launch.json` (a `.venv/lib/python3.12/...` path: affects local developers only). No documentation was found that states the Docker runtime is 3.12.

## Not covered, and one workflow defect
- The `compare` job of the evidence workflow failed, caused by my workflow: it read `runs/save-3.12/summary.json`, but the artifact unpacks one level deeper. The `load`, `save`, PyPI and Docker jobs were unaffected. The same compare script was then run locally on the unmodified CI artifacts (`compare_run_locally_from_ci_artifacts/`); the run's other jobs stayed green. The branch was not changed, so the CI record matches the files here.
- **Pickles written by older library versions: NOT tested. The independent reviewer rated this a blocker for upstream submission** (users upgrading the image will have such files). The persisted-model check used a fixed synthetic load history and the same locked libraries on both interpreters, so it isolates the interpreter change only. By code, a model saved by another skforecast version is not loaded silently: `MLForecaster.OTHER_VERSION_TEXT` logs "was saved with another version of skforecast and cannot be loaded ... Run forecast-model-fit to fit it again" (read from source at upstream master, not exercised here). This already applies to every image rebuild, since `uv lock` resolves the newest allowed libraries at build time.
- Models trained on real user data and other model families: not tested.
- ARM64 image size and memory; a real Home Assistant add-on; large optimisation problems.
- Image builds resolve the newest 3.14 patch at build time (`uv python install`), as they already do for 3.12: images are not byte-reproducible.
- Maintainer position: the last upstream word was "retain 3.12-3.14 for now" (2026-12-22); agreement to change the default Docker runtime has not been requested.
- The earlier (28 Nov) qualification recorded in the #1220 thread could not be recovered as raw evidence on GitHub or H:; this folder reproduces the persisted-model, equivalence and Docker checks.

## Integrity
`SHA256SUMS.txt` lists every other file (LF endings, no BOM, relative paths). Scanned for local paths, email addresses and token-shaped strings before archiving.

## Independent review (a separate model reviewer with fresh context, read-only)
Verdict: **APPROVED WITH CONDITIONS** as a separate upstream candidate; evidence package approved for archiving after README corrections (made above).
- Confirmed from raw files: scope (`.python-version` only, +1/-1, single-parent commit on upstream master 24a0e522), the persisted-model checks use the signed production path, the figures in this README match the raw artifacts, CI check states, the complete list of `.python-version` consumers.
- Findings corrected in this README: "identical libraries" was overstated (quart differs); the Docker lock comparison was vacuous; `docker image inspect` size is compressed; harness CPython 3.14.4 vs image 3.14.10; unaffected hard-coded versions now listed.
- Wheel-member comparison (PyPI): the reviewer did not re-diff it; the two `wheel-members-*.txt` files were compared byte for byte by the author (identical).

## Open before this can go upstream (operator decisions)
1. **Maintainer agreement (blocker).** The last upstream word was "retain 3.12-3.14 for now" (2026-12-22). Ask whether the default Docker runtime may move to 3.14, and disclose: the image's `quart` moves 0.22.0 -> 0.23.1; about +22 MiB idle memory (small devices); persisted models from older library versions need refitting (existing behaviour on any library bump).
2. **Older-library pickle check (blocker per the reviewer).** Either run a check that loads a model saved with older locked libraries (for example the previous release image's data folder) on the 3.14 image, or state plainly in the PR that it is untested.
3. Keep macOS NOT_RUN unless a runner becomes available; do not report it as passed.
4. Exclude the PR #143 harness and workflow, the `models/` folders and any `.key` file from the upstream PR (the harness copy here is for the record only).

## What is left out of this shared copy
The CI `models/` folders (a copy of each `save` run's data folder: repository fixture files, the fitted model pickles and that run's throwaway `data_signing.key`) are not included. The SHA-256 of every fitted pickle is recorded in `ci_run_evidence_52240742524/save-*/save-*/summary.json` (`models.<name>.pickle_sha256`); the workflow regenerates them. The full set is kept only on the machine that built this package.
