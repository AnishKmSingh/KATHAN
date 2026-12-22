"""What the detector can look for, by name. Shared by the worker and the API (no heavy imports)."""

# COCO class ids of the YOLO models -> (category, label). Only these are analysed.
DETECTED_CLASSES: dict[int, tuple[str, str]] = {
    0: ("person", "person"),
    1: ("vehicle", "bicycle"),
    2: ("vehicle", "car"),
    3: ("vehicle", "motorcycle"),
    5: ("vehicle", "bus"),
    7: ("vehicle", "truck"),
}
CATEGORIES = ("person", "vehicle")
VEHICLE_LABELS = tuple(label for category, label in DETECTED_CLASSES.values() if category == "vehicle")
LABELS = tuple(label for _, label in DETECTED_CLASSES.values())

# Containers and codecs that browsers play directly. Anything else gets a playable copy.
PLAYABLE_CONTAINERS = {"mov,mp4,m4a,3gp,3g2,mj2"}
PLAYABLE_CODECS = {"h264"}
