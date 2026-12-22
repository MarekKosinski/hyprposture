"""Webcam capture and pose estimation, on a background thread."""

from __future__ import annotations

import logging
import threading
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from hyprposture.config import model_dir
from hyprposture.metrics import Posture, measure

log = logging.getLogger(__name__)

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_lite/float16/latest/pose_landmarker_lite.task"
)
_RETRY_SECONDS = 5.0
_SETUP_RETRY_SECONDS = 30.0


def model_path() -> Path:
    """Path of the pose model, downloading it (about 6 MB) on first use."""
    path = model_dir() / "pose_landmarker_lite.task"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        log.info("downloading pose model to %s", path)
        partial = path.with_suffix(".part")
        with urllib.request.urlopen(MODEL_URL, timeout=30) as response:
            partial.write_bytes(response.read())
        partial.replace(path)
    return path


def list_cameras(sysfs: Path = Path("/sys/class/video4linux")) -> list[tuple[str, str]]:
    """Capture devices as (device path, name), e.g. ("/dev/video0", "HD Webcam")."""
    cameras = []
    for entry in sorted(sysfs.glob("video*"), key=lambda e: int(e.name[5:] or 0)):
        try:
            # Each camera also exposes metadata nodes; index 0 is the picture.
            if (entry / "index").read_text().strip() != "0":
                continue
            name = (entry / "name").read_text().strip()
        except (OSError, ValueError):
            continue
        cameras.append((f"/dev/{entry.name}", name.split(":")[0].strip() or entry.name))
    return cameras


class Watcher(threading.Thread):
    """Reads the webcam and reports a posture measurement several times a second.

    `on_sample(posture_or_None, monotonic_time, person_in_view)` and
    `on_status(text)` are called from this thread. The camera is released when the watcher stops;
    pass the previous watcher as `after` to wait for that before opening it.
    """

    def __init__(
        self,
        device: str,
        fps: float,
        on_sample: Callable[[Posture | None, float, bool], None],
        on_status: Callable[[str], None],
        after: threading.Thread | None = None,
    ) -> None:
        super().__init__(name="hyprposture-camera", daemon=True)
        self.device = device
        self.fps = fps
        self._on_sample = on_sample
        self._on_status = on_status
        self._after = after
        self._halt = threading.Event()

    def stop(self) -> None:
        self._halt.set()

    def run(self) -> None:
        if self._after is not None:
            # A previous watcher may still be letting go of the camera.
            self._after.join(10)
            self._after = None
        capture = None
        landmarker = None
        while landmarker is None:
            if self._halt.is_set():
                return
            try:
                import cv2
                import mediapipe as mp

                landmarker = mp.tasks.vision.PoseLandmarker.create_from_options(
                    mp.tasks.vision.PoseLandmarkerOptions(
                        base_options=mp.tasks.BaseOptions(model_asset_path=str(model_path())),
                        running_mode=mp.tasks.vision.RunningMode.VIDEO,
                        num_poses=1,
                    )
                )
            except Exception as error:  # no network for the model yet, broken install
                log.warning("could not start pose estimation, retrying: %s", error)
                self._on_status(f"cannot start pose estimation: {error}")
                self._halt.wait(_SETUP_RETRY_SECONDS)

        last_stamp = 0
        try:
            while not self._halt.is_set():
                started = time.monotonic()
                try:
                    if capture is None:
                        capture = self._open(cv2)
                        if capture is None:
                            self._on_status(f"cannot open {self.device} (missing or in use)")
                            self._on_sample(None, started, False)
                            self._halt.wait(_RETRY_SECONDS)
                            continue
                        self._on_status("watching")

                    ok, frame = capture.read()
                    if not ok:
                        raise OSError("the camera stopped delivering frames")

                    height, width = frame.shape[:2]
                    image = mp.Image(
                        image_format=mp.ImageFormat.SRGB,
                        data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB),
                    )
                    stamp = max(int(started * 1000), last_stamp + 1)
                    last_stamp = stamp
                    result = landmarker.detect_for_video(image, stamp)
                    present = bool(result.pose_landmarks)
                    posture = measure(result.pose_landmarks[0], width, height) if present else None
                    self._on_sample(posture, started, present)
                except Exception as error:  # unplugged, suspended, driver hiccup
                    log.warning("camera problem, retrying: %s", error)
                    if capture is not None:
                        capture.release()
                        capture = None
                    self._on_status(f"camera problem: {error}")
                    self._on_sample(None, started, False)
                    self._halt.wait(_RETRY_SECONDS)
                    continue

                self._halt.wait(max(0.0, 1.0 / self.fps - (time.monotonic() - started)))
        finally:
            if capture is not None:
                capture.release()
            landmarker.close()

    def _open(self, cv2):
        capture = cv2.VideoCapture(self.device, cv2.CAP_V4L2)
        if not capture.isOpened():
            capture.release()
            return None
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return capture
