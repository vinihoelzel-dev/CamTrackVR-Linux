"""Deterministic tracking engine: pose -> validated body -> trackers.

This module contains no threads, no camera and no network code.  Given a
:class:`PoseFrame` and a timestamp it produces an :class:`EngineResult` with the
final VRChat-space tracker samples.  That makes the whole geometric chain easy to
test and keeps the threaded pipeline thin.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

import numpy as np

from . import types as T
from .coordinate_transform import CoordinateTransformer, TransformSettings
from .filtering import FilterSettings, TrackerFilterBank
from .landmark_processor import LandmarkProcessor
from .tracker_generator import TrackerConfig, TrackerGenerator


@dataclass
class EngineSettings:
    processor: LandmarkProcessor = field(default_factory=LandmarkProcessor)
    transform: TransformSettings = field(default_factory=TransformSettings)
    trackers: TrackerConfig = field(default_factory=TrackerConfig)
    filters: FilterSettings = field(default_factory=FilterSettings)


class TrackingEngine:
    def __init__(self, settings: EngineSettings | None = None) -> None:
        self.settings = settings or EngineSettings()
        self.processor = self.settings.processor
        self.transformer = CoordinateTransformer(self.settings.transform)
        self.generator = TrackerGenerator(self.settings.trackers)
        self.filters = TrackerFilterBank(self.settings.filters)
        self._lock = threading.RLock()

    # -- configuration ------------------------------------------------------
    def apply_settings(
        self,
        transform: TransformSettings | None = None,
        trackers: TrackerConfig | None = None,
        filters: FilterSettings | None = None,
    ) -> None:
        with self._lock:
            if transform is not None and transform != self.settings.transform:
                self.settings.transform = transform
                self.transformer = CoordinateTransformer(transform)
                self.filters.reset()
            if trackers is not None and trackers != self.settings.trackers:
                self.settings.trackers = trackers
                self.generator = TrackerGenerator(trackers)
                self.filters.reset()
            if filters is not None and filters != self.settings.filters:
                self.settings.filters = filters
                self.filters = TrackerFilterBank(filters)

    def reset(self) -> None:
        with self._lock:
            self.filters.reset()

    # -- processing ---------------------------------------------------------
    def process(self, pose: T.PoseFrame, now: float | None = None) -> T.EngineResult:
        with self._lock:
            return self._process_locked(pose, now)

    def _process_locked(self, pose: T.PoseFrame, now: float | None = None) -> T.EngineResult:
        now = time.monotonic() if now is None else float(now)
        t_start = time.perf_counter()
        statuses = T.StatusReport()

        validation = self.processor.validate(pose)
        if not validation.detected:
            trackers = self.filters.update([], now)
            statuses.add(T.StatusFlag.NO_PERSON)
            self._add_tracker_status(statuses, trackers)
            return T.EngineResult(
                pose_frame=pose,
                validation=validation,
                body=None,
                transformed=None,
                trackers=trackers,
                statuses=statuses,
                timings={"total_ms": (time.perf_counter() - t_start) * 1000.0},
            )

        if not validation.full_body_visible:
            statuses.add(T.StatusFlag.PARTIAL_BODY)

        body = self.processor.build_body(pose)
        if body is None or not validation.ok:
            trackers = self.filters.update([], now)
            statuses.add(T.StatusFlag.PARTIAL_BODY if validation.detected else T.StatusFlag.NO_PERSON)
            self._add_tracker_status(statuses, trackers)
            return T.EngineResult(
                pose_frame=pose,
                validation=validation,
                body=body,
                transformed=None,
                trackers=trackers,
                statuses=statuses,
                timings={"total_ms": (time.perf_counter() - t_start) * 1000.0},
            )

        t_transform = time.perf_counter()
        try:
            transformed = self.transformer.transform_body(body)
        except Exception as exc:  # geometry must never crash the pipeline
            statuses.add(T.StatusFlag.POSE_ERROR)
            trackers = self.filters.update([], now)
            self._add_tracker_status(statuses, trackers)
            return T.EngineResult(
                pose_frame=pose,
                validation=validation,
                body=body,
                transformed=None,
                trackers=trackers,
                statuses=statuses,
                timings={"total_ms": (time.perf_counter() - t_start) * 1000.0},
                error=f"coordinate transform failed: {exc}",
            )
        transform_ms = (time.perf_counter() - t_transform) * 1000.0

        t_trackers = time.perf_counter()
        samples = self.generator.generate(transformed, body, pose.timestamp, pose.seq)
        tracker_ms = (time.perf_counter() - t_trackers) * 1000.0

        t_filter = time.perf_counter()
        trackers = self.filters.update(samples, now)
        filter_ms = (time.perf_counter() - t_filter) * 1000.0
        trackers.hip_height = transformed.hip_height
        trackers.ankle_ref = transformed.ankle_ref
        trackers.ground_contact = transformed.ground_contact

        statuses.add(T.StatusFlag.BODY_DETECTED)
        self._add_tracker_status(statuses, trackers)

        return T.EngineResult(
            pose_frame=pose,
            validation=validation,
            body=body,
            transformed=transformed,
            trackers=trackers,
            statuses=statuses,
            timings={
                "transform_ms": transform_ms,
                "trackers_ms": tracker_ms,
                "filter_ms": filter_ms,
                "total_ms": (time.perf_counter() - t_start) * 1000.0,
            },
        )

    @staticmethod
    def _add_tracker_status(statuses: T.StatusReport, trackers: T.TrackerSet | None) -> None:
        if trackers is None or not trackers.samples:
            return
        if trackers.all_stale:
            statuses.add(T.StatusFlag.TRACKER_STALE)
        elif any(s.stale or not s.valid for s in trackers.samples.values()):
            statuses.add(T.StatusFlag.TRACKER_STALE)
        else:
            statuses.add(T.StatusFlag.TRACKER_OK)

    # -- diagnostics --------------------------------------------------------
    def describe(self) -> dict:
        return {
            "transform": self.transformer.describe(),
            "trackers": self.generator.describe(),
            "filter_stats": dict(self.filters.stats),
        }
