# Stage 3 measured test report — fill only with observed data

## Build identification
Firmware commit/version:  
ESP32-S3 board/module revision:  
Mic breakout and PDM pin mapping:  
BMI270 board/address:  
GNSS module/antenna:  
Battery make/capacity/age:  
Pi model/OS, mic, camera:  
Test date and ambient temperature:  

## Held-out audio detection
Dataset version/hash:  
Split method (dog/session):  
Held-out bark events:  
Held-out non-bark clips:  
TP: ___ FP: ___ TN: ___ FN: ___  
Precision TP/(TP+FP):  
Recall TP/(TP+FN):  
F1:  
Confusion matrix [[TN,FP],[FN,TP]]:  
Threshold/model version and limitations:  

## Everyday sound false positives
| Sound | Trials | False triggers | False-positive rate | Notes |
|---|---:|---:|---:|---|
| Door slam | | | | |
| Vacuum | | | | |
| Human cough | | | | |
| Child shouting | | | | |
| Television | | | | |
| Panting / tags / traffic | | | | |

Also report false alarms per hour over a representative household recording.

## Battery (minimum four hours)
Duration:  Start/end voltage or SoC:  Average current:  Capacity consumed (mAh):  GNSS duty cycle:  Wi-Fi duty cycle:  Bark count:  Temperature:  Reboots/throttling:  Extrapolated runtime (mark as estimate):

## GPS against known route
Reference route/source:  Number of valid fixes:  Fix availability:  Median horizontal error (m):  95th percentile error (m):  Maximum error (m):  Urban-canyon/open-sky notes:  
Calculate coordinate error against a reference track/known points; HDOP is not ground-truth accuracy.

## Home capture
Events received:  Audio clips saved:  Audio coverage:  Video attempts/successes:  Measured collar/Pi clock offset:  Missing clips and causes:  Confirm pre/post roll:

## Failure log — minimum three real failures
| # | What broke / observed | Root-cause hypothesis | Change made | Retest evidence |
|---|---|---|---|---|
| 1 | | | | |
| 2 | | | | |
| 3 | | | | |

## Conclusion
Separate demonstrated functionality from unverified targets. Do not claim emotion/intent recognition from bark audio alone.
