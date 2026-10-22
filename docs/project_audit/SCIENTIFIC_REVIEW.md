# Scientific Validity, Comparability, and Publication-Readiness Review

## Bottom line

The available project is suitable as a **prototype for generating candidate behavioral measurements from one video**. It is not currently suitable for claiming fish stress, anxiety, treatment effects, habituation, or between-experiment differences. The code provides pixel-space movement proxies, but the workspace lacks tracking ground truth, protocol metadata, biological validation, multiple subjects/groups, calibration, uncertainty estimates, and statistical analysis.

The stored label “High Stress / Acute Anxiety” must be treated as the output of an unvalidated custom rule, not as an observed scientific result (`analyze_stress.py:58-101`; `stress_assessment_report.json:2-3`). The project’s own presentation document appropriately acknowledges this limitation (`PROJECT_EXPLANATION_FOR_PRESENTATION.md:55,92-109`).

## Verified facts

- One apparent source video and one annotated video are available. Each is 1920 x 1080, 30 fps, 9,130 frames, and 304.333 s.
- The tracker is traditional motion segmentation: MOG2, morphology, largest-contour selection, and a moment centroid (`track_fish.py:31-35,59-84`).
- The code is designed for one moving target and has no individual identity model.
- Coordinates and speeds are in pixels and pixels/second. No conversion to centimetres is implemented (`track_fish.py:113-116`; `PROJECT_EXPLANATION_FOR_PRESENTATION.md:83-90`).
- Zones are the upper/lower halves of the entire image, divided at y=540 (`track_fish.py:24-25,98-106`).
- The CSV has 9,130 sequential frame rows; 11 have no centroid/Unknown zone.
- Existing bottom occupancy is 9,080/9,119 valid-zone rows = 99.57%.
- Existing top detections number 39 and occur only from 0.03 to 2.73 s.
- The reported freeze duration is wrong because 30 fps data were interpreted as 25 fps (`analyze_stress.py:13-15`; `track_fish.py:129-138`).
- No test suite, ground truth, annotations, accuracy report, calibration, experiment manifest, treatment labels, sample-size record, or statistical output exists.

## Potential scientific concerns

These are risks or interpretations requiring verification, not claims about the animal.

### 1. Tracking reliability

MOG2 detects motion rather than fish identity. The largest contour rule can follow reflections, lighting changes, tank boundaries, bubbles, or another moving object (`track_fish.py:70-84`). Extremely large one-frame jumps and startup velocities show that false-object switching or foreground initialization is plausible. There is no confidence score to distinguish reliable and unreliable frames.

### 2. Startup bias

The background model begins on the first experimental frame with no warm-up (`track_fish.py:31-32,51-64`). The first recorded centroid is almost exactly the frame centre `(959,539)`, and the next frames jump widely. All top-zone detections occur in the first 2.73 s. This pattern is consistent with foreground-model initialization and makes the 0.03 s latency especially doubtful. Confirmation requires viewing/annotating those exact frames.

### 3. Spatial validity

The whole image, not a calibrated arena polygon, defines valid space. The manual ToxTrac screenshots in `trac/` depict a rectangular tank ROI, but the Python pipeline does not use it. Perspective, lens distortion, water refraction, tank borders, and different camera positioning can make equal pixel distances correspond to unequal real distances.

### 4. Temporal validity

The video timing is 30 fps, but rounded CSV timestamps cause the analyzer to use 25 fps (`analyze_stress.py:13-15`). In addition, velocity after a missed detection uses displacement from the last detection but divides by one frame interval (`track_fish.py:113-121`). Both affect time- or speed-based interpretations.

### 5. Freezing validity

Biological freezing generally requires an operational definition including minimum bout duration and allowable movement. Here, any single detected frame below 15 px/s is flagged, with no smoothing or duration criterion (`track_fish.py:12-13,113-119`). Of 1,085 flagged runs, 914 last one frame. Conversely, a truly stationary fish may disappear from a motion mask and is then marked non-freezing. The implemented variable is therefore “low measured centroid displacement on a detected frame,” not validated freezing.

