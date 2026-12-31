# Final 21-Video Analysis Verification Report

## 1. Execution & Process Audit
- **Project Root:** `F:\neha phd fish tracking project`
- **Analysis Mode:** `PRE_CROPPED_VIDEO` (`zone_divider_y = frame_height // 2`; `TOP` if `y < zone_divider_y`, `BOTTOM` if `y >= zone_divider_y`, `UNKNOWN` during warmup or missing detection)
- **Active Background Tasks at Sign-Off:** `0` (`manage_task` list empty; `Get-Process` checked clean)
- **Prior Valid Work Reused:** Dose 1, Dose 2, and Dose 3 tracking runs (`run_002`, 4 videos each = 12 videos) were verified and reused without re-tracking; all 9 newly added Control videos (`NTT videos Control Group/`) were processed cleanly under `.fish_phd_internal/Control_Group/` (`run_001`).
- **Source Video Integrity:** All 21 source `.mp4` files remain unmodified and match their recorded SHA-256 digests.

## 2. Automated Verification Summary
Verified via `verify_21_videos.py` across all 21 recordings, 4 group packages, and `Final_Conclusion/`:
- **Total Files in `FISH_PHD_RESULTS/`:** `235`
- **PDF Count in `FISH_PHD_RESULTS/`:** `0`
- **JSON Count in `FISH_PHD_RESULTS/`:** `0`
- **Verification Errors:** `0`
- **Unit Test Suite:** `.\.venv\Scripts\python.exe -m unittest discover -s tests -v` — **43 tests ran in 44.261s, `OK` (0 failures, 0 skipped)**

Checks enforced on every single one of the 21 videos:
1. Source `.mp4` existence and exact SHA-256 match against internal run metadata.
2. Presence and non-zero size of all 10 per-video deliverables (`01_Tracked_Video.mp4`, `02_Spatial_Heatmap.png`, `03_Swimming_Trajectory.png`, `04_Swimming_Speed.png`, `05_Zone_Occupancy.png`, `06_Behavior_Dashboard.png`, `07_Frame_Metrics.csv`, `08_Video_Report.md`, `08_Video_Report.docx`, `09_Video_Metrics.xlsx`).
3. Output MP4 opens via `cv2.VideoCapture` with identical width, height, and frame count to the source recording.
4. `07_Frame_Metrics.csv` row count matches source frame count; every detected centroid lies within `[0, width] x [0, height]` and strictly satisfies `zone = TOP` (`y < height // 2`) or `zone = BOTTOM` (`y >= height // 2`); warmup and undetected frames use `UNKNOWN`.
5. `09_Video_Metrics.xlsx` opens cleanly with 4 sheets (`BEHAVIORAL SUMMARY`, `FRAME-LEVEL DATA`, `CHARTS`, `METHODS AND LIMITATIONS`) and `4` embedded openpyxl charts.
6. `08_Video_Report.docx` opens cleanly with `5` embedded `inline_shapes`.

## 3. Verified Source Fingerprints & Per-Video Integrity Table (21 Videos)

