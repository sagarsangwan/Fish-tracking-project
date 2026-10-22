# Automated Fish Tracking and Stress-Related Behaviour Assessment

## Short project summary

This project uses a recorded tank video to follow the movement of one fish automatically. The tank is divided into an upper zone and a lower zone. The system records where the fish is present, how fast it moves, how long it remains nearly motionless, and how often it crosses between the two zones.

These measurements can help researchers study behaviours associated with stress or anxiety. The system reduces the need to watch the complete video manually and produces repeatable numerical data, an annotated video, graphs, and a summary report.

## Aim

The aim of the project is to convert a fish-behaviour video into measurable observations, including:

- time spent in the upper and lower halves of the tank;
- time taken to enter the upper half for the first time;
- number of crossings between the two halves;
- movement speed;
- periods of very low movement, called freezing; and
- sudden high-speed movement episodes.

## How the fish was tracked — simple explanation

The method can be explained as follows:

1. A video of a single fish swimming in a tank was recorded with a fixed camera.
2. The program examined the video one picture at a time. These individual pictures are called frames.
3. In every frame, it separated the moving object from the stationary background of the tank.
4. Small spots caused by bubbles or image noise were removed.
5. The largest remaining moving shape was treated as the fish.
6. The centre point of that shape was calculated. Joining these centre points over time produced the movement path of the fish.
7. An imaginary horizontal line divided the tank into top and bottom zones.
8. The position and time of each frame were saved so that behavioural measurements could be calculated.

In one sentence: **the software compares successive video frames, identifies the largest moving shape as the fish, and follows the centre of that shape over time.**

## What the coloured tracking video shows

- The **yellow horizontal line** separates the top and bottom zones.
- The **green dot** shows the detected centre of a moving fish.
- The **red dot** indicates that the detected movement is below the selected freezing threshold.
- The **red trail** shows the fish's recent movement path.
- The text at the bottom shows accumulated top time, bottom time, crossings, and freezing time.

## Measurements and their biological meaning

| Measurement | What the software records | Possible behavioural interpretation |
|---|---|---|
| Top-zone time | Time detected above the middle line | More exploration of the upper tank |
| Bottom-zone time | Time detected below the middle line | Prolonged bottom dwelling may be related to anxiety or caution |
| Latency to top | Time before the first top-zone entry | A longer delay may indicate reduced exploration |
| Zone transitions | Number of top-to-bottom or bottom-to-top crossings | General exploratory activity |
| Movement speed | Distance moved between consecutive frames | Overall locomotor activity |
| Freezing | Movement below 15 pixels per second | Very low movement that may represent freezing |
| Erratic movement | Sudden movement above the program's high-speed threshold | Rapid escape-like or darting behaviour |

These behaviours are **indicators**, not proof of stress by themselves. They should be interpreted using the fish species, experimental conditions, video quality, control group, and published biological methods.

## Outputs produced by the project

The project contains three main analysis stages:

1. **Tracking:** produces an annotated video (`tracked_output.mp4`) and a table containing one row of measurements for every video frame (`fish_stress_metrics.csv`).
2. **Behavioural assessment:** uses zone occupancy, freezing, top-entry latency, and rapid movement to create a summary (`stress_assessment_report.json`).
3. **Visualisation:** can create a movement dashboard and a heatmap showing where the fish spent most of its time.

## A 60-second explanation for the presentation

> Our objective was to measure fish behaviour automatically from a tank video. We used a fixed-camera recording containing one fish. The software reads the recording frame by frame and separates movement from the stationary background. After removing small disturbances such as bubbles, it treats the largest moving shape as the fish and marks its centre. By following this centre point, we obtain the fish's movement path. We divided the tank horizontally into top and bottom zones and calculated the time spent in each zone, the first entry into the top zone, the number of zone crossings, movement speed, and low-movement periods. The processed video allows us to check the tracking visually, while the data table and graphs allow quantitative comparison between fish or treatment groups. The stress classification is a preliminary rule-based interpretation and not a clinical diagnosis; biological conclusions require controls and experimental validation.

## If a professor asks, “Did you use artificial intelligence?”

A safe answer is:

> We used computer-vision image processing rather than a trained deep-learning model. The program learns the appearance of the stationary background and identifies the moving foreground. Therefore, it does not recognise the fish in the same way that a human does; it tracks the largest suitable moving object in the tank.

## Common viva questions and simple answers

**Why did you divide the tank into two zones?**  
The upper and lower regions are commonly compared in novel-tank behavioural observations. The division converts the fish's location into measurable top- and bottom-dwelling time.

**How did you know that the detected object was the fish?**  
The tank background was stationary, while the fish moved. After removing small image disturbances, the largest moving shape was selected. We also inspected the marked output video to check whether the dot followed the fish.

**How was speed calculated?**  
The system measured the distance between the fish's centre in two consecutive frames and multiplied it by the number of frames shown per second.

**What does pixels per second mean?**  
The computer measures distance in image pixels. It becomes a physical unit such as centimetres per second only after calibration with a known tank dimension.

**How was freezing identified?**  
When the detected speed fell below 15 pixels per second, that frame was labelled as freezing. This threshold is adjustable and should be validated for the camera, tank, species, and experiment.

**Can the software diagnose stress?**  
No. It measures behaviours that may be associated with stress. A stress conclusion requires a suitable control group, repeated samples, species-specific evidence, and preferably additional biological measurements.

**Can it track several fish at once?**  
The present version is designed for one fish. With several fish, it may select the largest combined moving shape and cannot reliably preserve each fish's identity.

**Why is the annotated video important?**  
It provides a visual quality check. If the marker follows a reflection, bubble, hand, or other object, the researcher can see that the numerical results may be unreliable.

## Limitations that should be stated honestly

- The camera and tank should remain fixed, with stable lighting and as few reflections as possible.
- The current method assumes that the largest relevant moving object is one fish.
- A motion-based method may temporarily lose a fish that remains completely still or blends into the background.
- The program counts low detected movement as freezing, but biological freezing should be defined and validated for the particular study.
- Speed is currently reported in pixels per second, not centimetres per second.
- The stress score is a custom rule-based screening score. Its cut-offs are not automatically a validated scientific scale.
- Results should be checked using the annotated video and, ideally, a manually scored sample.

## Recommended experimental use

For a defensible study, keep the camera position, tank, lighting, recording duration, and tracking settings identical for all recordings. Include control and treatment groups, analyse multiple fish, validate a sample manually, and compare group results statistically. Record the fish species, sample size, acclimatisation time, treatment details, water conditions, and video settings in the final research methodology.

## Final conclusion

This project provides a practical way to transform video observations into quantitative behavioural data. Its main value is consistent, automatic measurement of location and movement. It should be presented as a tracking and behavioural-screening system whose outputs support—not replace—biological interpretation.

