# KATHAN AI Video Intelligence

Find **when people and vehicles appear** in CCTV footage, then open the original video at that exact moment.

Stage 1 is built: person and vehicle detection, tracking, timestamps, search, playback, clips and review.

Stage 2, step 1 is built: **vehicle target search**. An investigator describes a target vehicle with a
reference photo and/or a registration number, and KATHAN lists *possible* appearances in the analysed footage:
registration matches (from number-plate reading) and visually similar vehicles, shown separately and each
with its own measure. See [section 5](#5-stage-2-vehicle-target-search). Vehicles do not have to stop: the plate
of every tracked vehicle is read from several frames and combined character by character, with each frame's
evidence shown and *Insufficient visual evidence* reported instead of a guess. See
[section 5a](#5a-moving-vehicles-multi-frame-plate-reading) for how, and for what it can and cannot read (measured).

Reference **person** (face) search, reference **object** search and cross-camera re-identification are the
next steps and are **not built yet**. The page says so, and never shows a result that was not computed.

**The investigator makes every identification and decision. The AI only lists possible matches, with the
evidence for each.**

Everything runs on your own computer. No video or photo is sent to any outside service.

---

## 1. How it works

```
 Browser (AI Video Intelligence page)
     │  upload, start analysis, search, play, review
     ▼
 backend (FastAPI)  ──────►  PostgreSQL  ◄──────  video-worker (new Docker service)
   - permissions               - video_jobs           - takes queued jobs
   - search results             - video_appearances     - checks SHA-256 of the original
   - plays the video            - video_detections      - FFmpeg: reads metadata
                                - video_workers         - OpenCV: reads frames one by one
                                - audit_logs            - YOLO26 + ByteTrack: detects and tracks
                                                       - saves thumbnails, timestamps, boxes
                                                       - makes a playable copy if needed (AVI, MKV…)
                                                       - checks SHA-256 again at the end
```

* A video is ordinary **evidence** (Evidence Vault, category "CCTV / video"): stored once, SHA-256 hashed,
  chain of custody, versions and owner approval all work as before. Formats: MP4, MOV, AVI, MKV, up to 2 GB.
* Analysis is a **job** in the database. The page shows the worker's real stage, frames read and analysed,
  a percentage only when the file reports its frame count, and time left only after the speed has been measured.
* The worker reads every frame but analyses about **5 per second** (configurable). Each analysed frame gets
  bounding boxes and a **tracking ID** from ByteTrack. A tracking ID only links one object across frames
  of *this* analysis. It is **not an identity**.
* Consecutive sightings of one track form an **appearance** (a new one starts if it is unseen for more than 2 s).
  Each appearance stores its first and last frame number, video time, highest and mean confidence, the box
  of every analysed frame, a cropped thumbnail and a full-frame image.
* **Three kinds of time are kept apart:**
  1. *Video time*: seconds from the start of the file, read from each frame's own timestamp.
  2. *Recorded date and time*: only if an investigator entered the camera's recording start. Then it is
     recording start + video time. It is **not** read from the on-screen camera clock (that needs OCR, next stage).
  3. *Processing time*: when the analysis ran.
* The original file is opened read-only. Thumbnails, playable copies and clips are new files next to it
  (`storage/cases/<case>/video/<job>/`). Its SHA-256 is checked before and after every job, and the job
  is refused if it no longer matches the hash recorded at upload. A hash shows the file has not changed
  since upload; it does not prove the footage was authentic before upload.
* **Permissions** are checked on the server: viewers can search and watch; analysts and above can start
  analyses, review appearances and cut clips; people outside the case get "not found". Thumbnails,
  clips and boxes are only served to case members.
* **Audit log**: analysis requested / completed / failed / cancelled, every review decision (with note,
  before and after), clip requested and downloaded (with the clip's SHA-256). Filter "AI video intelligence".
* **Recovery**: the worker writes a heartbeat every 5 s. If it crashes, the job's heartbeat goes stale and
  the job is restarted from the beginning (partial results are removed first), at most 3 times. Stopping
  the worker normally (`docker compose stop`) puts its job back in the queue.

### Models and libraries

| Part | Used | Why |
|---|---|---|
| Detector | Ultralytics **YOLO26n** (`yolo26n.pt`, COCO classes person, bicycle, car, motorcycle, bus, truck) | Fastest current YOLO on CPU; s / m sizes selectable |
| Tracker | **ByteTrack** (in Ultralytics) | Keeps IDs through short occlusions; uses low-confidence boxes too |
| Video | **FFmpeg 7.1** + **OpenCV 5.1** | Metadata, frame-accurate timestamps, playable copies, clips |
| Runtime | **PyTorch 2.16 (CPU)** in Docker | Docker on a Mac cannot use the Apple GPU (MPS) or Neural Engine |

**Licence:** Ultralytics YOLO is **AGPL-3.0**. Fine for development and demonstrations; review licensing
(or swap the detector, see `backend/app/video/detector.py`) before any commercial deployment.

Ultralytics' anonymous usage reporting is switched off by the worker (`sync=False`).

---

## 2. Install and start (macOS, Apple Silicon)

Docker Desktop is the only requirement.

```bash
cd ~/KATHAN
docker compose up -d --build          # first build of the video-worker downloads about 2.5 GB
docker compose logs -f video-worker   # wait for "Video worker ... ready"  (Ctrl+C to stop watching)
```

Open http://localhost:5173 → **AI Video Intelligence** in the sidebar.

The model file (`yolo26n.pt`, 5.5 MB) downloads by itself the first time the worker starts. To download
it, or the larger models, yourself:

```bash
docker compose run --rm video-worker python -m app.video.models download              # yolo26n.pt
docker compose run --rm video-worker python -m app.video.models download yolo26s.pt
docker compose run --rm video-worker python -m app.video.models list
```

Weights are kept in `video_models/` (not in Git).

To run KATHAN **without** the video worker (e.g. on a slow laptop):

```bash
docker compose up -d db backend frontend
```

### Settings (optional, in `.env`)

| Variable | Default | Meaning |
|---|---|---|
| `VIDEO_MODEL` | `yolo26n.pt` | Default model |
| `VIDEO_SAMPLE_FPS` | `5` | Frames analysed per second of video |
| `VIDEO_IMAGE_SIZE` | `960` | Detector input size (640 faster, 1280 finds smaller people) |
| `VIDEO_TRACK_SECONDS` | `3` | How long a hidden object keeps its tracking ID |
| `VIDEO_GAP_SECONDS` | `2` | Unseen longer than this starts a new appearance |
| `MAX_VIDEO_MB` | `2048` | Largest video upload |

Investigators can also choose frames per second, model and detector size per analysis (Settings button).

---

## 3. Using it

1. Upload the CCTV file (AI Video Intelligence → Upload, or the Evidence Vault). Enter the camera ID, location
   and, if known, the recording start time.
2. Choose **Analyse video**. Watch the stages; you can leave the page.
3. Choose **Person** or **Vehicle** (and a vehicle type). Narrow by video time, confidence or review status.
4. **View footage** opens the video at the appearance with the boxes drawn on it. Step frame by frame, play
   from 10 s before, and **Extract** a clip (a new MP4; the original is unchanged).
5. **Confirm / Requires review / Reject** with a note. Confirming means "correct and relevant detection".
   It never identifies who the person is.

---

## 4. Benchmarks and dataset tests

Test footage is **never** uploaded as evidence. Keep it in `video_testdata/` (not in Git), with ground truth
in separate files. The benchmark reads the file directly and writes reports; it does not touch the database.

```bash
# Speed and what was found, for one video or every video in a folder:
docker compose run --rm -v "$PWD/video_testdata:/data" video-worker \
  python -m app.video.benchmark run /data/mentors/ --md /data/reports/mentors.md --json /data/reports/mentors.json

# With an event list for real CCTV (category,label,start_seconds,end_seconds,note):
docker compose run --rm -v "$PWD/video_testdata:/data" video-worker \
  python -m app.video.benchmark run /data/mentors/cam1.mp4 --gt-events /data/mentors/cam1_events.csv --exhaustive

# MOTChallenge datasets (box for every person in every frame):
docker compose run --rm -v "$PWD/video_testdata:/data" video-worker \
  python -m app.video.benchmark mot-video /data/mot16/train/MOT16-04 /data/mot16/videos/MOT16-04.mp4
docker compose run --rm -v "$PWD/video_testdata:/data" video-worker \
  python -m app.video.benchmark run /data/mot16/videos/MOT16-04.mp4 --gt-mot /data/mot16/train/MOT16-04/gt/gt.txt
```

Options: `--model`, `--image-size`, `--sample-fps`, `--min-visibility` (MOT), `--tolerance` (events).

**For the mentors' footage:** for each video, write down when the person or vehicle they ask about is visible
(an events CSV). `event_recall` then says how many of those moments KATHAN found, and `first_reported_at` how
close its timestamp was. With `--exhaustive` (every person/vehicle listed) you also get precision.
No accuracy figure is produced without such annotations.

The model was **not trained** on any of this footage (the official COCO weights are used as they are),
so there is no train/test overlap.

### Measured on 22 Dec 2026 (MacBook Air M5, Docker, CPU only)

Person detection against MOT16 human annotations (fixed cameras, 1920×1080, 30 fps; 5 frames analysed per
second; IoU ≥ 0.5; people at least 25 % visible):

| Settings | Speed vs real time | MOT16-02 P / R / F1 | MOT16-04 P / R / F1 | MOT16-09 P / R / F1 |
|---|---|---|---|---|
| yolo26n, 640 px | 3.1–3.3× | 91 / 40 / 55 % | 91 / 30 / 45 % | 86 / 75 / 80 % |
| **yolo26n, 960 px (default)** | **1.8–1.9×** | 86 / 53 / 66 % | 89 / 49 / 63 % | 90 / 82 / 86 % |
| yolo26n, 1280 px | 1.1× | 88 / 59 / 71 % | 85 / 65 / 74 % | 89 / 84 / 86 % |
| yolo26s, 960 px | 0.7× | 86 / 63 / 73 % | 91 / 53 / 67 % | 87 / 85 / 86 % |
| yolo26s, 1280 px | 0.4× | 85 / 63 / 72 % | 87 / 68 / 76 % | 82 / 86 / 84 % |

Recall is per analysed frame. Most misses are small, distant or partly hidden people in crowds (MOT16-04 is a
busy street filmed from high up). A person who stays in view for a few seconds is seen in many frames, so
the chance of missing their *appearance* entirely is lower than these frame-level figures. This has not been
measured yet; the event-list evaluation on the mentors' footage will measure it.

Long videos through the real system (upload → queue → video-worker), default settings (yolo26n, 960 px, 5 frames/s).
The 10- and 20-minute videos were made by looping the 35-second MOT16-04 street scene and encoding it like a CCTV
recorder (1080p, 30 fps, H.264, 4 Mbit/s). They measure **speed only**: looped footage repeats the same people,
so their appearance counts say nothing about accuracy.

| Video | Frames read / analysed | Detection time | Speed vs real time | Peak memory | Original unchanged |
|---|---|---|---|---|---|
| 10 min, 1920×1080 | 18,002 / 3,001 | 5 min 14 s (9.6 analysed frames/s) | 1.9× | 806 MB | yes (SHA-256 before and after) |
| 20 min, 1920×1080 | 36,002 / 6,001 | 11 min 57 s (8.4 analysed frames/s) | 1.7× | 947 MB | yes |

The 20-minute run was also the crash test: the worker was killed mid-analysis, restarted, picked the job up again
after 60 s (attempt 2), discarded the partial results and finished. Searches on its 3,212 appearances answered in
20–30 ms. Its thumbnails took about 350 MB, as this is a very crowded scene.

Speed depends on the footage, the resolution and what else the computer is doing; these are measurements,
not promises.

See `video_testdata/reports/` on the computer that ran the tests for the full reports.

---

## 5. Stage 2: vehicle target search

### What it does

1. **AI Video Intelligence → Target search → New target.** Give a name and at least one of:
   * a **reference photo** of the vehicle (tick the box confirming you are authorised to use it), and/or
   * its **registration number** (e.g. `MH 12 AB 1234`; a partial number with `?` for unknown characters also works),
   * optionally colour, make/model and notes (for the investigator; colour is also compared as a hint).
2. The video-worker processes the photo **locally**: finds the vehicle (YOLO26), reads its plate if one is
   legible, and computes a visual description (an embedding). If a plate is read, you can use it as the
   registration with one click.
3. Tick the recordings to search and choose **Search footage**. Results come in two separate lists:
   * **Registration matches**: appearances whose plate reading matches the registration, marked
     *exact*, *close* (one or two characters that OCR often confuses, e.g. `0/O`, `8/B`) or *partial*
     (only part of the plate was legible). The plate crop and reading confidence are shown.
   * **Similar-looking vehicles**: ranked by visual similarity to the reference photo
     (high / medium / low, with the value). Similar appearance is **not** identification: many cars look alike.
4. **View footage** opens the original video at that moment with the box drawn. Mark each possible match
   **Target / Not target / Unsure** with a note. Confirmed matches are listed at the top.
5. **Search a registration number** (no target needed) searches all plate readings in the case. In the
   Videos tab, the search mode **Number plate** does the same for one video.

### How it works

During analysis (Stage 1 pipeline, unchanged), the worker keeps up to 12 sample crops of every vehicle
track (`VIDEO_SAMPLES_PER_TRACK`), the largest and most confident views, at up to 960 px. When an appearance
is complete it:

* reads the plate **from several frames** (see [5a](#5a-moving-vehicles-multi-frame-plate-reading)): the plate
  detector runs on every sample, OCR only on the best few, and the readings are combined character by
  character. A reading must fit an Indian registration format: state code, district, series, number; or the
  Bharat series `22 BH 1234 AB`. Status: *read*, *uncertain*, *partial* (no complete valid reading), or none;
* computes **DINOv2** embeddings of up to 3 samples, stored as vectors in PostgreSQL;
* estimates the dominant **colour** from pixel statistics (a hint only: lighting changes colours).

Everything is stored per appearance (`video_appearances.plate_*`, `video_plate_reads`, `video_embeddings`).
Targets and reviews are in `video_targets` and `video_target_reviews`. Migration `4ad29b1fd82e` only
**adds** tables and columns; Stage 1 data is untouched. Videos analysed before Stage 2 must be analysed again
to be searchable by target; the page says so for each such video.

Original evidence is never modified: reference photos are re-encoded copies (metadata removed) stored under
`storage/cases/<case>/video_targets/`, with the SHA-256 of the upload kept. Every target action is audited:
`video.target_created / updated / photo_replaced / deleted / reference_processed / searched`,
`video.plate_searched`, `video.target_match_reviewed`. Viewers can search; analysts and above create targets
and review; people outside the case get "not found".

### Models (all local, CPU)

| Part | Used | Licence |
|---|---|---|
| Plate detector | `yolo-v9-t-640-license-plate-end2end` (ONNX, 7.5 MB) via **open-image-models 0.6.0** | MIT |
| Plate OCR | **RapidOCR 3.10.1** (PP-OCR models, ONNX Runtime 1.32) | Apache-2.0 |
| Visual similarity | **DINOv2 ViT-S/14** (Meta, via `torch.hub`) | Apache-2.0 |
| Vehicle detection | YOLO26n (Stage 1) | AGPL-3.0 |

Weights download once into `video_models/plates` and `video_models/torch_hub` the first time the worker starts
with recognition on, then load from disk. No image is sent anywhere. Each part sits behind a small interface in
`backend/app/video/recognition.py` and can be replaced.

Settings (`.env`): `VIDEO_RECOGNITION=true` (set `false` for Stage 1 behaviour only), `VIDEO_SAMPLES_PER_TRACK=12`,
`VIDEO_PLATE_OCR_FRAMES=6`, `VIDEO_SAMPLE_MAX_SIDE=960`, `VIDEO_PLATE_EXTRA_FRAMES` (see 5a).

### Datasets used for testing, and their limits

| Dataset | What it is | Licence / access | Used for |
|---|---|---|---|
| **VIRAT Video Dataset, Ground 2.0** (Kitware) | Real fixed CCTV of car parks and streets, 1920×1080, with per-frame boxes and IDs for every vehicle | Free after accepting the VIRAT usage agreement (accepted by the project owner); **no redistribution** | Vehicle target retrieval in real CCTV |
| **Dataclusterlabs Indian number plates** (sample) | 47 real photographs of Indian vehicles, 25 plates with transcribed text | CC BY-NC-ND 4.0 | Plate detection + OCR on whole photos |
| **zenitsu09/indian-number-plate** (Hugging Face) | 1,709 real Indian plate crops with text (1,684 unique) | No licence stated; local evaluation only, never redistributed | Plate OCR accuracy |

Kept in `video_testdata/` (not in Git). **Limitations, stated plainly:**

* **No public CCTV video with readable Indian number plates was found.** Indian traffic video datasets
  (e.g. UVH-26, BMD-45) blur plates; others are gated or not released. VIRAT plates are too small to read.
  So **plate reading has been tested on photographs and plate crops, not on CCTV video**, and the plate
  results below do not prove CCTV plate retrieval. Real CCTV plates are usually smaller, blurrier and at
  steeper angles; expect lower accuracy. The mentors' footage is the way to measure it.
* VIRAT has no reference photos taken separately from the footage. The visual-similarity test uses a
  **different moment of the same vehicle in the same recording** as the reference (leave-one-out), which
  is easier than a phone photo of the vehicle.
* The plate-crop dataset has some wrong labels (e.g. a crop clearly showing `MH02DJ4903` labelled
  `MH02DJ8952`). They were not corrected, so the measured accuracy slightly understates the reader.
* No model was trained or fine-tuned on any of these datasets. Only the OCR pre-processing (padding and
  up-scaling of the plate crop) was chosen, using 300 crops; the other 1,384 are reported separately.

### Measured on 22 Dec 2026 (MacBook Air M5, Docker, CPU only)

**Plate reading on photographs** (Dataclusterlabs, 25 plates):

| Measure | Value |
|---|---|
| Plates found by the plate detector | 18 / 25 (72 %) |
| **Every character right** | **16 / 25 (64 %)** |
| Read as a valid registration | 18, of which 2 wrong (precision 89 %), both within a *close* match |
| Time per photo | 250 ms |

**Plate OCR on plate crops** (zenitsu09, 1,684 crops):

| Measure | All | 300 used to choose pre-processing | 1,384 not used |
|---|---|---|---|
| **Every character right** | **74.6 %** | 74.7 % | 74.6 % |
| Precision of valid readings | 85.2 % | 85.5 % | 85.2 % |
| Mean character accuracy | 93.7 % | | |
| Time per plate | 189 ms | | |

Of 1,474 crops read as a valid registration, 218 were wrong and 165 of those were within a *close* match. That
is why KATHAN shows *close* matches separately and does not present any plate match as identification.

**Re-finding a vehicle in real CCTV** (VIRAT, 4 recordings, 26 min in total, car parks and a street). For each
vehicle appearance whose labelled vehicle (VIRAT ground truth, matched by box overlap) appears more than once, that
appearance was used as the reference picture and all other vehicle appearances in the recording were ranked by
visual similarity. Relevant = the same labelled vehicle.

| Recording | Length | Vehicle appearances | Queries | Top-1 | In top 5 | In top 10 | In top 10, ≥ 30 s apart | Processing (with recognition) |
|---|---|---|---|---|---|---|---|---|
| VIRAT_S_000200_04 | 8 min 25 s | 66 | 19 | 32 % | 42 % | 68 % | no such queries | 3 min 21 s (2.5× real time) |
| VIRAT_S_000201_00 | 6 min 1 s | 68 | 27 | 67 % | 78 % | 81 % | 85 % (13) | 2 min 30 s (2.4×) |
| VIRAT_S_040000_09 | 6 min 10 s | 60 | 40 | 30 % | 63 % | 85 % | 31 % (16) | 2 min 52 s (2.2×) |
| VIRAT_S_040003_02 | 5 min 55 s | 42 | 25 | 24 % | 76 % | 92 % | 30 % (10) | 2 min 41 s (2.2×) |

Recognition (plate detection, OCR, embeddings) took 16–25 s of each run. No plates were read in any VIRAT
recording: the plates are only a few pixels high, so this is the expected result, not a fault.

How reliable is a similarity value on its own? All pairs of appearances, all four recordings:

| Similarity ≥ | Same-vehicle pairs | Different-vehicle pairs | Share that is the same vehicle | Same-vehicle pairs kept |
|---|---|---|---|---|
| 0.60 | 378 | 3,020 | 11 % | 92 % |
| 0.70 (*medium* from here) | 244 | 1,307 | 16 % | 60 % |
| 0.80 (*high* from here) | 110 | 281 | 28 % | 27 % |
| 0.85 | 76 | 112 | 40 % | 19 % |

**What this means:** visual similarity is good at *ranking*: the right vehicle is usually in the first ten
results, so an investigator reviews ten clips instead of the whole recording. It is **not** evidence of identity:
even above 0.85, most pairs were different vehicles (car parks are full of similar cars, and the same car looks
different when it turns or moves into shade). It is weakest when the reference was taken at a very different
moment (the "≥ 30 s apart" column). The high/medium bands were set from this table. A registration match, when
the plate is legible, is much stronger evidence, but it has only been tested on photographs (see the limitations above).

---

## 5a. Moving vehicles: multi-frame plate reading

A vehicle does not have to stop to be searchable by its registration number. Every tracked vehicle, moving or
not, has its plate read from **several frames**, and the readings are combined. What this can and cannot do was
measured (below). In short: it reads moving vehicles about as well as stationary ones **when the plate is sharp
in at least two or three frames**. It cannot read plates that motion blur, darkness or low resolution have
destroyed in every frame, and it then says so instead of guessing.

### How a moving vehicle's plate is read

1. **Samples.** While a vehicle is tracked (YOLO26 + ByteTrack, unchanged), its 12 best views are kept: large
   and confident boxes first. A box touching the edge of the picture ranks lower (the plate may be cut off).
   Optionally (`VIDEO_PLATE_EXTRA_FRAMES`), frames *between* two analysed frames are also used, with the
   vehicle's box interpolated from its neighbours (no extra detection).
2. **Plate detection on every sample** (cheap). Each plate found gets measures: size, sharpness (variance of
   the Laplacian at a fixed height), contrast, detector score, and whether it touches the image edge. In each
   frame, the most promising plate near the vehicle's centre is kept (not a neighbour's plate at the edge).
3. **OCR on the best frames only** (expensive): at most 6 per vehicle (`VIDEO_PLATE_OCR_FRAMES`), best first,
   stopping early when 3 frames read the same valid number without corrections. If a plate gives no valid
   reading, OCR is tried once more on a **contrast-enhanced** copy (CLAHE and mild sharpening). Enhancement only
   redistributes the contrast of recorded pixels. It cannot restore detail that blur or low resolution never
   captured, and an enhanced read is cross-checked against the other frames like any other.
   Perspective: PP-OCR already straightens each text line it finds (a perspective crop of the line's four
   corners). No separate plate-corner model is used.
4. **Character-level fusion** (`app/video/plates.py: fuse`). Readings with the most common layout
   (e.g. `LLDDLLDDDD`) are aligned position by position, one vote per frame. A character is **agreed** when at
   least 2 frames read it and it carries at least 60 % of the weight. A character that is not agreed is shown
   as `?` and **never filled in**. Readings of another length (a character dropped or added) count as dissent.
5. **Label.** These are rules chosen in advance, not calibrated probabilities:

| Label | Rule |
|---|---|
| **High-confidence candidate** | every character agreed, at least 3 frames, the weakest character won ≥ 75 % of the vote, ≤ 25 % dissent, at least 2 frames read the whole number, and the plate was not cut off at the image edge in every frame |
| **Possible match** | every character agreed (or a single clean, confident read) |
| **Uncertain reading** | frames disagree on some characters, or the plate touched the image edge in every frame |
| **Insufficient visual evidence** | no frame gave a valid registration |

A registration match gets one of the same labels: *High-confidence candidate* needs an **exact** match of a
high-evidence plate; exact or close matches of possible-evidence plates are *Possible match*; the rest,
including matches against a partly agreed reading such as `MH12AB1?34`, are *Uncertain reading*. Vehicles with
insufficient evidence are counted in the search ("cannot be matched or ruled out by plate"), never listed as matches.

### What the investigator sees

On each registration result and vehicle card: the label; **four separate scores**: vehicle detection, plate
detection, OCR and multi-frame agreement (model scores, not probabilities, and labelled so); how many frames
were combined; the reading character by character (green = agreed, `?` = not agreed, with each frame's vote
on hover); and **each frame's reading**: its plate image, time, raw OCR text, the formatted reading, scores,
sharpness and whether enhancement was used. **View footage** opens the original video at that moment; the
clip extraction, review, audit log and SHA-256 checks are unchanged.

New API: `GET /api/video/appearances/{id}/plate-reads` and `GET /api/video/plate-reads/{id}/image`, both
for case members only (an outsider gets the same answer as for an ID that does not exist). Migration
`9c4b7e2a1f58` only **adds** columns (`video_appearances.plate_evidence`, `plate_masked`, `plate_frames`,
`plate_frames_with_plate`, `plate_agreement`, `plate_characters`, `plate_detector_confidence`,
`plate_recovered`; `video_plate_reads.sharpness`, `contrast`, `quality`, `variant`, `used`, `crop_path`).
Videos analysed before must be analysed again to get the new evidence; their old readings still work in search.

| Setting (`.env`) | Default | Meaning |
|---|---|---|
| `VIDEO_SAMPLES_PER_TRACK` | `12` | Views of each vehicle searched for a plate |
| `VIDEO_PLATE_OCR_FRAMES` | `6` | Most frames OCR'd per vehicle |
| `VIDEO_SAMPLE_MAX_SIDE` | `960` | Longest side of a kept vehicle view, pixels |
| `VIDEO_PLATE_EXTRA_FRAMES` | `0` | Frames taken between two analysed frames as extra plate samples |

### Measured on 23 Dec 2026 (MacBook Air M5, Docker, CPU only)

**No public CCTV video of moving vehicles with readable Indian plates was found** (searched again for this
work). So the tests below use **real Indian plates with simulated motion**, plus real CCTV with unreadable
plates. They compare the reading methods on identical frames; they are **not** CCTV accuracy figures. The
command for measuring on real annotated footage (the mentors' recordings) is given at the end.

The "previous" method is the Stage 2 reading as committed before this change (whole-number vote over the
first 6 views by size), run on exactly the same frames.

**A. OCR and fusion on 100 real plate crops** (zenitsu09, only crops not used for any earlier choice), each made
into a 10-frame pass per condition: shrunk to CCTV plate sizes, moved sub-pixel per frame, smeared by motion,
noise and JPEG compression; plus a perspective turn, night (dark and noisy), partial cover or a cut-off edge.
Plate detector bypassed. Same 6-OCR budget for both methods.

| Condition (100 vehicles each) | One frame, read right | Previous: right / wrong | New: right / wrong | New: High-confidence right |
|---|---|---|---|---|
| stationary | 49 % | 66 / 10 % | 68 / 9 % | 54 of 56 |
| slow (1–3 px smear) | 40 % | 65 / 11 % | 63 / 8 % | 57 of 60 |
| fast (5–9 px smear) | 1 % | 9 / 3 % | 7 / 3 % | 1 of 2 |
| turning (0–40°) | 24 % | 49 / 12 % | 46 / 13 % | 33 of 34 |
| night | 4 % | 20 / 12 % | 21 / 6 % | 6 of 6 |
| low resolution (11–15 px plates) | 2 % | 12 / 6 % | 9 / 4 % | 5 of 5 |
| partly hidden (half the frames) | 20 % | 56 / 7 % | 54 / 8 % | 37 of 40 |
| plate cut off at the edge | 0 % | 0 / 9 % | 0 / 8 % | 0 of 4 (see B) |
| **all moving conditions (600)** | **15 %** | **35 / 9 %** | **33 / 7 %** | |

"Wrong" = shown as a read plate but not the right number. False matches (each vehicle searched with the other
99 registrations): **0 of 359,400 searches** for both methods. All labels together: High-confidence candidate
193 of 207 right (93 %), Possible match 75 of 120 (62 %), Uncertain 36 of 158 (23 %), Insufficient 315 (never
shown as a reading). A plate assembled from characters no single frame read whole happened **0 times**: when
blur spoils characters, OCR mostly drops them (changing the layout), so such frames cannot be aligned.

**B. With the plate detector, on 24 real vehicle photographs** (Dataclusterlabs), the same conditions, each
frame cut to the plate and one plate width around it. The first run of this test showed the whole photograph;
one photo shows six vehicles, so the reader was scored against other vehicles' plates. That was a flaw in the
test, corrected before these figures.

| All moving conditions (144) | Plate found (≥ 1 frame) | Previous: right / wrong | New: right / wrong | False matches |
|---|---|---|---|---|
| | 44 % | 6.2 / 4.2 % | 3.5 / 2.8 % | 0 / 0 of 20,592 |

High-confidence candidate 6 of 6 right, Possible 5 of 11, Uncertain 3 of 24. With the plate-edge rule, **no
plate cut off at the image edge was reported as read** (8 % were, wrongly, before the rule).

**C. End to end on video**: a 1080p, 25 fps, H.264 (CRF 28) drive-by video, 7 min 19 s, built from 19 of these
photographs (photos showing one vehicle) moving across a real VIRAT street frame. Each vehicle passes 4 times:
stationary (3 s), slow (160 px/s), fast (800 px/s) and very fast (1,600 px/s), with motion smear for a 1/100 s
shutter (1.6 / 8 / 16 px). Plates 110 px wide. Full pipeline: YOLO26n 960 px, ByteTrack, 5 frames/s, recognition.

| | Previous | New (with frames between) | **New (default, without)** |
|---|---|---|
| Passes read exactly (76) | 25 (33 %) | 25 (33 %) | **26 (34 %)** |
| … stationary / slow / fast / very fast (19 each) | 11 / 14 / 0 / 0 | 12 / 13 / 0 / 0 | 13 / 13 / 0 / 0 |
| Found by registration search (High-confidence or Possible / exact) | 25 | 26 | 27 |
| False matches (vehicle found when its plate was not in view) | 0 | 0 | 0 |
| Wrong readings shown as read | 1 (`GJ01OY6855` for `GJ01DY6855`) | 1 | 1 |
| OCR runs | 248 | 187 | 184 |
| Processing time (video 439 s; the original was unchanged, SHA-256) | 347 s | 432 s | **336 s** |

On the fast passes the plate **was found** on 12 of 19 vehicles and 67 frames were OCR'd, but **not one frame**
was readable: an 8 px smear on characters about 10 px wide leaves nothing to read. More frames of the same
smear do not help.

**D. Real CCTV** (VIRAT_S_040003_02, 5 min 55 s, car park, moving and parked vehicles, plates a few pixels high):
42 vehicle appearances, **no plate found on any, all labelled *Insufficient visual evidence*, no reading
claimed and no false reading**. Processing 220 s (1.6× real time, with frames between switched on); original unchanged (SHA-256).
This is the expected answer for plates this small, and it shows the new method does not invent readings.

**E. Real video of moving vehicles: LSV-LP sample** (Wang et al., IEEE TPAMI 2022; academic research use only).
Real 1080p video, every plate labelled in every frame. Its plates are **Chinese**, so this test uses a test-only
format (`KATHAN_PLATE_FORMAT=cn`: the province character is ignored and the 6 letters/digits compared); KATHAN
itself stays India-only. Only the public sample was used (3 videos of 12 s; the full set is 129 GB).

| Video (12 s each) | Plates labelled (in view ≥ 1 s) | Previous: found (≥ 1 s) | **New: found (≥ 1 s)** | New: High-confidence (wrong) | Processing |
|---|---|---|---|---|---|
| fixed camera, traffic moving through (CCTV case) | 19 (9) | 10 (8) | **11 (9)** | 9 (0) | 37 s → 32 s |
| camera in a moving car, moving traffic | 12 (6) | 6 (5) | 5 (4) | 3 (0, see below) | 25 s → 29 s |
| camera in a moving car, parked cars | 3 (2) | 3 (2) | 3 (2) | 2 (0) | 10 s → 10 s |

"Found" = a registration search for that plate returns it as High-confidence or Possible (new) or exact (previous)
while the plate is in view. Plates in view for less than a second (10 of 34) were mostly not read by either
method. Two dataset labels are wrong (checked by eye in the frames): `A68R96` is `G8R96` on the plate, and
`P20886` is `2D886` on the plate. KATHAN read both correctly, which the table counts against it (the second is
the one "wrong" High-confidence reading above). One reading (`AX9268`, a vehicle half hidden for 0.4 s) matches
no label and could not be checked. This is a small sample: 34 plates in 3 videos.

### What this means

* **On real footage of traffic moving past a fixed camera (E), every plate in view for at least a second was
  found, all 9 High-confidence readings were right, and nothing was wrongly matched.**
* **A moving vehicle can be found by its plate** when the plate is legible in a few frames: slow and turning
  vehicles were read about as often as stationary ones in every test. Multi-frame reading roughly doubles what a
  single frame gives (15 % → 33–35 % across moving conditions in A). The previous method already used several
  frames, so most of this was already there.
* **Frames between analysed frames** (`VIDEO_PLATE_EXTRA_FRAMES=1`) gave more OCR attempts on fast passes but
  no extra readings, and cost about 100 s on the 7-minute video, so they are **off by default**. They may help
  cameras with a fast shutter, where in-between frames are sharp; measure on such footage before switching on.
* **The new fusion did not read more plates than the previous method** in these tests (differences are within
  the noise of 100 vehicles). Its measured value is in **what it claims**: fewer wrong readings shown as read
  (A: 8.5 → 7.0 %; B: 4.2 → 2.8 %; cut-off plates 8 → 0 %), labels that mean something (High-confidence right
  93 % in A, 6 of 6 in B), each frame's evidence shown, and `?` instead of guessed characters.
* **Fast vehicles, night and very small plates are not solved.** When every frame is smeared or dark, the
  characters are not in the footage; the honest answer is *Insufficient visual evidence*. A faster camera
  shutter (most CCTV cameras allow a fixed 1/250 s or faster), more light, or a camera closer to the road
  changes this; software cannot.
* **Agreement between frames is not proof.** Near-identical frames (a stopped vehicle) repeat the same OCR
  mistake: in one photograph test, `WB42AX7446` was read as `WB22AX7446` in every frame. Every result still needs
  the investigator to compare the plate images.
* The thresholds were set before testing and not tuned on these results. They should be checked on real
  annotated footage before relying on the labels.

### Measuring on real footage

Annotate each vehicle whose plate a person can read: `plate,start_seconds,end_seconds,condition` (condition is
free text, e.g. `stationary`, `slow`, `fast`, `night`, `turning`). Then run both methods on the same file:

```bash
docker compose run --rm -v "$PWD/video_testdata:/data" video-worker \
  python -m app.video.benchmark run /data/mentors/cam1.mp4 --recognition --gt-plates /data/mentors/cam1_plates.csv --md /data/reports/cam1_new.md
docker compose run --rm -v "$PWD/video_testdata:/data" video-worker \
  python -m app.video.benchmark run /data/mentors/cam1.mp4 --recognition --legacy-plates --gt-plates /data/mentors/cam1_plates.csv --md /data/reports/cam1_previous.md
```

It reports plate detection recall, exact registration accuracy, single-frame vs multi-frame, results per
condition, false matches and wrong readings. The simulations above:

```bash
docker compose run --rm -v "$PWD/video_testdata:/data" video-worker python -m app.video.benchmark_moving sequences /data/indian_plates_hf/crops --plates 100 --md /data/reports/moving_sequences.md
docker compose run --rm -v "$PWD/video_testdata:/data" video-worker python -m app.video.benchmark_moving photos /data/indian_plates_dcl --md /data/reports/moving_photos.md
docker compose run --rm -v "$PWD/video_testdata:/data" video-worker python -m app.video.benchmark_moving make-video /data/indian_plates_dcl /data/moving/background.png /data/moving/driveby.mp4
```

---

## 6. Find in CCTV: faces of people registered in the case

**Possible match only. Requires investigator confirmation.** KATHAN never names anyone on its own. A face is
only ever compared with the profile photographs of the people registered in **the same case**, never with
anyone else, and never with a gallery built from the video.

### Stage 1: face indexing (done)

* When an analysis completes, the worker queues a **face-indexing job** for it (job kind `faces`). It does
  not run detection again: it uses the person boxes the analysis stored.
* For each tracked person it checks about **2 frames per second** (`VIDEO_FACE_FPS`): per half-second slot
  of the track, the analysed frame closest to the slot's time.
* In each check it looks for a face (**YuNet**) in the upper part of the person's box, enlarged up to 4× so
  small CCTV faces can be found. Only a face whose centre lies inside that person's own box is used (not a
  neighbour's face at the edge).
* Faces narrower than **24 px** in the original frame (`VIDEO_FACE_MIN_PX`) are **counted but not used**:
  too few real pixels to compare honestly. Results will say so.
* Usable faces are aligned and enlarged to 112 × 112 and turned into a vector (**SFace**, 128 numbers).
  The **5 best faces per track** (`VIDEO_FACES_PER_TRACK`) are kept, ranked by a quality score: size
  (45 %), how frontal the face is from its landmarks (35 %), sharpness (20 %).
* For every tracked person a summary is stored, also when **no usable face** was seen (frames checked,
  faces found, faces too small, largest face). Those tracks will be listed as "no usable face", never guessed.
* The original video's SHA-256 is checked before and after, like every other job. A face job that fails or
  is cancelled keeps nothing; the analysis it belongs to is never changed.
* **Profile photographs**: when a case person's photograph is added or replaced, the worker finds the face
  in it (the largest, if there are several) and makes its vector. If there is no face, or it is narrower
  than 24 px, the reference is marked failed with the reason. Removing the photograph or the person removes
  the reference and its face image.
* Older analyses: `POST /api/video/jobs/{analysis_id}/faces` (analyst or above) indexes their faces.
* Audit log: `video.faces_requested` (by an investigator, or automatically after an analysis),
  `video.faces_completed` / `failed` / `cancelled` (with counts and the original-unchanged check), and
  `person.face_reference_processed` for each photograph. Face vectors are never written to the audit log.
* Face images are stored with the case's files and are only served to case members.

### Stage 2: Find in CCTV and investigator review (done)

* Case → Overview → People → **Find in CCTV** on a person (every case member; reviewing needs Analyst or higher).
* Only that person's photograph is compared, and only with this case's approved videos. Each tracked person
  scores the **highest** similarity of its kept faces. All are listed, best first: at or above 0.363 =
  "Possible match", below = "Weak" (shown, not hidden). Tracks with no usable face are listed separately.
* Each moment: face crop, score, video time and clock time (recording start + offset), camera, faces used,
  **Play at this moment** (the original video, 2 s before the face), **Confirm / Reject / Requires review**
  with a note. "Possible match only. Requires investigator confirmation." is always shown.
* Audit log: `video.face_search` (every search) and `video.face_reviewed` (before, after, note, score).

### Stage 3: confirmed sightings as evidence, and the correlation rule (done)

* Every confirmation (or its withdrawal) writes the case's **"Investigator-confirmed CCTV sightings"** CSV
  as a new version of one evidence item (CCTV metadata, own SHA-256, Chain of Custody). Each row: clock time
  from–to, camera ID and location, person (linked to the case person), video file and offsets, who confirmed
  it and when, the note and the score. A confirmation needs the video's recording start time.
* The correlation engine compares a person's claims about a place with their confirmed sightings, when the
  video's **camera location** names a **reference location** (its name or a keyword; no coordinates needed):

  | Claim | Confirmed sighting at that place | Result |
  |---|---|---|
  | departure at T | ends more than 60 s after T | potential contradiction |
  | departure at T | only before T | consistent |
  | absence during a period | overlaps the period (by more than 60 s) | potential contradiction |
  | arrival / presence | within the claim's time window | consistent |
  | arrival / presence / departure / absence | none, while analysed footage of the place covers the claimed time | insufficient evidence: "not seen on this camera; this does not show where the person was" |

  The 60 s allowance covers the camera clock. A finding never says more than "potential" and always lists
  that a confirmed sighting is an investigator's decision, not an automatic identification.

### Models (all local, CPU)

| Part | Used | Licence |
|---|---|---|
| Face detection | **YuNet** `face_detection_yunet_2023mar.onnx` (OpenCV Zoo, 0.2 MB) | MIT |
| Face vectors | **SFace** `face_recognition_sface_2021dec.onnx` (OpenCV Zoo, 37 MB), cosine similarity | Apache-2.0 |

Both run in OpenCV (already in the video-worker). They download once, from the OpenCV Zoo on GitHub, to
`video_models/faces/` (not in Git), and are only used if their SHA-256 matches the official files:

```bash
docker compose run --rm --no-deps video-worker python -m app.video.models faces
```

The threshold for "same person" published with SFace is a cosine similarity of **0.363**
(`VIDEO_FACE_THRESHOLD`); results below it will be shown as **weak**, not hidden. ArcFace / InsightFace
weights were not used: their licence does not allow commercial use.

### Settings (optional, in `.env`)

| Variable | Default | Meaning |
|---|---|---|
| `VIDEO_FACES` | `true` | Index faces after each analysis; `false` turns face search off |
| `VIDEO_FACE_FPS` | `2` | Checks per second of each tracked person |
| `VIDEO_FACE_MIN_PX` | `24` | Narrower faces (original pixels) are counted, not used |
| `VIDEO_FACES_PER_TRACK` | `5` | Best faces kept per tracked person |
| `VIDEO_FACE_THRESHOLD` | `0.363` | SFace's published threshold; below it a result is "weak" |

### Stage 1 measured on 23 Dec 2026 (MacBook Air M5, Docker, CPU only)

Demo video: MEVA camera G508, 15 min 0 s, 1920 × 1072, 30 fps (real MEVA footage, fictional case for
demonstration; Multiview Extended Video with Activities (MEVA) dataset, Kitware Inc. and IARPA, CC-BY-4.0).
Run end to end in a separate test database with temporary storage.

| Step | Result |
|---|---|
| Analysis (stage 1 detection and tracking, default settings) | 8 min 4 s; 39 tracked people |
| Face indexing | **89 s for 15 min of video = 5.9 s per minute of video** (165 CPU-seconds, 10 cores) |
| Frames read for faces / person boxes checked | 1,591 / 3,715 |
| Faces found / of them narrower than 24 px | 2,775 / 23 |
| Tracked people with at least one usable face | 34 of 39 (5 listed as "no usable face") |
| Faces kept (at most 5 per person) | 144; width 26–184 px, median 43 px |
| Profile photographs | all 4 gave a face reference (faces 28, 32, 42 and 46 px wide) |
| Original video | unchanged (SHA-256 checked before and after both jobs) |

How well faces are matched (recall, false matches, by face size, both photographs of one person) is
measured in stage 4, against the hand-checked ground truth of the demo case.
