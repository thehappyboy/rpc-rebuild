"""Rebuildable on-disk Min/Max pyramid cache under `<project>/cache/pyramids/`."""

from __future__ import annotations

import re
import struct
import threading
import zlib
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
from numpy.typing import NDArray

from rpc_native.errors import PyramidError
from rpc_native.project.atomic import atomic_write_bytes
from rpc_native.pyramids.builder import (
    build_channel_pyramid_levels,
    planned_bucket_sizes,
    query_pyramid_buckets_for_window,
)
from rpc_native.pyramids.models import (
    DEFAULT_BASE_BUCKET_SIZE,
    DEFAULT_LEVEL_FACTOR,
    PYRAMID_ALGO_VERSION,
    PYRAMID_BUCKET_DTYPE,
    RAW_THRESHOLD_MULTIPLIER,
    ChannelSliceData,
    SignalKind,
    WaveformSliceResult,
)

if TYPE_CHECKING:
    from rpc_native.project.store import ProjectStore

_CACHE_FILE_MAGIC = b"RPCPYR01"
# 40-byte fixed header:
#   magic(8s), channel_index(<I), level(<I), bucket_size(<I), payload_crc32(<I),
#   valid_samples(<Q), bucket_count(<Q)
_CACHE_HEADER_STRUCT = struct.Struct("<8sIIIIQQ")
_SAFE_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _validate_cache_key_segment(value: str, *, field_name: str) -> str:
    if not value or ".." in value or not _SAFE_KEY_RE.fullmatch(value):
        raise PyramidError(
            "PYRAMID_PATH_TRAVERSAL",
            f"Unsafe pyramid cache key segment for {field_name}: {value!r}.",
            evidence={"field": field_name, "value": value},
        )
    return value


def _encode_cache_level_bytes(
    *,
    channel_index: int,
    level: int,
    bucket_size: int,
    valid_samples: int,
    buckets: NDArray[Any],
) -> bytes:
    arr = np.ascontiguousarray(buckets, dtype=PYRAMID_BUCKET_DTYPE)
    payload = arr.tobytes()
    payload_crc32 = zlib.crc32(payload) & 0xFFFFFFFF
    header = _CACHE_HEADER_STRUCT.pack(
        _CACHE_FILE_MAGIC,
        channel_index,
        level,
        bucket_size,
        payload_crc32,
        valid_samples,
        int(arr.shape[0]),
    )
    return header + payload


def _try_load_cache_level(
    path: Path,
    *,
    expected_channel_index: int,
    expected_level: int,
    expected_bucket_size: int,
    expected_valid_samples: int,
) -> NDArray[Any] | None:
    if not path.is_file():
        return None
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if len(raw) < _CACHE_HEADER_STRUCT.size:
        return None
    magic, ch_idx, lvl, bsize, stored_crc, valid_n, bcount = _CACHE_HEADER_STRUCT.unpack_from(
        raw, 0
    )
    expected_bcount = (expected_valid_samples + expected_bucket_size - 1) // expected_bucket_size
    if (
        magic != _CACHE_FILE_MAGIC
        or ch_idx != expected_channel_index
        or lvl != expected_level
        or bsize != expected_bucket_size
        or valid_n != expected_valid_samples
        or bcount != expected_bcount
    ):
        return None
    expected_bytes = _CACHE_HEADER_STRUCT.size + bcount * PYRAMID_BUCKET_DTYPE.itemsize
    if len(raw) != expected_bytes:
        return None
    payload_view = memoryview(raw)[_CACHE_HEADER_STRUCT.size :]
    if (zlib.crc32(payload_view) & 0xFFFFFFFF) != stored_crc:
        return None
    return np.frombuffer(payload_view, dtype=PYRAMID_BUCKET_DTYPE).copy()


def _validate_slice_request(
    *,
    valid_samples: int,
    channel_count: int,
    start: int,
    stop: int,
    bins: int,
    channels: Sequence[int] | None,
) -> tuple[int, ...]:
    if bins < 1:
        raise PyramidError(
            "INVALID_BINS",
            f"Target bins must be >= 1, got {bins}.",
            evidence={"bins": bins},
        )
    if start < 0 or stop <= start or stop > valid_samples:
        raise PyramidError(
            "INVALID_SLICE_WINDOW",
            f"Slice window [{start}, {stop}) is invalid for valid_samples={valid_samples}.",
            evidence={"start": start, "stop": stop, "valid_samples": valid_samples},
        )
    if channels is None:
        return tuple(range(1, channel_count + 1))
    if len(channels) == 0:
        raise PyramidError(
            "INVALID_CHANNEL_SELECTION",
            "At least one 1-based channel index must be requested.",
        )
    selected: list[int] = []
    seen: set[int] = set()
    for ch in channels:
        if ch < 1 or ch > channel_count:
            raise PyramidError(
                "INVALID_CHANNEL_SELECTION",
                f"Channel index {ch} out of range 1..{channel_count}.",
                channel_indices=(ch,),
                evidence={"channel_index": ch, "channel_count": channel_count},
            )
        if ch not in seen:
            seen.add(ch)
            selected.append(ch)
    return tuple(selected)


