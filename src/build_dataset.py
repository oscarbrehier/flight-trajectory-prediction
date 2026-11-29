from functools import partial
import logging
import os

import pandas as pd

from src import cleaning, geo

logger = logging.getLogger(__name__)

COLLECTOR_NAME = "paris"
OUTPUT_PATH = "data/clean/arrivals_paris.parquet"
EXCLUDED_DATES = ["2026-11-20"]

PIPELINE = [
    cleaning.remove_missing_positions,
    cleaning.remove_duplicates,
    cleaning.split_flights,
	partial(cleaning.exclude_dates, dates=EXCLUDED_DATES),
    partial(cleaning.keep_arrivals, airport_coords=geo.CDG_COORDS),
    cleaning.remove_implausible_flights,
    cleaning.fix_altitude_spikes,
    cleaning.keep_airborne,
    cleaning.resample_flights,
    cleaning.drop_incomplete_rows,
]


def log_counts(label, df):
	"""Log the number of rows and flights after a pipeline setup."""
	rows = len(df)
	if "flight_id" in df.columns:
		flights = df["flight_id"].nunique()
		logger.info(f"{label}: {rows:,} rows, {flights:,} flights")
	else:
		logger.info(f"{label}: {rows:,} rows")

def step_name(step):
	"""Name of a pipeline step, for logging."""
	return getattr(step, "func", step).__name__

def build(name="paris"):
	"""Run the full cleaning pipeline and return the clean DataFrame."""
	
	df = cleaning.load_raw(name)
	log_counts("load_raw", df)
 
	for step in PIPELINE:
		df = step(df)
		log_counts(step_name(step), df)

	return df
	
def main():
	logging.basicConfig(
		level=logging.INFO,
		format="%(asctime)s %(levelname)s %(message)s"
	)
 
	df = build()
 
	os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
	df.to_parquet(OUTPUT_PATH, index=False)
	log_counts(f"Saved to {OUTPUT_PATH}", df)
	

if __name__ == "__main__":
	main()