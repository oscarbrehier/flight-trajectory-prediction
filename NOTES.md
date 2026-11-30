# NOTES

Work log for the flight trajectory prediction project: what I tried, what I found, and why I made each decision.
Newest phase at the bottom. Numbers marked **TODO** still need to be filled in or re-checked.

---

## Phase 0: Python foundations (2026-11-15 → 2026-11-17)

Exercises done on the WeatherAPI forecast endpoint (Paris, 3 days, hourly).

- Flattened nested JSON (`forecast → forecastday → hour`) into one row per hour (72 rows).
- Converted Unix timestamps with `pd.to_datetime(..., unit="s", utc=True)`.
- Daily min / mean / max temperature with `groupby` + `agg`; rainy-hours count with filter + `groupby` + `size`.
- CSV round trip: a CSV doesn't keep data types. Datetimes come back as text unless `parse_dates` is used.
  This is why the project uses **Parquet** for data files.

Lessons I keep relying on:
- Prefer whole-column (vectorised) operations over loops and `apply`.
- `df.filter()` selects by label, not by condition. Use boolean indexing: `df[condition]`.
- Combine conditions with `&`, `|`, `~` and parentheses around each condition.
- Don't reuse built-in names as variables (`map`, `sorted`, `id`).
- A mask's `.index` contains every row, True or False: filter first (`series[mask].index`), then take the index.
- `isin` goes on a column (`df["flight_id"].isin(...)`), never on the whole DataFrame.

---

## Phase 1: First contact with OpenSky (2026-11-17)

### Setup
- Endpoint: `/states/all` with a bounding box (`/states/own` is only for data from my own receivers).
- Paris bounding box: lat 48.5–49.5, lon 1.8–3.3.
- `extended=1` adds an 18th field (`category`), so `STATE_COLUMNS` has 18 names.
- `data["states"]` is `None` when the box is empty. `pd.DataFrame(None, columns=...)` returns an empty DataFrame, so no special case is needed.
- Credentials are loaded from `.env` (git-ignored).

### State vector fields used

| Field | Meaning | Unit |
| --- | --- | --- |
| `icao24` | Transponder ID: identifies the aircraft, not the flight | hex |
| `callsign` | Flight identifier (e.g. `AFR369Y`) | text |
| `time_position` | Time of the last position update | Unix s |
| `last_contact` | Time of the last message of any kind | Unix s |
| `latitude`, `longitude` | Position | degrees |
| `baro_altitude` | Pressure altitude | m |
| `geo_altitude` | GPS altitude | m |
| `on_ground` | On the ground or not | bool |
| `velocity` | Ground speed reported by the aircraft | m/s |
| `true_track` | Direction of travel, 0° = north | degrees |
| `vertical_rate` | Climb (+) / descent (−) | m/s |
| `position_source` | Where the position came from (see OpenSky docs for codes) | int |
| `category` | Aircraft category (only with `extended=1`) | int |

Added by me: `snapshot_time` = the response's top-level `time` (UTC datetime), the same for every row of a snapshot.

### Findings
- **Altitude nulls** (snapshot of 47 aircraft): 11 aircraft (23.4%) had no altitude. **All 11 were on the ground**, and the same 11 for both `geo_altitude` and `baro_altitude`. Airborne aircraft: 0% missing for both.
- **Altitude choice: `geo_altitude`.** Equally available for airborne aircraft, and unlike `baro_altitude` it doesn't drift with weather and air pressure. That matters most near the ground, on final approach.
- **15-minute polling test:** 58 snapshots, 2,276 rows (15 s interval). Fewer than 60 rounds because each round = 15 s sleep + request time.
- **Finding arrivals (step 7):** filter per aircraft, not per row. Filtering rows only keeps the tail of each approach; finding the aircraft IDs and then using `isin` keeps the whole track.
- `haversine_km` (in `src/geo.py`) checked: Paris → London ≈ 343.5 km, point to itself = 0.

---

## Data collection (since 2026-11-20)

- `src/collect.py`: `StateCollector` class polls `/states/all` for the Paris box **every 25 s** and saves **one Parquet file per hour** to `data/raw/states_paris_YYYY-MM-DD_HH-MM.parquet`.
- Budget: 4,000 API credits/day; the Paris box costs 1 credit per call, so 25 s ≈ 3,450 calls/day.
- Runs on the VPS as a **systemd service** (`flight-collector`), as a dedicated user `flightcollector`, in `/opt/flight-collector/app`.
  - `Restart=always`: restarts automatically after a crash.
  - `KillSignal=SIGINT`: stopping the service acts like Ctrl+C, so the current hour is saved first.
