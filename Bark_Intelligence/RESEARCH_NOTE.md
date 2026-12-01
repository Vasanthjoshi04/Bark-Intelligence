# Bark Intelligence Collar — Research Note

*Cozmo AI take-home assignment | Stage 1: Research*

## 1. WHY DOGS BARK — AND WHAT AUDIO CAN TELL US

**Dogs bark in several contexts** Common contexts include disturbance/territorial alerting (for example, a doorbell or unfamiliar person), isolation or separation, play, social interaction, fear/arousal and attention seeking. These are context labels, not fixed meanings: the same dog may bark for different reasons, and a bark alone rarely proves intent.

**Acoustic differences are measurable, but probabilistic** Yin and McCowan (2004) analysed 4,672 barks from 10 dogs in disturbance, isolation and play situations. Disturbance barks were more often harsh, lower-frequency and less modulated; isolation/play barks were more often tonal, higher-pitched and modulated. Disturbance barks also tended to be longer and repeated more rapidly. The authors found context-related subtypes even within individual dogs, but the sample was small and covered only three situations [1].

**Features worth measuring** Fundamental frequency/pitch, duration, amplitude and its modulation, spectral shape/tonality, MFCC or log-Mel features, and inter-bark interval are useful candidate features. They describe the signal; none is a direct emotion or intention detector. Breed, body size, individual identity, microphone distance, room acoustics and background noise can all change the measurements.

**Research implication** Treat 'bark vs non-bark' as the first objective. Do not start by forcing every event into alert/play/frustration/attention labels. Later context inference should combine audio with motion, time, location and video, and retain an 'unknown/ambiguous' option.

## 2. WHAT MACHINE LEARNING HAS ACHIEVED

**Classical supervised learning** Molnár et al. (2015) compared Naive Bayes, classification trees, k-nearest neighbours (KNN) and logistic regression on barks from eight Mudi dogs across seven situations. Their best reported KNN approach achieved 55.50% context classification, 67.63% individual identification, 85.13% sex classification and 80.25% age-group classification using cross-validation [2]. These are task-specific results from a small, single-breed cohort—not expected performance for unseen dogs in homes.

**Deep learning** Gómez-Armenta et al. (2024) analysed 19,643 barks from 113 dogs of different breeds, ages and sexes, using deep neural networks and alternative acoustic representations for identity, breed, age, sex and context tasks. The authors describe improved results over earlier work but explicitly caution that the method is not yet ready for ethological practice [3]. The abstract does not provide one universal accuracy figure; report per-task metrics only after consulting the full paper.

**How much to trust reported scores** The studies establish that bark recordings contain information about caller and context. However, cross-validation can overstate real-world performance if recordings from the same dog/session occur in both train and test sets. For this prototype, split by dog and/or original recording source, then test on unseen environments and everyday confounders. Report precision, recall, F1 and a confusion matrix—not accuracy alone.

**Model direction for the prototype** Benchmark a pretrained general audio model (for example, YAMNet/PANNs) against a compact CNN trained on log-Mel spectrograms. Fine-tune only if the available labelled data supports it. Keep the first deployed model binary (bark/non-bark); context classification is a later, higher-risk experiment.


---


## 3. COMMERCIAL PRODUCTS — WHAT THEY DO AND WHERE THEY STOP

**Tractive DOG 6** GPS/activity tracker with a bark-monitoring feature. Tractive says the tracker measures changes in sound level, does not record audio, and builds a baseline to show whether barking is lower, normal or higher than usual [4]. Useful precedent for low-power wearable monitoring, but it does not preserve the bark waveform or identify the environmental trigger.

**Furbo Dog Camera 360** Provides barking alerts, sensitivity and notification-frequency controls, and event recording/video history [5]. This shows the value of a home camera as a capture point. The product documentation describes alerts and recordings, not a validated causal explanation of why a dog barked.

**Petcube Care** Offers audio detection for dog barks/cat meows and visual detection of pets/people, with push alerts and automatic video recording; additional activity-event recognition is available on supported plans [6]. This is a useful multimodal commercial reference, but its consumer event labels should not be mistaken for independently validated behavioural ground truth.

