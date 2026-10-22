import cv2
import numpy as np
import pandas as pd

VIDEO_PATH = "edited tank video.mp4"
OUTPUT_VIDEO = "tracked_output.mp4"
OUTPUT_CSV = "fish_stress_metrics.csv"

# Minimum contour area to ignore air bubbles or water specks (tune based on resolution)
MIN_CONTOUR_AREA = 150

# Velocity threshold (pixels/sec) below which fish is considered "freezing"
FREEZE_VELOCITY_THRESH = 15.0 

cap = cv2.VideoCapture(VIDEO_PATH)
if not cap.isOpened():
    raise SystemExit(f"Cannot open video: {VIDEO_PATH}")

fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

# Horizontal split: Novel Tank Test divides tank into Top and Bottom halves
DIVIDER_Y = height // 2

# Output video writer
fourcc = cv2.VideoWriter_fourcc(*"mp4v")
out = cv2.VideoWriter(OUTPUT_VIDEO, fourcc, fps, (width, height))

# Background subtractor with shadow detection disabled to keep binary mask clean
bg_subtractor = cv2.createBackgroundSubtractorMOG2(history=500, varThreshold=50, detectShadows=False)

# Morphological kernel for noise cleaning
kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))

# State tracking
prev_centroid = None
current_zone = None
top_frames = 0
bottom_frames = 0
freeze_frames = 0
transitions = 0
latency_to_top_sec = None

trajectory_points = []
frame_records = []

frame_idx = 0

while cap.isOpened():
    ret, frame = cap.read()
    if not ret:
        break

    frame_idx += 1
    timestamp_sec = frame_idx / fps

    # 1. Preprocessing
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (7, 7), 0)

    # 2. Foreground Mask
    fg_mask = bg_subtractor.apply(blurred)

    # 3. Noise Cleaning: Open (removes white specks), Close (fills interior gaps)
    fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, kernel, iterations=1)
    fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_CLOSE, kernel, iterations=2)

    # 4. Contour Extraction
    contours, _ = cv2.findContours(fg_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    
    current_centroid = None
    velocity = 0.0

    if contours:
        # Select the largest moving contour (the fish)
        largest_contour = max(contours, key=cv2.contourArea)
        if cv2.contourArea(largest_contour) > MIN_CONTOUR_AREA:
            m = cv2.moments(largest_contour)
            if m["m00"] != 0:
                cx = int(m["m10"] / m["m00"])
                cy = int(m["m01"] / m["m00"])
                current_centroid = (cx, cy)
                trajectory_points.append(current_centroid)

                # Keep trajectory trail bounded to last 60 frames for clean rendering
                if len(trajectory_points) > int(fps * 2):
                    trajectory_points.pop(0)

    # 5. Behavioral Metrics Calculation
    zone = "Unknown"
    is_freezing = False

    if current_centroid:
        cx, cy = current_centroid

        # Determine zone
        if cy < DIVIDER_Y:
            zone = "Top"
            top_frames += 1
            if latency_to_top_sec is None:
                latency_to_top_sec = timestamp_sec
        else:
            zone = "Bottom"
            bottom_frames += 1

        # Detect zone transitions
        if current_zone is not None and zone != current_zone:
            transitions += 1
        current_zone = zone

        # Compute instant velocity (pixels/sec)
        if prev_centroid:
            dist = np.linalg.norm(np.array(current_centroid) - np.array(prev_centroid))
            velocity = dist * fps
            if velocity < FREEZE_VELOCITY_THRESH:
                freeze_frames += 1
                is_freezing = True
        
        prev_centroid = current_centroid
    else:
        # If fish is lost or stationary, hold previous zone
        if current_zone == "Top":
            top_frames += 1
        elif current_zone == "Bottom":
            bottom_frames += 1

    # Log frame data
    frame_records.append({
        "frame": frame_idx,
        "timestamp_sec": round(timestamp_sec, 2),
        "centroid_x": current_centroid[0] if current_centroid else None,
        "centroid_y": current_centroid[1] if current_centroid else None,
        "velocity_px_sec": round(velocity, 2),
        "zone": zone,
        "freezing": is_freezing
    })

    # 6. Visualization & Overlay
    # Draw dividing line
    cv2.line(frame, (0, DIVIDER_Y), (width, DIVIDER_Y), (0, 255, 255), 2)
    cv2.putText(frame, "TOP ZONE", (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
    cv2.putText(frame, "BOTTOM ZONE", (20, DIVIDER_Y + 40), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)

    # Draw trajectory line
    for i in range(1, len(trajectory_points)):
        cv2.line(frame, trajectory_points[i - 1], trajectory_points[i], (0, 0, 255), 2)

    # Draw centroid & status
    if current_centroid:
        color = (0, 0, 255) if is_freezing else (0, 255, 0)
        cv2.circle(frame, current_centroid, 6, color, -1)
        status_text = "FREEZING" if is_freezing else "MOVING"
        cv2.putText(frame, status_text, (current_centroid[0] + 10, current_centroid[1] - 10),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)

    # Telemetry HUD
    hud_y = height - 20
    hud_text = f"Top Time: {round(top_frames/fps, 1)}s | Bottom Time: {round(bottom_frames/fps, 1)}s | Transitions: {transitions} | Freezes: {round(freeze_frames/fps, 1)}s"
    cv2.putText(frame, hud_text, (20, hud_y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)

    out.write(frame)

cap.release()
out.release()

# 7. Export CSV
df = pd.DataFrame(frame_records)
df.to_csv(OUTPUT_CSV, index=False)

# Final Summary Printout
total_time = frame_idx / fps
print("\n" + "="*40)
print("EXPERIMENT SUMMARY")
print("="*40)
print(f"Total Duration:         {total_time:.2f} s")
print(f"Time in Top Zone:       {top_frames / fps:.2f} s ({(top_frames / max(frame_idx, 1)) * 100:.1f}%)")
print(f"Time in Bottom Zone:    {bottom_frames / fps:.2f} s ({(bottom_frames / max(frame_idx, 1)) * 100:.1f}%)")
print(f"Zone Transitions:       {transitions}")
print(f"Total Freezing Time:    {freeze_frames / fps:.2f} s")
print(f"Latency to Top Entry:   {latency_to_top_sec if latency_to_top_sec is not None else 'Never Entered'} s")
print(f"Saved CSV Output:       {OUTPUT_CSV}")
print(f"Saved Video Overlay:    {OUTPUT_VIDEO}")
print("="*40)