- Logs: `logs/` on the VPS, and `journalctl -u flight-collector`.
- File sizes follow CDG's daily rhythm: ~16–40 KB per hour at night, ~200–250 KB during the day.
- OpenSky historical (Trino) access is limited to university-affiliated researchers, by application. Not needed: the collector is the main data source.
- Free alternative if more variety is needed later: ADS-B Exchange publishes full data for the 1st of each month.

### Working environment (since 2026-11-26)
- I work directly on the VPS (user `deploy`, own clone in `~/flight-trajectory-prediction`), through a VS Code tunnel (`vscode.dev` at school, desktop VS Code at home).
- `data/raw` in my clone is a symbolic link to the collector's `/opt/flight-collector/app/data/raw`, so I always read the live data without copying it. I never write into it.
- `deploy` reads the collector's files through the `flightcollector` group. Gotcha: long-running processes (the tunnel service, notebook kernels) keep the groups they started with, so a reboot was needed after adding `deploy` to the group.
- The VPS now holds the only complete copy of the raw data: back it up to my computer every week or two.

---

## Phase 2: Cleaning

Final pipeline, run with `python -m src.build_dataset` (each step takes a DataFrame and returns a new one; the input is never modified):

```
load_raw → remove_missing_positions → remove_duplicates → split_flights → exclude_dates
→ keep_arrivals → remove_implausible_flights → fix_altitude_spikes → keep_airborne
→ resample_flights → drop_incomplete_rows → data/clean/arrivals_paris.parquet
```

The steps were designed on ~2 days of data (235,323 raw rows), then checked on the full dataset.
Final numbers are at the end of this section.