| Group | Video ID | Source Filename | Resolution (WxH) | Divider Y | FPS | Frames | CSV Rows | Source SHA-256 |
|---|---|---|---:|---:|---:|---:|---:|---|
| Control | Video_001 | `video (1).mp4` | 924x428 | 214 | 29.9895 | 9027 | 9027 | `c5e6378b929751de5170dfd9c00b8303bf7823955ce548e873708a8cd0355c19` |
| Control | Video_002 | `video (2).mp4` | 876x414 | 207 | 25.4826 | 7755 | 7755 | `0357d8f87301b6f8e82cdd0f455eb69f76cedd57a25b07edbb1fbddab343c4bf` |
| Control | Video_003 | `video (3).mp4` | 790x360 | 180 | 25.6381 | 7705 | 7705 | `2c8ea6f43ac5077193fd050788248bfd12de2c4fdb746cadf9c0b68aa3599e44` |
| Control | Video_004 | `video (4).mp4` | 670x328 | 164 | 20.5023 | 6182 | 6182 | `e42495301e083df72feb0db04b41b7ac3b5d1a8ac529cb466a4bc12f10e0980d` |
| Control | Video_005 | `video (5).mp4` | 678x320 | 160 | 23.3533 | 7039 | 7039 | `0906be657fdc58a53c412738f15d6d272572e17e6b865b12bc755d90be5ff9ea` |
| Control | Video_006 | `video (6).mp4` | 704x326 | 163 | 24.9122 | 7516 | 7516 | `62b708178f5dd644f14849c607f463f1aa56946ef677eb7accb527bc9ca68cf0` |
| Control | Video_007 | `video (7).mp4` | 694x340 | 170 | 24.5649 | 7424 | 7424 | `78bfc842bc74e6242a6c7bc0e164d36fada08190b640570479f1f12076bb256d` |
| Control | Video_008 | `video (8).mp4` | 676x350 | 175 | 24.5280 | 7384 | 7384 | `5db702bd3dfef2ad58daa5b32a93d8c8d0896351d3d0396eaae19f084bfef3c4` |
| Control | Video_009 | `video (9).mp4` | 686x354 | 177 | 25.7045 | 7735 | 7735 | `a7576a8c6d3d4f18dad179bac5ad08600b1b9f2a6487481a8fcb866589040c9e` |
| Dose 1 | Video_001 | `1st_Dose_video (1)~2.mp4` | 700x360 | 180 | 29.9965 | 9004 | 9004 | `fe74e7cb457bd18d0814198c4a6cf94bc4e8f479771b6ff8c252e502d316716e` |
| Dose 1 | Video_002 | `1st_Dose_video (2)~2.mp4` | 678x352 | 176 | 29.9948 | 9289 | 9289 | `2ff8647b21f14c41f14e1e12e82407e1390fb1dc9e2fe59dd9f11e9c098bc44d` |
| Dose 1 | Video_003 | `1st_Dose_video (3)~2.mp4` | 688x364 | 182 | 29.9395 | 9270 | 9270 | `2e894cfc6609ff09a74bdc5e757ebc9ffa03659e56d13d4a13fab2ada31688b4` |
| Dose 1 | Video_004 | `1st_Dose_video (4)~5.mp4` | 690x370 | 185 | 29.5089 | 9169 | 9169 | `192d3b2b9b7a3a84ecf4a4714ca6d260ed81663361c9cb12bacac72602e5f375` |
| Dose 2 | Video_001 | `2nd_dose_video (1)~3.mp4` | 658x330 | 165 | 29.8004 | 9691 | 9691 | `9502c14817db9b50c981d9bd6be797d9fa547f00d988dc2fb7e289f5057bfa4c` |
| Dose 2 | Video_002 | `2nd_dose_video (2)~2.mp4` | 654x342 | 171 | 27.4625 | 8239 | 8239 | `98ab370b5dcb1d770cf93dee3e1df3a5949676cd5456858b76b01a553ec19bde` |
| Dose 2 | Video_003 | `2nd_dose_video (3)~2.mp4` | 650x344 | 172 | 29.6306 | 8874 | 8874 | `cc70e0b69d52ec66bcd583103c1648c6bc711f41557e05da672d547aaa7bb3b5` |
| Dose 2 | Video_004 | `2nd_dose_video (4)~2.mp4` | 646x310 | 155 | 24.2825 | 7316 | 7316 | `b0c91bb2080d0b17bed931e53e67dd3bd18657b543aa74972ed9908ad9e48fdd` |
| Dose 3 | Video_001 | `3rd_dose_video (1)~2.mp4` | 668x328 | 164 | 28.6349 | 7733 | 7733 | `2fb3160d7633a53b90ed9adad7c281b39c7f6a9f0a0248bc12f64a06cac0dbbc` |
| Dose 3 | Video_002 | `3rd_dose_video (2)~2.mp4` | 700x350 | 175 | 28.8482 | 8681 | 8681 | `3d5c428425fc03476b96e435fb30f595b7ed61d5190971208f06f1cca8f1dcdf` |
| Dose 3 | Video_003 | `3rd_dose_video (3)~2.mp4` | 708x358 | 179 | 28.4867 | 8550 | 8550 | `bfd1caa2a148dfba6b605fb511b7077809615e69f2f5a7e271da3a0d4b829bc2` |
| Dose 3 | Video_004 | `3rd_dose_video (4)~3.mp4` | 676x306 | 153 | 28.7375 | 8517 | 8517 | `74854920f304302ae6814a12b1bf1cbb64d226cb3f6d13f6ec12e4fd1edaac8c` |

## 4. Group & Final Conclusion Deliverable Verification
- **Control Group (`FISH_PHD_RESULTS/Control_Group/`):** `Control_Summary.xlsx` (5 sheets, 5 charts), `Control_Research_Report.docx` (37 embedded `inline_shapes`), `Control_Dashboard.png`.
- **Dose 1 (`FISH_PHD_RESULTS/Dose_1/`):** `Dose_1_Summary.xlsx` (5 sheets, 5 charts), `Dose_1_Research_Report.docx` (22 embedded `inline_shapes`), `Dose_1_Dashboard.png`.
- **Dose 2 (`FISH_PHD_RESULTS/Dose_2/`):** `Dose_2_Summary.xlsx` (5 sheets, 5 charts), `Dose_2_Research_Report.docx` (17 embedded `inline_shapes`), `Dose_2_Dashboard.png`.
- **Dose 3 (`FISH_PHD_RESULTS/Dose_3/`):** `Dose_3_Summary.xlsx` (5 sheets, 5 charts), `Dose_3_Research_Report.docx` (17 embedded `inline_shapes`), `Dose_3_Dashboard.png`.
- **Final Conclusion (`FISH_PHD_RESULTS/Final_Conclusion/`):**
  - `01_Control_vs_All_Doses.xlsx`: 10 sheets (`All Video Results`, `Group Summary`, `Control vs Dose 1`, `Control vs Dose 2`, `Control vs Dose 3`, `Dose Progression`, `All Groups Charts`, `Original Research Metrics`, `QC and Missing Data`, `Methods and Validation`), 5 charts.
  - `02_Final_Research_Report.docx`: 13 embedded `inline_shapes`.
  - Visual figures inspected and verified: `03_Control_vs_Dose1.png`, `04_Control_vs_Dose2.png`, `05_Control_vs_Dose3.png`, `06_All_Groups_Comparison.png`, `07_Tracking_Quality_Comparison.png`.

## 5. External Cloud Integrations Status
- `gdocs` plugin (`google` OAuth2 provider): **Not connected** (authentication required by user via Plugins Manager). `gdrive` / `gsheets` are not installed/connected in this environment. All final tables, charts, and research narratives are delivered cleanly in local `.xlsx` and `.docx` files inside `FISH_PHD_RESULTS/`.
