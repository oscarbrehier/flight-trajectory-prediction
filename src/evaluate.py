import pandas as pd

from src import baseline

def compare(models, examples):
	"""Score several prediction models on the same examples.
	
	Each model is run on `examples` and scored with
	baseline.prediction_errors, so every model is measured in
	the same exact way. Works for the baselines and for any later
	model that returns pred_x_<h> / pred_y_<h> columns.
 
	Args:
		models: Dict mapping a display name to a prediction
			function,
   			e.g. {"constant_velocity": baseline.constant_velocity}.
			Each takes an examples DataFrame and returns it with
			pred_x_<h> and pred_y_<h> columns.
		examples: Examples DataFrame from make_examples (e.g. train
  			or test), with the real x_<h> and y_<h> answers.
     
	Returns a DataFrame with one row per model and horizon: model,
	horizon (err_<h>), median_km, mean_km and p90km (90th percentile),
	rounded to 0.1km.
 	"""
	rows = []
	for name, predict in models.items():
		errors = baseline.prediction_errors(predict(examples))
		for col in errors.columns:
			rows.append({
				"model": name,
				"horizon": col,
				"median_km": errors[col].median(),
				"mean_km": errors[col].mean(),
				"p90_km": errors[col].quantile(0.9),
			})

	results = pd.DataFrame(rows).round(1)
	return results