# KATHAN AI Video Intelligence

Find **when people and vehicles appear** in CCTV footage, then open the original video at that exact moment.

Stage 1 is built: person and vehicle detection, tracking, timestamps, search, playback, clips and review.

Stage 2, step 1 is built: **vehicle target search**. An investigator describes a target vehicle with a
reference photo and/or a registration number, and KATHAN lists *possible* appearances in the analysed footage:
registration matches (from number-plate reading) and visually similar vehicles, shown separately and each
with its own measure. See [section 5](#5-stage-2-vehicle-target-search).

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

During analysis (Stage 1 pipeline, unchanged), the worker now keeps up to 8 sample crops of every vehicle
track (`VIDEO_SAMPLES_PER_TRACK`), spread over the track's life. When an appearance is complete it:

* runs the **plate detector** on the samples and **OCR** on each plate found, then combines the readings
  across frames (a reading must agree across frames and fit an Indian registration format: state code,
  district, series, number; or the Bharat series `22 BH 1234 AB`). Status: *read*, *uncertain* (readings
  disagree), *partial* (no complete valid reading), or none;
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

Settings (`.env`): `VIDEO_RECOGNITION=true` (set `false` for Stage 1 behaviour only), `VIDEO_SAMPLES_PER_TRACK=8`.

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
