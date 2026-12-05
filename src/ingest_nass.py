"""NASS data: USDA monthly yield forecasts (target) and weekly crop condition by state.

TODO (Axel):
1. parse_track_record(path) -> tidy DataFrame [year, month, yield_bu]  (pd.read_fwf + melt)
2. add revision r = yield - previous month's yield (within a year; mind blank Oct 2013/2025)
3. later: Quick Stats API pull of weekly % good/excellent by state (key in .env)
"""
