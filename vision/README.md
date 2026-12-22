# Local video review

Run from the KATHAN directory on the Windows computer hosting Docker Compose. For a fresh installation, use a Python 3.13 virtual environment and the original checkpoint in Downloads.

    python -m pip install -r vision/requirements.txt
    .\vision\setup.ps1
    python vision/worker.py

The first two steps install dependencies and cache the public weights. For later sessions start just the worker alongside Docker. Only one worker can run at once. The worker reads local models and does not expose an HTTP server. The selected PyTorch build determines CUDA availability. Weights are excluded from Git.

Open approved, current MP4 evidence and choose Local anomaly review. Select a permitted case photo or scan without one. The selected photo must show a single clear face. The worker verifies file hashes before processing. Request metadata is audited. Annotated JPEGs are temporary files under storage/video-review, removed after about 15 minutes while the worker runs. Keep storage private, off cloud sync, and accessible only to trusted local accounts. Stopping the worker pauses cleanup. No face embeddings are saved. Closing the panel stops polling but an already queued job can finish.

The model evaluates 64 samples per window, every fifth frame with stride 32. Clips below 316 frames cannot fill a window. Videos beyond 180,000 frames or 9 megapixels per frame are unsupported. A sigmoid score above 0.5 flags a window. Up to three windows are examined until one has tracks. ByteTrack samples the surrounding interval, up to ten seconds before and five after. Up to eight nearby tracks are shown. A circle indicates proximity only. The model cannot assign a crime to a person.

YuNet and SFace compare image crops locally. Three usable samples are required. Cosine values consistently above 0.5 suggest possible similarity and consistently below 0.25 indicate low similarity. These are uncalibrated review heuristics. Test on representative labelled data before relying on results. Occlusion, low resolution and track switches can produce errors. No automatic identity, guilt, case status or evidence approval decision is made.
