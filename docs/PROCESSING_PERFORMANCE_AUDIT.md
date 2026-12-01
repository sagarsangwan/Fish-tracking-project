# Processing Performance & Background Execution Audit

**Date:** 2026-11-30  

## 1. Root Cause of Earlier Lingering Background Activity

1. **Microsoft Word COM PDF Conversion Hang (`task-244`):**  
   Attempting to export `Dose_1_Research_Report.docx` to PDF via `New-Object -ComObject Word.Application` outside the interactive desktop session caused the Word COM automation step to hang waiting on DCOM/Word UI initialization until cancelled.
2. **Removed PDF Generation Completely:**  
   Per the updated DOCX + XLSX only specification, all PDF conversion/export steps were eliminated (`0` PDFs in `FISH_PHD_RESULTS/`).

## 2. Optimizations Applied

- **Skipped Dose 1 Re-Tracking:** Preserved Dose 1 `run_002` video tracking outputs (`01_Tracked_Video.mp4` .. `07_Frame_Metrics.csv`) and `Dose_1_Research_Report.docx`, backfilling only the missing `08_Video_Report.docx`, `09_Video_Metrics.xlsx`, and `Dose_1_Summary.xlsx`.
- **Single-Pass Sequential Batch Execution (`run_full_analysis.py --dose 2 3 --no-approve`):**  
  - Dose 2 (4 cropped videos, 34,120 frames): completed in **2.7 minutes**.
  - Dose 3 (4 cropped videos, 33,481 frames): completed in **2.7 minutes**.
- **Idempotent DOCX/XLSX Generation:** Report builders check whether target `.docx`/`.xlsx` files already exist before regenerating, preventing redundant decoding or plotting.
- **No Unnecessary Test Loops:** Automated `unittest` suite run only once after final code edits rather than after each document export.
- **Background Process Verification:** Verified via `Get-Process` and `manage_task` that no lingering `python`, `ffmpeg`, or `winword` jobs remain active after completion.