### 6. Erratic movement validity

“Darting” is defined as exceeding three times the run’s mean velocity, with a floor of 100 px/s (`analyze_stress.py:44-47`). It has no physical scale, minimum duration, directional/acceleration criterion, or species-specific validation. False centroid jumps directly create dart episodes. The existing 367 episodes in about five minutes—often more than one per second—should trigger QC, not biological interpretation.

### 7. Behavioral interpretation

Bottom dwelling, reduced top exploration, immobility, and bursts can be associated with multiple states, including normal habitat preference, acclimation, fatigue, illness, lighting response, temperature/oxygen conditions, social context, or tracking error. A movement trace alone cannot identify stress etiology. The code’s “High Stress / Acute Anxiety” and “Low Stress / Normal / Baseline” classes exceed the evidentiary scope (`analyze_stress.py:95-101`).

### 8. Statistical validity

Only one unlabelled run is present. There are no biological replicates, experimental groups, subject IDs, repeated measures, randomization/blinding records, exclusion criteria, covariates, or inferential models. Frame count is not sample size: 9,130 autocorrelated frames from one fish remain one observational unit for many group-level questions.

### 9. Reproducibility

Parameters are embedded in code; outputs do not store them; fixed filenames overwrite runs; and the source input path no longer exists (`track_fish.py:5-13`). The checked-in virtual environment is not portable. There is no immutable run manifest connecting input checksum, code version, parameters, outputs, and subject/protocol metadata.

### 10. Selective reporting and researcher degrees of freedom

Because thresholds are not preregistered or calibrated, changing contour area, MOG2 parameters, freeze threshold, zone boundary, burn-in, or score cutoffs can materially change conclusions. A defensible analysis should fix rules before unblinding group identities and report sensitivity analyses.

## Three-experiment comparison

| Dimension | Available root run | Experiment 2 | Experiment 3 | Comparability conclusion |
|---|---|---|---|---|
| Folder/path | Workspace root, not explicitly labelled | Not found | Not found | Cannot establish three experiments |
| Subject/species/ID | Missing | Missing | Missing | No biological-unit mapping |
| Treatment/control | Missing | Missing | Missing | Do not infer groups from folders or filenames |
| Input video | One apparent input MP4 | Not found | Not found | No cross-run video comparison |
| Duration/fps/resolution | 304.333 s / 30 fps / 1920x1080 | Unknown | Unknown | Setup equivalence unknown |
| Camera/tank/lighting | Not documented | Unknown | Unknown | Major confounds cannot be assessed |
| Algorithm/parameters | One hardcoded Python implementation | Unknown | Unknown | Consistency unknown |
| Calibration/ROI | None machine-readable | Unknown | Unknown | Pixel metrics not comparable across setups |
| Outputs | CSV, JSON, annotated MP4, two figures | Not found | Not found | No result comparison possible |
| Replicates/statistics | None documented | Unknown | Unknown | No group inference possible |

The `trac/` directory is not counted as an experiment: it contains only three setup screenshots. Nothing establishes that they belong to a separate subject, treatment, or trial.

## Requirements for defensible comparisons

Before comparing groups, subjects, or trials, record at minimum:

- species/strain, sex if relevant, age/size, subject ID, tank ID, and cohort;
- treatment/control label, dose, exposure timing, allocation/randomization, blinding, and exclusion criteria;
- acclimation time, recording start event, trial duration, repeated-trial structure, and washout;
- water temperature, pH, dissolved oxygen, salinity/conductivity as relevant, feeding/light cycle, and time of day;
- camera model/position, resolution, actual fps, codec, illumination, tank dimensions, water depth, and arena ROI;
- pixel-to-physical calibration or homography, plus distortion/refraction handling;
- exact code revision, environment, parameters, input checksum, and QC/exclusion status;
- whether the statistical unit is fish, tank, cohort, or trial and how repeated observations are modeled.

Use the same validated measurement pipeline for every blinded video. If scale or viewpoint differs, calibrate each video into a common coordinate system before comparing speed, distance, or space use.

## Missing validation evidence

### Manual ground truth

