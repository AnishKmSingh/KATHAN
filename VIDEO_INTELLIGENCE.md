# KATHAN AI Video Intelligence

Find **when people and vehicles appear** in CCTV footage, then open the original video at that exact moment.

Stage 1 is built: person and vehicle detection, tracking, timestamps, search, playback, clips and review.
Number-plate reading and reference-face search are the next stages and are **not built yet**. The page
says so, and never shows a plate or face result that was not computed.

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
