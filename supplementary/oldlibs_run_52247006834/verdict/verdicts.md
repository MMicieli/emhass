## prev
- old code and libs (saved and restored on 3.12, the control): `{'numpy': '2.5.5', 'pandas': '3.1.2', 'scipy': '1.18.1', 'scikit-learn': '1.9.1', 'skforecast': '0.19.1'}`
- current libs on 3.12: `{'numpy': '2.5.5', 'pandas': '3.1.2', 'scipy': '1.18.1', 'scikit-learn': '1.10.0', 'skforecast': '0.28.0'}`
- current libs on 3.14: `{'numpy': '2.5.5', 'pandas': '3.1.2', 'scipy': '1.18.1', 'scikit-learn': '1.10.0', 'skforecast': '0.28.0'}`

| model | control (old) | current, 3.12 (today) | current, 3.14 (candidate) | verdict |
|---|---|---|---|---|
| LinearRegression | LOADED_MATCH (1.1e-13) [Pandas4Warning] | REFUSED_SAFELY [InconsistentVersionWarning,Pandas4Warning] | REFUSED_SAFELY [InconsistentVersionWarning,Pandas4Warning] | no 3.14-specific difference |
| ElasticNet | LOADED_MATCH (2.3e-13) [Pandas4Warning] | REFUSED_SAFELY [InconsistentVersionWarning,Pandas4Warning] | REFUSED_SAFELY [InconsistentVersionWarning,Pandas4Warning] | no 3.14-specific difference |
| KNeighborsRegressor | LOADED_MATCH (0) [Pandas4Warning] | REFUSED_SAFELY [InconsistentVersionWarning,Pandas4Warning] | REFUSED_SAFELY [InconsistentVersionWarning,Pandas4Warning] | no 3.14-specific difference |
| RandomForestRegressor | LOADED_MATCH (0) [Pandas4Warning] | CRASHED [InconsistentVersionWarning,Pandas4Warning] | CRASHED [InconsistentVersionWarning,Pandas4Warning] | no 3.14-specific difference |
| GradientBoostingRegressor | LOADED_MATCH (0) [Pandas4Warning] | CRASHED [InconsistentVersionWarning,Pandas4Warning] | CRASHED [InconsistentVersionWarning,Pandas4Warning] | no 3.14-specific difference |
| MLPRegressor | LOADED_MATCH (4.5e-13) [Pandas4Warning] | REFUSED_SAFELY [InconsistentVersionWarning,Pandas4Warning] | REFUSED_SAFELY [InconsistentVersionWarning,Pandas4Warning] | no 3.14-specific difference |
| regressor | LOADED_MATCH (0) | LOADED_MATCH (0) [InconsistentVersionWarning] | LOADED_MATCH (0) [InconsistentVersionWarning] | no 3.14-specific difference (3.12 vs 3.14 prediction diff 0) |

## floor
- old code and libs (saved and restored on 3.12, the control): `{'numpy': '2.0.2', 'pandas': '2.3.3', 'scipy': '1.15.3', 'scikit-learn': '1.6.1', 'skforecast': '0.28.0'}`
- current libs on 3.12: `{'numpy': '2.5.5', 'pandas': '3.1.2', 'scipy': '1.18.1', 'scikit-learn': '1.10.0', 'skforecast': '0.28.0'}`
- current libs on 3.14: `{'numpy': '2.5.5', 'pandas': '3.1.2', 'scipy': '1.18.1', 'scikit-learn': '1.10.0', 'skforecast': '0.28.0'}`

| model | control (old) | current, 3.12 (today) | current, 3.14 (candidate) | verdict |
|---|---|---|---|---|
| LinearRegression | LOADED_MATCH (0) | LOADED_MATCH (0) [InconsistentVersionWarning,Pandas4Warning] | LOADED_MATCH (0) [InconsistentVersionWarning,Pandas4Warning] | no 3.14-specific difference (3.12 vs 3.14 prediction diff 0) |
| ElasticNet | LOADED_MATCH (0) | LOADED_MATCH (0) [InconsistentVersionWarning,Pandas4Warning] | LOADED_MATCH (0) [InconsistentVersionWarning,Pandas4Warning] | no 3.14-specific difference (3.12 vs 3.14 prediction diff 0) |
| KNeighborsRegressor | LOADED_MATCH (0) | LOADED_MATCH (0) [InconsistentVersionWarning,Pandas4Warning] | LOADED_MATCH (0) [InconsistentVersionWarning,Pandas4Warning] | no 3.14-specific difference (3.12 vs 3.14 prediction diff 0) |
| RandomForestRegressor | LOADED_MATCH (0) | CRASHED [InconsistentVersionWarning,Pandas4Warning] | CRASHED [InconsistentVersionWarning,Pandas4Warning] | no 3.14-specific difference |
| GradientBoostingRegressor | LOADED_MATCH (0) | REFUSED_SAFELY [Pandas4Warning] | REFUSED_SAFELY [Pandas4Warning] | no 3.14-specific difference |
| MLPRegressor | LOADED_MATCH (0) | LOADED_MATCH (0) [InconsistentVersionWarning,Pandas4Warning] | LOADED_MATCH (0) [InconsistentVersionWarning,Pandas4Warning] | no 3.14-specific difference (3.12 vs 3.14 prediction diff 0) |
| regressor | LOADED_MATCH (0) | LOADED_MATCH (0) [InconsistentVersionWarning] | LOADED_MATCH (0) [InconsistentVersionWarning] | no 3.14-specific difference (3.12 vs 3.14 prediction diff 0) |