Create a stratified annotation set including startup, top/bottom crossings, long immobility, high-speed events, reflections, occlusion/loss, and representative early/middle/late intervals. Annotate fish centroid or mask, visibility, zone, and behavior by frame or short bout. Ensure annotators are blinded to treatment.

### Tracking accuracy

Report, on held-out annotated frames:

- detection precision/recall or visible-frame coverage;
- centroid error in pixels and body lengths (median, 95th percentile);
- zone classification accuracy and crossing-event precision/recall;
- missing/false-track rates and error by zone/time/lighting;
- if multiple fish are later used, ID switches and track fragmentation.

### Behavioral reliability

Define each behavior operationally before analysis. Compare automated bouts with manual scoring using event precision/recall, onset/offset tolerance, duration error, and agreement statistics appropriate to the variable. Evaluate inter-annotator agreement first; software cannot be expected to exceed an ambiguous human definition.

### Biological/construct validity

Validate behavioral features against a justified experimental manipulation and appropriate controls, ideally with convergent outcomes (for example, additional behavioral or physiological measures selected by the domain protocol). Do not validate the score against itself or against folder names.

### Statistical validation

Pre-specify primary outcomes and models. Use fish/tank—not frames—as the independent unit unless the design justifies otherwise. Account for repeated measures, batch/tank effects, multiplicity, missingness, and distributional assumptions. Report effect sizes and confidence/credible intervals, not only p-values.

## Publication-readiness assessment

| Area | Current status | Readiness |
|---|---|---|
| Algorithm description | Basic method can be reconstructed from code | Partial |
| Data provenance | Input name mismatch; no manifest/checksum/subject metadata | Not ready |
| Tracking validation | No manual truth or quantitative error | Not ready |
| Physical calibration | Absent | Not ready for physical locomotor claims |
| Behavioral definitions | Custom, framewise, uncited thresholds | Not ready |
| Stress construct validity | No controls or external validation supplied | Not ready |
| Replication/design | Only one unlabelled run available | Not ready |
| Statistics | None implemented | Not ready |
| Reproducibility | Hardcoded paths, fixed outputs, broken portable environment | Not ready |
| Figures/QC | Descriptive figures exist; no confidence/error/QC panels | Partial prototype |

**Overall assessment:** proof-of-concept / exploratory prototype. It may support methods development after correction and validation, but it does not presently support a publication-level biological conclusion.

## Verified facts versus conclusions that must not be made

| Safe statement | Unsafe statement from current evidence |
|---|---|
| The algorithm labelled 99.57% of valid detected frames as Bottom. | The fish was definitively highly stressed because it stayed at the bottom. |
| The rule produced a score of 75. | Stress was measured as 75/100. |
| The centroid rule generated 367 threshold-crossing episodes. | The fish made 367 biologically verified escape darts. |
| 1,336 frames met the <15 px/s detector rule. | The fish froze for 53.44 s. |
| The first algorithmic Top label occurred at 0.03 s. | The fish entered the top after 0.03 s. |
| The second half had fewer Top-labelled frames than the first. | The fish failed to habituate. |

## Important unanswered research questions

1. What species, life stage, subject IDs, sample size, treatment/control structure, and experimental hypothesis are involved?
2. Where are the other two experiment folders, and are they subjects, conditions, trials, or software versions?
3. Does the available video begin before or after acclimation, and what event defines time zero?
4. Is the first 2.73 s usable, or is it detector/camera setup time?
5. What tank region is biologically valid, and why should the image midpoint represent the top/bottom boundary?
6. What physical scale converts pixels to centimetres or body lengths, including perspective/refraction correction?
7. What operational duration and movement threshold define freezing for this species and assay?
8. How should a dart/erratic bout be defined and separated from tracking jumps?
9. How accurate is the tracker against blinded manual annotations across all zones and behaviors?
10. What independent evidence will validate any claim about stress or anxiety?
11. What is the independent statistical unit, and how will tank/cohort/repeated-measure effects be handled?
12. Were thresholds selected before inspecting outcomes, and will sensitivity analyses be preregistered?
