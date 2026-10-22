import json
import numpy as np
import pandas as pd

CSV_PATH = "fish_stress_metrics.csv"
OUTPUT_REPORT = "stress_assessment_report.json"

df = pd.read_csv(CSV_PATH)
if df.empty or "velocity_px_sec" not in df.columns:
    raise ValueError("Invalid CSV: missing required telemetry data.")

# Basic metadata
total_frames = len(df)
fps = 1.0 / (df["timestamp_sec"].iloc[1] - df["timestamp_sec"].iloc[0]) if total_frames > 1 else 30.0
total_duration = df["timestamp_sec"].iloc[-1]

# 1. Zone Metrics
valid_zones = df[df["zone"].isin(["Top", "Bottom"])]
zone_counts = valid_zones["zone"].value_counts()
top_frames = zone_counts.get("Top", 0)
bottom_frames = zone_counts.get("Bottom", 0)

top_time_sec = top_frames / fps
bottom_time_sec = bottom_frames / fps
bottom_dwell_pct = (bottom_frames / len(valid_zones) * 100) if not valid_zones.empty else 0.0

# Latency to top
top_entries = df[df["zone"] == "Top"]
latency_to_top = top_entries["timestamp_sec"].iloc[0] if not top_entries.empty else None

# Zone transitions
zone_series = df["zone"].loc[df["zone"].isin(["Top", "Bottom"])]
transitions = (zone_series != zone_series.shift()).sum() - 1
transitions = max(0, int(transitions))

# 2. Locomotor & Freezing Metrics
freezing_frames = (df["freezing"] == True).sum()
total_freezing_sec = freezing_frames / fps
freezing_pct = (freezing_frames / total_frames) * 100

mean_velocity = df["velocity_px_sec"].mean()
max_velocity = df["velocity_px_sec"].max()

# Erratic darting (bursts > 3x mean velocity)
dart_threshold = max(mean_velocity * 3.0, 100.0)
dart_frames = (df["velocity_px_sec"] > dart_threshold).sum()
dart_episodes = ((df["velocity_px_sec"] > dart_threshold) & (df["velocity_px_sec"].shift(1) <= dart_threshold)).sum()

# 3. Habituation Curve (First Half vs Second Half)
mid_frame = total_frames // 2
first_half = df.iloc[:mid_frame]
second_half = df.iloc[mid_frame:]

top_first_half = (first_half["zone"] == "Top").sum()
top_second_half = (second_half["zone"] == "Top").sum()
habituated = top_second_half > top_first_half

# 4. Stress Index Scoring (0 to 100)
# - Bottom dwell (>70% triggers penalty): up to 40 pts
# - Freezing (>15% triggers penalty): up to 30 pts
# - Latency to top (>60s triggers penalty): up to 15 pts
# - Erratic bursts: up to 15 pts
stress_score = 0

# Bottom dwelling score
if bottom_dwell_pct > 75:
    stress_score += 40
elif bottom_dwell_pct > 60:
    stress_score += 25
elif bottom_dwell_pct > 50:
    stress_score += 10

# Freezing score
if freezing_pct > 20:
    stress_score += 30
elif freezing_pct > 10:
    stress_score += 20
elif freezing_pct > 5:
    stress_score += 10

# Latency score
if latency_to_top is None:
    stress_score += 15
elif latency_to_top > 60:
    stress_score += 10
elif latency_to_top > 30:
    stress_score += 5

# Erratic darting score
if dart_episodes >= 5:
    stress_score += 15
elif dart_episodes >= 2:
    stress_score += 8

# Classification
if stress_score >= 65:
    classification = "High Stress / Acute Anxiety"
elif stress_score >= 35:
    classification = "Moderate Stress / Cautious"
else:
    classification = "Low Stress / Normal / Baseline"

# Output Payload
report = {
    "classification": classification,
    "stress_score": stress_score,
    "metrics": {
        "duration_seconds": round(total_duration, 2),
        "bottom_dwell_percentage": round(bottom_dwell_pct, 2),
        "total_freezing_seconds": round(total_freezing_sec, 2),
        "freezing_percentage": round(freezing_pct, 2),
        "latency_to_top_seconds": round(latency_to_top, 2) if latency_to_top else "Never",
        "zone_transitions": transitions,
        "mean_velocity_px_sec": round(mean_velocity, 2),
        "erratic_darting_episodes": int(dart_episodes),
        "habituated_over_time": bool(habituated)
    }
}

with open(OUTPUT_REPORT, "w") as f:
    json.dump(report, f, indent=4)

# Terminal summary
print("\n" + "="*50)
print(f"DIAGNOSTIC VERDICT: {classification}")
print(f"Stress Score:       {stress_score} / 100")
print("="*50)
print(f"Bottom Dwelling:    {bottom_dwell_pct:.1f}% of total duration")
print(f"Freezing Time:      {total_freezing_sec:.1f}s ({freezing_pct:.1f}%)")
print(f"Latency to Top:     {latency_to_top if latency_to_top else 'Never reached'}s")
print(f"Transitions:        {transitions} crossings")
print(f"Erratic Bursts:     {dart_episodes} episodes")
print(f"Habituation Trend:  {'Positive (Exploration increased)' if habituated else 'Negative / Stagnant'}")
print(f"Exported Report:    {OUTPUT_REPORT}")
print("="*50)