import pandas as pd

def make_examples(df, history=30, horizons=(12, 30, 60), stride=3):
	"""Build prediction examples by a sliding window along each flight.
 
	For each flight, at each chosen point t, an example records:
		- the current position (x_t, y_t) and the previous one (x_prev, y_prev)
		- the true position h steps later, for every h in `horizons`
			(columns x_<h>, y_<h>, e.g. x_12 = 12 steps = 2 min on a 10 s grid).
   
	t starts at `history - 1`, so that `history` points of past exist up to
	and including t, and stops early enough that t + max(horizons) is still
	inside the flight. One t is taken every `stride` steps, since consecutive
	windows are nearly identical. Flights shorter than history + max(horizons)
	points produce no examples.
 
	t_index (the position of t within the flight) is stored, so the full history
	window can be rebuilt later from the flight's rows.
 
	Windows whose history or answer points fall in an interpolated 
 	gap (is_gap) are skipped.
 
	Args:
		df: Resampled flights with flight_id, time, day, x_km, y_km,
			and is_gap sorted by time within each flight.
		history: Number of past points per example (30 = 5 min at 10 s).
		horizons: Steps ahead to predict (12, 30, 60 = 2, 5, 10 min).
		stride: Take one example every `stride` steps.
   
	Returns a new DataFrame with one row per example: flight_id, day, time (UTC),
	t_index, x_t, y_t, x_prev, y_prev, and x_<h>, y_<h> for each horizon.
	Empty (with those columns) if no flight is long enough.
	"""
	columns = (
		["flight_id", "day", "time", "t_index", "x_t", "y_t", "x_prev", "y_prev"]
		+ [f"{axis}_{h}" for h in horizons for axis in ("x", "y")]
	)
	max_horizon = max(horizons)
	examples = []

	for flight_id, flight in df.groupby("flight_id"):
		pos_km = flight[["x_km", "y_km"]].to_numpy()
		times = flight["time"].to_numpy()
		days = flight["day"].to_numpy()
		gaps = flight["is_gap"].to_numpy()
		n = len(pos_km)
  
		for t in range (history - 1, n - max_horizon, stride):
			
			history_has_gap = gaps[t - history + 1 : t + 1].any()
			answer_has_gap = any(gaps[t + h] for h in horizons)
			if history_has_gap or answer_has_gap:
				continue

			example = {
				"flight_id": flight_id,
				"day": days[t],
				"time": times[t],
				"t_index": t,
				"x_t": pos_km[t, 0],
				"y_t": pos_km[t, 1],
				"x_prev": pos_km[t - 1, 0],
				"y_prev": pos_km[t - 1, 1],
			}
			for h in horizons:
				example[f"x_{h}"] = pos_km[t + h, 0]
				example[f"y_{h}"] = pos_km[t + h, 1]
			examples.append(example)
   
	if not examples:
		return pd.DataFrame(columns=columns)
			
	examples_df = pd.DataFrame(examples, columns=columns)
	examples_df["time"] = pd.to_datetime(examples_df["time"], utc=True)
	return examples_df

def select_days(examples, days):
    """Keep the examples of flights that started on the given days.

    A flight's date is the date of its first example's time (UTC). Whole
    flights are kept or dropped together, so a flight that crosses
    midnight is never split between two sets. That is what makes this
    safe for a train/test split: no flight can appear on both sides
    (which would leak information and make test scores look better than
    they really are).

    Args:
        examples: Examples DataFrame from make_examples (needs flight_id
            and time).
        days: Days to keep, as "YYYY-MM-DD" strings, dates or timestamps.

    Returns a new DataFrame with only those flights' examples, and a new
    index. The input is not modified.
    """
    flight_dates = examples.groupby("flight_id")["time"].min().dt.date
    keep = flight_dates.isin(pd.to_datetime(days).date)
    keep_ids = flight_dates[keep].index
    return examples[examples["flight_id"].isin(keep_ids)].reset_index(drop=True)