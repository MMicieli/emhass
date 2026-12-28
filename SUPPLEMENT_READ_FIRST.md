# Read this with the main README

The main README in this folder was written before the older-library persisted-model check was done. In its "Open before this can go upstream" list, item 2 (older-library pickle check) is now **closed**: see `supplementary/README.md`.

Result in one line: models saved by older libraries behave identically on Python 3.12 (today) and Python 3.14 (candidate); no 3.14-specific difference and no incorrect forecast was found. A pre-existing, Python-independent issue was found: RandomForest/GradientBoosting models from an older library version crash with a raw `TypeError` instead of the refit message (documented there; no production code was changed).

The package inventories inside the images are also now measured (supplementary section 2): the only installed-package difference is `quart` 0.22.0 -> 0.23.1.

Still open: item 1, maintainer agreement (operator action; no upstream contact was made).
The files listed in the main `SHA256SUMS.txt` are unchanged; `supplementary/` has its own `SHA256SUMS.txt`.
