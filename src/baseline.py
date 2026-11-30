import pandas as pd
import numpy as np

def constant_velocity(examples, horizons=(12, 30, 60)):
	"""Baseline: predict that each aircraft keep flying straight at its current speed.
 
 	The movement over the last step (from the previous point to the current one) is
  	assumed to repeat unchanged. The prediction h steps ahead is the current
	position plus h times that movement. Turns, slowing down and holding patterns are
	ignored, which is exactly what better models should improve on.
 
	Args:
		examples: Examples DataFramef from make_examples (needs x_t, y_t,
  			x_prev, y_prev).
		horizons: Steps ahead to predict (12, 30, 60 = 2, 5, 10 min).
  
	Returns a copy of examples with pred_x_<h> and pred_y_<h> columns (km,
	relative to CDG) for each horizon. The input is not modified.
   	"""
	out = examples.copy()
	
	dx = examples["x_t"] - examples["x_prev"]
	dy = examples["y_t"] - examples["y_prev"]
	
	for h in horizons:
		out[f"pred_x_{h}"] = examples["x_t"] + h * dx
		out[f"pred_y_{h}"] = examples["y_t"] + h * dy
  
	return out


def stay_put(examples, horizons=(12, 30, 60)):
	"""Baseline: predict that the aircraft stays at it's current position.
	
	Returns a copy of examples with pred_x_<h> = x_t and pred_y_<h> = y_t
	for each horizon. The input is not modified.
	"""
	out = examples.copy()
	for h in horizons:
		out[f"pred_x_{h}"] = examples["x_t"]
		out[f"pred_y_{h}"] = examples["y_t"]
	return out

def go_to_airport(examples, horizons=(12, 30, 60)):
	"""Baseline: predict that the aircraft will be at the airport.
	
	Positions are in km relative to the airport, so the airport is
	(0, 0).
 
	Returns a copy of examples with pred_x_<h> = pred_y_<h> = 0 for each
	horizon. The input is not modified.
	"""
	out = examples.copy()
	for h in horizons:
		out[f"pred_x_{h}"] = 0.0
		out[f"pred_y_{h}"] = 0.0
	return out

def prediction_errors(predictions, horizons=(12, 30, 60)):
	"""Distance between predicted and real positions, per example and horizon.
	
	Works for any model whose ouput has pred_x_<h>, pred_y_<h> columns next to
	the real x_<h> and y_<h> columns, so every model is scored in the exact
	same way. Distances are straight lines in the local km grid, which matches
	haversine_km to well under 1% over this area.
	
	Args:
		predictions: DataFrame with pred_x_<h>, pred_y_<h>, x_<h> and y_<h>
			for each horizon (e.g. the output of constant_velocity).
		horizons: Horizons to score, matching the column names.
  
	Returns a DataFrame with one err_<h> column (km) per horizon, aligned with
	the rows of predictions.
	"""
	errors = pd.DataFrame(index=predictions.index)

	for h in horizons:
		diff_x = predictions[f"pred_x_{h}"] - predictions[f"x_{h}"]
		diff_y = predictions[f"pred_y_{h}"] - predictions[f"y_{h}"]
		errors[f"err_{h}"] = np.hypot(diff_x, diff_y)
  
	return errors