def _select_pyramid_level_index(
    bucket_sizes: tuple[int, ...],
    *,
    window_len: int,
    bins: int,
) -> int | None:
    """Return index of best pyramid level, or None when high-zoom raw mode should be used."""
    if not bucket_sizes:
        return None
    if window_len <= bins * RAW_THRESHOLD_MULTIPLIER:
        return None
    if window_len <= bucket_sizes[0]:
        return None

    max_bucket_size = window_len // bins
    chosen = 0
    for idx, bsize in enumerate(bucket_sizes):
        if bsize <= max_bucket_size:
            chosen = idx
        else:
            break
    return chosen


class PyramidCache:
    """Rebuildable disk & in-memory cache for multi-resolution Min/Max pyramids."""

    def __init__(
        self,
        project_root: Path | str,
        *,
        algo_version: str = PYRAMID_ALGO_VERSION,
        base_bucket_size: int = DEFAULT_BASE_BUCKET_SIZE,
        level_factor: int = DEFAULT_LEVEL_FACTOR,
    ) -> None:
        self._project_root = Path(project_root).resolve()
        self._algo_version = _validate_cache_key_segment(algo_version, field_name="algo_version")
        self._base_bucket_size = base_bucket_size
        self._level_factor = level_factor
        self._locks_guard = threading.Lock()
        self._signal_locks: dict[str, threading.Lock] = {}
        self._mem_cache: dict[tuple[str, int, int, int], NDArray[Any]] = {}

    @property
    def cache_root(self) -> Path:
        return self._project_root / "cache" / "pyramids"

    def _lock_for_signal(self, sha256: str) -> threading.Lock:
        with self._locks_guard:
            lock = self._signal_locks.get(sha256)
            if lock is None:
                lock = threading.Lock()
                self._signal_locks[sha256] = lock
            return lock

    def level_file_path(
        self,
        *,
        sha256: str,
        channel_index: int,
        level: int,
        bucket_size: int,
    ) -> Path:
        """Deterministic safe cache path encoding algo_version, sha256, channel_index, and level."""
        safe_sha = _validate_cache_key_segment(sha256, field_name="sha256")
        if channel_index < 1 or level < 0 or bucket_size < 2:
            raise PyramidError(
                "PYRAMID_PATH_TRAVERSAL",
                "Invalid numeric pyramid cache key parameters.",
                evidence={
                    "channel_index": channel_index,
                    "level": level,
                    "bucket_size": bucket_size,
                },
            )
        root_resolved = self.cache_root.resolve()
        candidate = (
            root_resolved
            / self._algo_version
            / safe_sha
            / f"ch{channel_index:04d}_L{level}_b{bucket_size}.bin"
        ).resolve()
        try:
            candidate.relative_to(root_resolved)
        except ValueError as exc:
            raise PyramidError(
                "PYRAMID_PATH_TRAVERSAL",
                f"Resolved pyramid cache path escapes cache/pyramids/: {candidate}",
                evidence={"sha256": sha256},
            ) from exc
        return candidate

    def _load_cached_channel(
        self,
        *,
        sha256: str,
        channel_index: int,
        level_index: int,
        bucket_size: int,
        valid_samples: int,
    ) -> NDArray[Any] | None:
        path = self.level_file_path(
            sha256=sha256,
            channel_index=channel_index,
            level=level_index,
            bucket_size=bucket_size,
        )
        disk_arr = _try_load_cache_level(
            path,
            expected_channel_index=channel_index,
            expected_level=level_index,
            expected_bucket_size=bucket_size,
            expected_valid_samples=valid_samples,
        )
        if disk_arr is not None:
            return disk_arr
        return self._mem_cache.get((sha256, channel_index, level_index, bucket_size))

    def _ensure_levels(
        self,
        *,
        sha256: str,
        valid_samples: int,
        channel_count: int,
        requested_channels: tuple[int, ...],
        level_index: int,
        bucket_sizes: tuple[int, ...],
        persist_to_disk: bool,
        full_loader: Callable[[], NDArray[np.float64]],
    ) -> dict[int, NDArray[Any]]:
        target_bsize = bucket_sizes[level_index]
        loaded: dict[int, NDArray[Any]] = {}
        missing: list[int] = []
        for ch_idx in requested_channels:
            arr = self._load_cached_channel(
                sha256=sha256,
                channel_index=ch_idx,
                level_index=level_index,
                bucket_size=target_bsize,
                valid_samples=valid_samples,
            )
            if arr is not None:
                loaded[ch_idx] = arr
            else:
                missing.append(ch_idx)

        if not missing:
            return loaded

        # Serialize cold build per signal so concurrent requests do not race or decode twice.
        with self._lock_for_signal(sha256):
            still_missing: list[int] = []
            for ch_idx in missing:
                arr = self._load_cached_channel(
                    sha256=sha256,
                    channel_index=ch_idx,
                    level_index=level_index,
                    bucket_size=target_bsize,
                    valid_samples=valid_samples,
                )
                if arr is not None:
                    loaded[ch_idx] = arr
                else:
                    still_missing.append(ch_idx)
            if not still_missing:
                return loaded

            full_data = full_loader()
            if full_data.ndim != 2 or full_data.shape[0] != channel_count:
                raise PyramidError(
                    "PYRAMID_SOURCE_SHAPE_MISMATCH",
                    f"Expected ({channel_count}, {valid_samples}) valid data, "
                    f"got {full_data.shape}.",
                )
            if full_data.shape[1] != valid_samples:
                raise PyramidError(
                    "PYRAMID_VALID_SAMPLES_MISMATCH",
                    f"Expected {valid_samples} valid samples, got {full_data.shape[1]}.",
                )

            for ch_idx in range(1, channel_count + 1):
                levels = build_channel_pyramid_levels(
                    full_data[ch_idx - 1],
                    base_bucket_size=self._base_bucket_size,
                    factor=self._level_factor,
                )
                for lvl_idx, (bsize, buckets) in enumerate(levels):
                    if persist_to_disk:
                        path = self.level_file_path(
                            sha256=sha256,
                            channel_index=ch_idx,
                            level=lvl_idx,
                            bucket_size=bsize,
                        )
                        payload = _encode_cache_level_bytes(
                            channel_index=ch_idx,
                            level=lvl_idx,
                            bucket_size=bsize,
                            valid_samples=valid_samples,
                            buckets=buckets,
                        )
                        try:
                            path.parent.mkdir(parents=True, exist_ok=True)
                            atomic_write_bytes(path, payload)
                        except OSError as exc:
                            raise PyramidError(
                                "PYRAMID_CACHE_WRITE_FAILED",
                                f"Failed writing pyramid cache file {path.name}: {exc}",
                                channel_indices=(ch_idx,),
                                evidence={"sha256": sha256, "level": lvl_idx},
                            ) from exc
                    else:
                        self._mem_cache[(sha256, ch_idx, lvl_idx, bsize)] = buckets
                    if lvl_idx == level_index and ch_idx in requested_channels:
                        loaded[ch_idx] = buckets

        return loaded

    def _slice_signal(
        self,
        *,
        signal_kind: SignalKind,
        signal_id: str,
        sha256: str,
        valid_samples: int,
        channel_count: int,
        delta_t_s: float,
        sample_rate_hz: float,
        start: int,
        stop: int,
        bins: int,
        channels: Sequence[int] | None,
        persist_to_disk: bool,
        window_reader: Callable[[int, int], NDArray[np.float64]],
    ) -> WaveformSliceResult:
        selected = _validate_slice_request(
            valid_samples=valid_samples,
            channel_count=channel_count,
            start=start,
            stop=stop,
            bins=bins,
            channels=channels,
        )
        window_len = stop - start
        bucket_sizes = planned_bucket_sizes(
            valid_samples,
            base_bucket_size=self._base_bucket_size,
            factor=self._level_factor,
        )
        level_index = _select_pyramid_level_index(
            bucket_sizes,
            window_len=window_len,
            bins=bins,
        )

        if level_index is None:
            raw_window = window_reader(start, stop)
            indices = np.arange(start, stop, dtype=np.uint64)
            indices.setflags(write=False)
            ch_results: list[ChannelSliceData] = []
            for ch_idx in selected:
                vals = np.ascontiguousarray(raw_window[ch_idx - 1], dtype="<f8")
                vals.setflags(write=False)
                ch_results.append(
                    ChannelSliceData(
                        channel_index=ch_idx,
                        mode="raw",
                        sample_indices=indices,
                        values=vals,
                        bucket_size=1,
                    )
                )
            return WaveformSliceResult(
                signal_kind=signal_kind,
                signal_id=signal_id,
                source_sha256=sha256,
                mode="raw",
                start=start,
                stop=stop,
                valid_samples=valid_samples,
                delta_t_s=delta_t_s,
                sample_rate_hz=sample_rate_hz,
                requested_bins=bins,
                bucket_size=1,
                channels=tuple(ch_results),
            )

        target_bsize = bucket_sizes[level_index]
        level_map = self._ensure_levels(
            sha256=sha256,
            valid_samples=valid_samples,
            channel_count=channel_count,
            requested_channels=selected,
            level_index=level_index,
            bucket_sizes=bucket_sizes,
            persist_to_disk=persist_to_disk,
            full_loader=lambda: window_reader(0, valid_samples),
        )

        edge_cache: dict[tuple[int, int], NDArray[np.float64]] = {}

        def _read_edge(ch_idx: int, lo: int, hi: int) -> NDArray[np.float64]:
            key = (lo, hi)
            if key not in edge_cache:
                edge_cache[key] = window_reader(lo, hi)
            row: NDArray[np.float64] = edge_cache[key][ch_idx - 1]
            return row

        pyr_results: list[ChannelSliceData] = []
        for ch_idx in selected:
            def _make_reader(c: int) -> Callable[[int, int], NDArray[np.float64]]:
                def _reader(lo: int, hi: int) -> NDArray[np.float64]:
                    return _read_edge(c, lo, hi)

                return _reader

            idx_arr, val_arr = query_pyramid_buckets_for_window(
                level_map[ch_idx],
                bucket_size=target_bsize,
                valid_samples=valid_samples,
                start=start,
                stop=stop,
                target_bins=bins,
                raw_fallback_reader=_make_reader(ch_idx),
            )
            idx_arr.setflags(write=False)
            val_arr.setflags(write=False)
            pyr_results.append(
                ChannelSliceData(
                    channel_index=ch_idx,
                    mode="pyramid",
                    sample_indices=idx_arr,
                    values=val_arr,
                    bucket_size=target_bsize,
                )
            )

        return WaveformSliceResult(
            signal_kind=signal_kind,
            signal_id=signal_id,
            source_sha256=sha256,
            mode="pyramid",
            start=start,
            stop=stop,
            valid_samples=valid_samples,
            delta_t_s=delta_t_s,
            sample_rate_hz=sample_rate_hz,
            requested_bins=bins,
            bucket_size=target_bsize,
            channels=tuple(pyr_results),
        )

    def slice_raw_signal(
        self,
        store: ProjectStore,
        signal_id: str,
        *,
        start: int,
        stop: int,
        bins: int,
        channels: Sequence[int] | None = None,
    ) -> WaveformSliceResult:
        """Return a raw or Min/Max pyramid slice for a committed raw signal."""
        manifest = store.get_raw_signal(signal_id)
        return self._slice_signal(
            signal_kind="raw",
            signal_id=manifest.id,
            sha256=manifest.sha256,
            valid_samples=manifest.valid_samples,
            channel_count=len(manifest.channels),
            delta_t_s=manifest.delta_t_s,
            sample_rate_hz=manifest.sample_rate_hz,
            start=start,
            stop=stop,
            bins=bins,
            channels=channels,
            persist_to_disk=not store.is_read_only,
            window_reader=lambda lo, hi: store.read_raw_signal_slice(signal_id, lo, hi).data,
        )

    def slice_derived_signal(
        self,
        store: ProjectStore,
        signal_id: str,
        *,
        start: int,
        stop: int,
        bins: int,
        channels: Sequence[int] | None = None,
    ) -> WaveformSliceResult:
        """Return a raw or Min/Max pyramid slice for a committed derived signal."""
        manifest = store.get_derived_signal(signal_id)
        return self._slice_signal(
            signal_kind="derived",
            signal_id=manifest.id,
            sha256=manifest.sha256,
            valid_samples=manifest.total_samples,
            channel_count=manifest.channel_count,
            delta_t_s=manifest.delta_t_s,
            sample_rate_hz=manifest.sample_rate_hz,
            start=start,
            stop=stop,
            bins=bins,
            channels=channels,
            persist_to_disk=not store.is_read_only,
            window_reader=lambda lo, hi: store.read_derived_signal_slice(signal_id, lo, hi).data,
        )


__all__ = ["PyramidCache"]
