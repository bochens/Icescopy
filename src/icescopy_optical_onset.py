"""Detect persistent changes in the spatial pattern inside a tracked circle."""

from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class OpticalSettings:
    history: int
    sigma: float
    threshold: float
    persistence: int
    reset: int

    @classmethod
    def from_preferences(cls, preferences):
        return cls(
            preferences["OpticalHistoryFrames"],
            preferences["OpticalSigmaPixels"],
            preferences["OpticalThreshold"],
            preferences["OpticalPersistenceFrames"],
            preferences["OpticalResetFrames"],
        )


@dataclass
class _Patch:
    pixels: np.ndarray
    x: float  # Circle center relative to the cropped patch.
    y: float
    radius: float


def _smooth_patch(image, bounds, sigma):
    """Match whole-frame Gaussian filtering without blurring across a mask edge."""
    top, bottom, left, right = bounds
    border = int(4 * sigma + 0.5)
    if not border:
        return image[top:bottom, left:right].astype(np.float32)
    y0, x0 = max(0, top - border), max(0, left - border)
    area = image[y0:bottom + border, x0:right + border].astype(np.float32)
    size = 2 * border + 1
    blurred = cv2.GaussianBlur(area, (size, size), sigma, borderType=cv2.BORDER_REFLECT)
    return blurred[top-y0:bottom-y0, left-x0:right-x0].copy()


def _pixel_changes(current, mask, history):
    # Use only the part of the circle observed in every reference frame.
    valid = mask.astype(bool)
    reference = np.zeros_like(current.pixels)
    for old in history:
        if (old.x, old.y, old.radius, old.pixels.shape) == (
            current.x, current.y, current.radius, current.pixels.shape
        ):
            reference += old.pixels
            continue
        # Follow keyframed motion, including fractional shifts. Compare the
        # same offsets from the center, without stretching a changing radius.
        yy, xx = np.indices(current.pixels.shape, dtype=np.float32)
        xx -= current.x
        yy -= current.y
        valid &= xx**2 + yy**2 <= old.radius**2
        xx += old.x
        yy += old.y
        height, width = old.pixels.shape
        valid &= (xx >= 0) & (xx <= width - 1) & (yy >= 0) & (yy <= height - 1)
        reference += cv2.remap(old.pixels, xx, yy, cv2.INTER_LINEAR)
    return current.pixels - reference / len(history), valid


class OpticalTracker:
    """Keep just the previous local patches for one cell in one analysis window."""

    def __init__(self, settings, on_change=None):
        self.history = deque(maxlen=settings.history)
        self.sigma = settings.sigma
        self.last_frame = None
        self.on_change = on_change

    def measure(self, frame, image, x, y, radius, descriptor):
        if self.last_frame is not None and frame != self.last_frame + 1:
            self.history.clear()
        self.last_frame = frame
        top, bottom, left, right, mask = descriptor
        pixels = _smooth_patch(image, (top, bottom, left, right), self.sigma)
        patch = _Patch(pixels, x - left, y - top, radius)
        score = np.nan
        if len(self.history) == self.history.maxlen:
            change, valid = _pixel_changes(patch, mask, self.history)
            if np.count_nonzero(valid) >= 2:
                score = float(np.std(change[valid]))
                if self.on_change is not None:
                    self.on_change(frame, change, valid)
        self.history.append(patch)
        return score


def optical_event_indexes(scores, settings):
    """Return first crossings, backdated from the confirming frame."""
    events = []
    armed = True
    above = quiet = 0
    for index, score in enumerate(scores):
        if not np.isfinite(score):
            above = quiet = 0
        elif score > settings.threshold:
            quiet = 0
            above += 1
            if armed and above == settings.persistence:
                events.append(index - above + 1)
                armed = False
        else:
            above = 0
            quiet += 1
            if settings.reset and quiet >= settings.reset:
                armed = True
    return events