### Step 1: missing positions
- Rule: drop rows where `time_position`, `latitude` or `longitude` is null (they can't be placed on a trajectory).
- Result: 0 rows removed, on the test data and on the full 9 days. The step is kept as a safety net.
- Runs **before** duplicate removal, because `drop_duplicates` treats nulls as equal to each other.

### Step 2: duplicates
- Rule: same `icao24` + `time_position` = OpenSky had no new position between two snapshots. Keep the first.
- Test data: 823 of 3,630 rows removed (22.7%).
- Full data: 214,934 of 1,067,099 rows removed (20.1%).

### Step 3: splitting into flights
- One `icao24` = one aircraft, which can fly several flights a day.
- Rule: a new flight starts at an aircraft's first point, or after a gap of more than **10 minutes**.
  `flight_id` = `<icao24>_<n>`.

Gap analysis (2-day data):

| Gaps above | Count |
| --- | --- |
| 1 min | 8,102 |
| 5 min | 4,782 |
| 10 min | 4,555 |
| 15 min | 4,466 |
| 20 min | 4,408 |
| 60 min | 4,082 |

- Normal tracking: 10–50 s (peak at 25–30 s = the collector interval).
- 1–5 min: short coverage dropouts (same flight).
- Bump at ~3 h: the same aircraft coming back on its next rotation.
- Between 10 and 20 min the count barely changes, so 10 min is a stable choice.
- ~700 gaps between 5 and 60 min are ambiguous (left the box and came back, or a quick turnaround).
  Accepted for now: if an arrival gets split, the later part still ends at CDG and is kept.
- Result: 7,280 flights (2 days); **32,499 flights** (9 days).

### Step 4: excluding 20 November
All 100 flights removed by the speed-ratio rule (step 6) came from the first two days of collection:

| Date | Arrivals | Removed | Share |
| --- | --- | --- | --- |
| 20 Nov | 281 | 84 | 29.9% |
| 21 Nov | 586 | 16 | 2.7% |
| 22–29 Nov | 4,370 | 0 | 0% |

- A temporary problem (cause unknown: OpenSky side, or something in the first hours of collection). None since 22 Nov.
- With ~30% of 20 Nov's flights clearly wrong, the rest of that day may be subtly wrong too, so the **whole day is excluded** (`EXCLUDED_DATES` in `build_dataset.py`). It was a partial day anyway (collection started in the afternoon).
- Rule: remove whole flights by the date of their **first** `snapshot_time`, so flights crossing midnight aren't cut in half.
- Runs right after `split_flights`, so later steps don't process data that's thrown away anyway.
- Note: 29 Nov (the day of the run) is also partial. Keep that in mind when splitting by day.

### Step 5: keeping CDG arrivals
Rule: a flight is a CDG arrival if
1. its **last point** is within **7 km** of CDG (49.01, 2.55),
2. that point is **on the ground or below 500 m**,
3. and the flight was **above 1,000 m at some point** (rules out aircraft that only moved on the ground).

Why these thresholds (histogram of last-point distance to CDG):
- 0–4 km: aircraft ending on the ground at CDG.
- 5–6.5 km: descending aircraft lost just before touchdown, so 5 km was too tight.
- 8–10 km: probably **Le Bourget**, excluded by 7 km.
- ~21–22 km and ~26–27 km clusters: **TODO**, not yet explained (plot them).

Funnel on the 2-day data:

| Step | Flights |
| --- | --- |
| All flights | 7,280 |
| Ending within 7 km of CDG | 1,249 |
| …and on the ground or below 500 m | 1,244 |
| …and airborne above 1,000 m at some point | **1,156** |

- The airborne check removed **88 ground-only "flights"** (parked or taxiing aircraft).
- About 1 flight in 6 in the box is a CDG arrival (the rest: departures, overflights, Orly / Le Bourget traffic, fragments).

### Step 6: implausible flights (speed ratio)
For each point: implied speed (distance between consecutive points ÷ time) divided by the speed the aircraft reports (`velocity`). Function: `diagnostics.speed_ratio`. Points with a reported speed under 50 km/h are ignored (taxiing, touchdown).

What the outliers turned out to be:
- **Whole flights with wrong positions, not single-point glitches.** The ratio is steady across the entire track, in both directions:
  - `347308_1` (SWT5614): ratio 2.4–2.8
  - `440d93_1` (TAY5AD): ratio 1.4–1.9
  - `44a6e4_1` (TAY7CA): ratio 1.6–2.0
  - `392af5_2`: ratio ≈ 0.48 (moving at half its reported speed)
  - Normal flight for comparison, `398579_6` (HOP61QR): ratio ≈ 1.0 (0.93–1.10)
- **The timestamps aren't the cause:** recomputing with `snapshot_time` instead of `time_position` gives the same ratio (0.48 → 0.475 for `392af5_2`; 2.60 → 2.62 for `347308_1`). The positions themselves are off, so these flights can't be repaired and are dropped.
- **Borderline flights are steady too:** e.g. HOP36EH ≈ 1.3, RAM788H ≈ 0.8, HOP83KK ≈ 0.78, UAE7V ≈ 0.8, all 15–30% off for their entire track. `velocity` is ground speed (wind included), so wind can't explain a steady offset.
- **Not limited to one airline:** SWT and TAY (cargo), but also HOP, Royal Air Maroc, Emirates.
- Ratio artefact at touchdown: braking makes the current reported speed much lower than the average over the last step, so single-point ratios are high there. Hence the **median per flight**.
- `position_source` for the bad flights: **TODO**.

Choosing the range (2-day data, 1,156 arrivals):

| Range kept | Flights removed | Share |
| --- | --- | --- |
| 0.9–1.1 | 182 | 15.7% |
| 0.8–1.25 | 100 | 8.7% |
| 0.75–1.33 | 69 | 6.0% |

- 0.9–1.1 is too strict (it removes noisy but plausible flights).
- The 31 flights between the other two ranges were steadily off, not noisy, so the tighter range is justified.
- **Rule: keep flights whose median ratio is within 0.8–1.25.** Flights with no valid ratio at all (median NaN) are also dropped.

### Step 7: altitude spikes
- Rule: a point is a spike if **|vertical speed| > 50 m/s AND |altitude change| > 300 m** vs. the previous point of the same flight. Its `geo_altitude` is set to NaN; the rest of the row is kept.
- Requiring both conditions protects real data: altitude rounding at touchdown gives high rates but small changes, and long gaps give large changes at normal rates.
- Example: `39d2ab_7` (AFR199) at 274 m, then 4,595 m five seconds later, then on the ground. The ratio rule didn't catch it (its horizontal speed is fine).
- Result (6 days): 2 altitudes cleared, in 2 flights (AFR199 and `39e693_35` AFR78UC, 2,148.84 m).
- Note: the point right after a spike may also be cleared; resampling fills these in.

### Step 8: keeping airborne points
- Rule: keep only rows where `on_ground` is False.
- Why: the model predicts airborne trajectories. Ground points have no `geo_altitude`, so after resampling they caused:
  - ~710 NaN altitudes at the start of flights that begin on the ground (e.g. the Orly → CDG flight),
  - fake altitudes at the end: interpolation repeated the last airborne altitude while taxiing ("taxiing at 270 m").
- Must run **after** `keep_arrivals` (which needs the ground points to recognise a landing) and **before** `resample_flights`.
- Effect: ~18% of rows removed, no flights lost. NaNs after resampling: ~710 → 4.

### Step 9: resampling
- Every flight is put on an evenly spaced **10-second grid**, so that "2 minutes ahead" is always 12 steps, for every flight.
- Columns interpolated: `latitude`, `longitude`, `geo_altitude`, `velocity`, `vertical_rate`. ID columns (`flight_id`, `icao24`, `callsign`) are copied onto every row. `true_track` and `on_ground` are dropped (an angle wraps around at 360°; a boolean can't be interpolated).
- **Interpolation at the grid times, not binning:** `resample("10s").mean()` stamps each point with the start of its 10 s bin, i.e. up to 10 s early (~1.5 km at 175 m/s). Instead: real times + grid times combined, `interpolate(method="time")`, then keep only the grid rows.
- **No extrapolation:** the grid starts at the first real point rounded **up** (`ceil`) and ends at the last rounded **down** (`floor`). Live, this means the grid ends at the last received point.
- Checks: same number of flights before and after; every step exactly 10 s.
- AFR199 example: 50 real points → 129 grid points; first grid time 17:25:40, 1/28 of the way from the real points at :39 and :07.

### Step 10: incomplete rows
- 4 rows still had a NaN altitude after resampling: the first 20 s of AFR74DR (`39e690_24`) and EJU65UT (`440c34_3`), entering the box with no GPS altitude yet (nothing before them to interpolate from).
- Rule: drop rows with any NaN in the resampled columns (trims a few seconds; flights are kept).

### Final run (2026-11-29, data 20–29 Nov)

| Step | Rows | Flights |
| --- | --- | --- |
| `load_raw` | 1,067,099 | |
| `remove_missing_positions` | 1,067,099 | |
| `remove_duplicates` | 852,165 | |
| `split_flights` | 852,165 | 32,499 |
| `exclude_dates` | 795,970 | 30,527 |
| `keep_arrivals` | 205,087 | 5,056 |
| `remove_implausible_flights` | 204,756 | 5,040 |
| `fix_altitude_spikes` | 204,756 | 5,040 |
| `keep_airborne` | 181,856 | 5,040 |
| `resample_flights` | 439,857 | 5,040 |
| `drop_incomplete_rows` | **439,853** | **5,040** |

- **5,040 clean CDG arrivals** from 21–29 Nov (~580 per day), saved to `data/clean/arrivals_paris.parquet`.
- The whole pipeline runs in ~20 s (resampling takes most of it).
- Overlay plot (`plots/cdg_arrivals_overlay.png`): two pairs of parallel final approaches north and south of CDG, a dense turning area to the west (most arrivals that week approached from the west, landing towards the east), arrival corridors from the NE and SE corners, and holding / downwind loops around 3.0°E.

---

## Phase 3: The question, the split, the baseline

### The question
**Given the last 5 minutes of an arriving flight, predict its position 2, 5 and 10 minutes ahead.**

- **Input:** the last 5 minutes of the flight = **30 points** on the 10 s grid.
- **Output:** the position at **+2, +5 and +10 minutes** = **12, 30 and 60 steps** after the last input point.
- **Position = latitude and longitude** (horizontal only for now). Altitude can be added later; where the aircraft
  will be over the ground is the main question.
- Positions are converted to **x/y in km relative to CDG** (`geo.to_local_xy`), so distances and extrapolation can
  be done in a flat grid instead of in degrees. Checked: CDG → (0, 0); 0.1° north → (0, 11.06); 0.1° east →
  (7.30, 0); `to_latlon(to_local_xy(…))` gives back the start.

### Building examples (`examples.make_examples`)
- One flight gives many examples: a window slides along it. At each point t, the input is the 30 points up to t,
  and the answers are the positions at t + 12, 30 and 60 steps.
- **Only windows where the flight still exists 10 minutes later** count, since flights that land sooner have no
  answer for the furthest horizon. Consequence: predictions only cover flights that are at least 10 minutes from
  landing, and flights shorter than 15 minutes (90 points) give no examples at all.
- **One window every 3 steps (30 s)**, not every step: consecutive windows are nearly identical, so this keeps
  enough examples with less redundancy.
- Each example stores `t_index` (the position of t within its flight), so the full history can be rebuilt later.
- Result: **23,463 examples from 3,171 of 5,718 flights** (the other ~45% are shorter than 15 minutes in the box).
- Checked by hand on `010205_6` (MSR801): answer times exactly +2, +5, +10 min, positions matching the flight.

### Interpolated gaps
- Some examples had an error of almost exactly 0 for constant velocity, e.g. `3474ce_5` around 23:22 UTC: every
  step moved by exactly the same amount. Not real flight: a coverage hole of several minutes that resampling had
  filled with a straight line (gaps under 10 min aren't split by `split_flights`).
- These flattered constant velocity (and would flatter any model), and some answers were guesses, not measurements.
- Fix: `resample_flight` adds **`is_gap`** = the grid point lies in a stretch of more than **60 s** without a real
  point. `make_examples` **skips windows whose history or answer points are gaps** (~1.5% of windows).
- Zero-error examples: 35 → 7. The remaining 7 (e.g. `394a01_9`) are real straight, constant-speed flight
  (autopilot on a straight leg), and too few to matter.

### Train / test split (`examples.select_days`)
- **Split by day, never by row**: windows from the same flight overlap, so if one flight's windows ended up on both
  sides, test scores would look far better than they really are (data leakage).
- Whole flights are assigned by the date of their first example, so a flight crossing midnight is never split.
- Data: 21–30 Nov (20 Nov excluded in Phase 2; 30 Nov is a partial day, excluded from the split).
- **15,098** training examples (21–26 Nov), **6,715** test examples (27–29 Nov): a 69/31 split.
  No flight appears in both.
- The test set is not used for decisions; models are tuned on the training days only.

### Metric
- **Distance error in km** between the predicted and the real position: straight-line distance in the local km grid
  (`baseline.prediction_errors`), equal to `haversine_km` to well under 1% over this area.
- Reported per horizon (2, 5, 10 min): **mean**, **median** and **90th percentile** (the bad cases matter, not just
  the average).
- Every model is scored by the same function (`evaluate.compare`), so results are comparable.

### Baselines
- **Constant velocity:** the aircraft keeps its current speed and direction, taken from its last two positions
  (the displacement over the last 10 s, repeated 12, 30 and 60 times). `true_track` isn't needed: direction and
  speed are in the positions themselves.
- **Stay put:** the aircraft stays where it is.
- **Go to CDG:** the aircraft will be at the airport, i.e. (0, 0).

What the baselines show:
- **Short term, physics wins:** over 2–5 minutes, aircraft mostly keep going the way they're going.
- **Long term, the destination wins:** at 10 minutes, "go to CDG" (8.7 km) is ~10× better than constant velocity
  (82 km). A typical example is 40–60 km out at 500–600 km/h, so constant velocity sends it 80–100 km in a straight
  line, far past the airport, while in reality it slows down, turns and lands.
- **No single baseline is good at every horizon.**
- Train and test numbers are within 0.6 km of each other: the test days behave like the training days, so later
  differences between train and test will come from the models, not from unusual days.

**Target for Phase 4 (test set, median): beat 1.3 km at 2 min, 16.9 km at 5 min and 8.7 km at 10 min.**

### Worst cases (constant velocity, 10 min, test set)
- Worst: **`3950ce_33` (AFR54JK), 126 km error** (`plots/worst_case_AFR54JK.png`).
  - History: flying west, south of CDG, at ~520 km/h (the downwind leg, past the airport).
  - Real future: a U-turn ~30 km west of CDG, back east on final approach just south of the airport, then on past
    CDG and turning south. Probably a **go-around** (aborted landing); to confirm with its altitude.
  - Constant velocity extends the westward line to ~110 km west of CDG, while the aircraft ends 16 km east of it.
- Lessons for models: arrivals don't keep going straight; the downwind → U-turn → final pattern is very regular
  (learnable from past flights); rare events like go-arounds will stay hard.

## Open questions / ideas
- Should a callsign change start a new flight, even without a gap?
- A better split rule for the ambiguous 5–60 min gaps: split on a long gap only if the aircraft was low or on the ground before it?
- Some aircraft have 30+ flight IDs in a few days (e.g. `39e693_35`). Real rotations, or ground fragments?
- What caused the bad positions on 20–21 Nov? (Check per hour when it stopped; check `position_source`.)
- Re-check all thresholds when more data has been collected.
- Live mode: `keep_arrivals` uses a flight's last point (after landing), which doesn't exist yet live. Live, select *likely* arrivals instead (descending, heading towards CDG, within some distance).
- Later: traffic context features (aircraft ahead in the arrival queue), and airport-agnostic features (distance to runway threshold).