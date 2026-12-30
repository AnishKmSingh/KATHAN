"""AI Video Intelligence: the CCTV analysis pipeline run by the video-worker service.

Modules that need OpenCV, PyTorch or Ultralytics (detector, pipeline, worker) are only imported in the
video-worker image. The rest (labels, segments, evaluate, probe, media) has no heavy dependencies.
"""
