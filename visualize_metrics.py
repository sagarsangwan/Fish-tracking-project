import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

CSV_PATH = "fish_stress_metrics.csv"
OUTPUT_DASHBOARD = "fish_behavior_dashboard.png"
OUTPUT_HEATMAP = "fish_spatial_heatmap.png"

# 1. Load and clean data
df = pd.read_csv(CSV_PATH)
df_clean = df.dropna(subset=["centroid_x", "centroid_y"]).copy()

if df_clean.empty:
    raise ValueError("No valid centroid tracking coordinates found in CSV.")

# 2. Derive dimensions and thresholds
max_y = df_clean["centroid_y"].max()
min_y = df_clean["centroid_y"].min()
max_x = df_clean["centroid_x"].max()
min_x = df_clean["centroid_x"].min()

# Tank divider (derived from Top/Bottom boundary in dataset)
divider_y = (
    df_clean[df_clean["zone"] == "Bottom"]["centroid_y"].min()
    if not df_clean[df_clean["zone"] == "Bottom"].empty
    else (max_y + min_y) / 2
)

# 3. Create Multi-Panel Behavioral Dashboard
fig = plt.figure(figsize=(16, 10), tight_layout=True)
gs = fig.add_gridspec(2, 3)

# Panel 1: 2D Movement Trajectory (Spatial Path)
ax1 = fig.add_subplot(gs[0, 0])
ax1.plot(
    df_clean["centroid_x"],
    df_clean["centroid_y"],
    color="#2b5c8f",
    alpha=0.6,
    linewidth=0.8,
)
ax1.axhline(
    y=divider_y,
    color="crimson",
    linestyle="--",
    linewidth=1.5,
    label="Top/Bottom Split",
)
ax1.scatter(
    df_clean.iloc[0]["centroid_x"],
    df_clean.iloc[0]["centroid_y"],
    color="green",
    s=60,
    label="Start",
    zorder=5,
)
ax1.scatter(
    df_clean.iloc[-1]["centroid_x"],
    df_clean.iloc[-1]["centroid_y"],
    color="darkred",
    s=60,
    label="End",
    zorder=5,
)
ax1.invert_yaxis()  # Match video pixel coordinate system (0 at top)
ax1.set_title("2D Trajectory Map", fontweight="bold")
ax1.set_xlabel("X (pixels)")
ax1.set_ylabel("Depth Y (pixels)")
ax1.legend(loc="upper right")

# Panel 2: Vertical Diving Profile (Y-position vs Time)
ax2 = fig.add_subplot(gs[0, 1:])
ax2.plot(
    df["timestamp_sec"],
    df["centroid_y"],
    color="#1f77b4",
    linewidth=1.2,
    label="Fish Depth",
)
ax2.axhline(
    y=divider_y,
    color="crimson",
    linestyle="--",
    linewidth=1.5,
    label="Top/Bottom Split",
)
ax2.invert_yaxis()
ax2.fill_between(
    df["timestamp_sec"],
    0,
    divider_y,
    color="skyblue",
    alpha=0.2,
    label="Top Zone (Exploration)",
)
ax2.fill_between(
    df["timestamp_sec"],
    divider_y,
    max_y * 1.05,
    color="gray",
    alpha=0.15,
    label="Bottom Zone (Dwelling)",
)
ax2.set_title("Diving Profile Across Time", fontweight="bold")
ax2.set_xlabel("Time (seconds)")
ax2.set_ylabel("Depth Y (pixels)")
ax2.legend(loc="lower right")

# Panel 3: Velocity & Freezing Timeline
ax3 = fig.add_subplot(gs[1, 0:2])
ax3.plot(
    df["timestamp_sec"],
    df["velocity_px_sec"],
    color="#333333",
    linewidth=0.9,
    label="Instant Velocity",
)

# Highlight freezing episodes
freezing_spans = df[df["freezing"] == True]
if not freezing_spans.empty:
    ax3.scatter(
        freezing_spans["timestamp_sec"],
        freezing_spans["velocity_px_sec"],
        color="red",
        s=10,
        label="Freezing Event",
        zorder=4,
    )

ax3.set_title("Locomotor Activity & Freezing Events", fontweight="bold")
ax3.set_xlabel("Time (seconds)")
ax3.set_ylabel("Velocity (px/sec)")
ax3.set_ylim(bottom=0)
ax3.legend(loc="upper right")

# Panel 4: Zone Occupancy Distribution
ax4 = fig.add_subplot(gs[1, 2])
zone_counts = df[df["zone"].isin(["Top", "Bottom"])]["zone"].value_counts()
colors = ["#4c72b0", "#c44e52"]
ax4.pie(
    zone_counts.values,
    labels=zone_counts.index,
    autopct="%1.1f%%",
    startangle=90,
    colors=colors,
    explode=(0.03, 0.03),
    textprops={"fontweight": "bold"},
)
ax4.set_title("Total Zone Occupancy (%)", fontweight="bold")

plt.savefig(OUTPUT_DASHBOARD, dpi=300)
plt.close()
print(f"Dashboard saved to: {OUTPUT_DASHBOARD}")

# 4. Generate High-Resolution Spatial Heatmap (Hexbin Density)
plt.figure(figsize=(9, 6))
hb = plt.hexbin(
    df_clean["centroid_x"],
    df_clean["centroid_y"],
    gridsize=35,
    cmap="YlOrRd",
    mincnt=1,
)
cb = plt.colorbar(hb, label="Dwell Time (Frame Frequency)")
plt.axhline(
    y=divider_y,
    color="black",
    linestyle="--",
    linewidth=1.8,
    label="Top/Bottom Split",
)
plt.gca().invert_yaxis()
plt.title("Spatial Dwell Density Heatmap", fontsize=14, fontweight="bold")
plt.xlabel("X (pixels)")
plt.ylabel("Depth Y (pixels)")
plt.legend(loc="upper right")

plt.savefig(OUTPUT_HEATMAP, dpi=300)
plt.close()
print(f"Heatmap saved to:   {OUTPUT_HEATMAP}")