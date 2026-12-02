import numpy as np

def make_features(examples, velocity_scale=30):
	"""Describe each example's current situation as 4 numbers, for kNN.
 
	Positions are in km relative to the origin of the local grid (the
 	airport, see geo.to_local_xy).
 
	Features (one row per example):
		0. x_t: km east of the origin
		2. y_t: km north of the origin
		2. vx: movement east over the last step, times velocity_scale
		3. vy: movement north over the last step, times velocity_scale
  
	The movement per step (about 1-2 km on a 10s grid) is small compared
	with positions (tens of km), so without scaling, kNN would barely notice
	the direction of flight: two aircraft at the same spot flying opposite
	ways would look alike. velocity_scale=30 turns km per step into km per
	30 steps (5min on a 10s grid), putting both on a similar range. It's
	a parameter to tune on validation.
 
	Args:
		examples: Examples DataFrame from make_examples (needs x_t, y_t,
  			x_prev, y_prev).
		velocity_scale: Weight given to the velocity features.
  
	Returns a numpy array shape (number of examples, 4).
 	"""
	vx = (examples["x_t"] - examples["x_prev"]) * velocity_scale
	vy = (examples["y_t"] - examples["y_prev"]) * velocity_scale
 
	return np.column_stack([
		examples["x_t"],
		examples["y_t"],
		vx,
		vy
	])