**Gap for this assignment** The opportunity is to join wearable-side event timing, GPS and motion with synchronised home audio/video, then let a human label the likely trigger. The differentiator is a traceable context dataset and honest evaluation—not merely another notification.

## 4. LABELLED AUDIO SOURCES WITHOUT OWNING A DOG

**AudioSet — Bark** Google's ontology lists 2,632 videos and about 7.3 hours for the Bark class [7]. Broad source diversity is useful for pretraining/baselines. Limitation: labels are clip-level/weak labels rather than precise bark boundaries or behavioural causes; YouTube availability and reuse rights must be checked.

**FSD50K** Open, human-labelled Freesound dataset: 51,197 clips across 200 classes; the Bark class contains 536 clips [8]. Useful for a reproducible labelled positive/negative pool. Limitation: modest bark count, varied recording quality, and no reliable dog identity or behavioural-context labels. Check each clip's Creative Commons terms.

**UrbanSound8K** 8,732 short urban-sound excerpts across 10 classes, including dog_bark and children_playing [9]. Useful for environmental negatives and baseline benchmarking. Limitation: clips are short and not designed for canine behaviour; its dog-bark class is not a representative household dataset.

**Collection and labelling plan** Use public datasets to bootstrap a binary classifier, retaining source ID, licence, label and original recording metadata. Add controlled negative clips (door slam, vacuum, cough, child shouting, TV, doorbell) and varied bark recordings. For the required 100-event set, annotate event start/end, dog-bark confidence, source recording, environment and (only when observable) trigger. Two-pass review or a second annotator should resolve uncertain labels.

## 5. SURPRISING FINDING — AND HOW IT CHANGES THE PLAN

**Finding** A commercial GPS collar can monitor barking without recording any audio: Tractive DOG 6 uses sound-level changes and a learned baseline [4]. 'Bark monitoring' therefore does not necessarily mean bark recognition or contextual understanding.

**Design consequence** Use audio as the primary evidence for bark detection; use the wearable IMU/GPS to describe what the dog was doing and where; use the home base station to capture surrounding sound/video. Keep the system's output at the level of evidence-backed candidate triggers (for example, 'doorbell occurred 2 seconds before bark'), not claims about the dog's subjective intention.

## REFERENCES

**[1]** Yin, S. & McCowan, B. (2004). Barking in domestic dogs: context specificity and individual identification. Animal Behaviour, 68(2), 343–355. https://doi.org/10.1016/j.anbehav.2003.07.016

**[2]** Molnár, C. et al. (2015). Comparing supervised learning methods for classifying sex, age, context and individual Mudi dogs from barking. Animal Cognition. https://pubmed.ncbi.nlm.nih.gov/25308549/

**[3]** Gómez-Armenta, J. R. et al. (2024). Automatic classification of dog barking using deep learning. Behavioural Processes, 218, 105028. https://doi.org/10.1016/j.beproc.2024.105028

**[4]** Tractive Help Centre. Bark Monitoring: How-To Guide (DOG 6). https://help.tractive.com/hc/en-us/articles/19501861907090-Bark-Monitoring-How-To-Guide

**[5]** Furbo Help Centre. Set Barking Alert (Dog Camera 360). https://help.furbo.com/hc/en-gb/articles/17469702997657-Set-Barking-Alert

**[6]** Petcube Support. Smart Alerts. https://petcube.com/support/article/petcube-smart-alerts/

**[7]** Google AudioSet. Bark class statistics. https://research.google.com/audioset/dataset/bark.html

**[8]** Fonseca, E. et al. (2022). FSD50K: An Open Dataset of Human-Labeled Sound Events. IEEE/ACM TASLP, 30, 829–852. https://doi.org/10.1109/TASLP.2021.3133208. Dataset: https://fsannotator.upf.edu/fsd/release/FSD50K/

**[9]** Salamon, J., Jacoby, C. & Bello, J. P. (2014). A Dataset and Taxonomy for Urban Sound Research. ACM Multimedia. https://urbansounddataset.weebly.com/urbansound8k.html