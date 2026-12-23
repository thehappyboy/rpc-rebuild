"""Deterministic vectorized Min/Max pyramid builder and exact window query."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
from numpy.typing import NDArray

from rpc_native.errors import PyramidError
from rpc_native.pyramids.models import (
    DEFAULT_BASE_BUCKET_SIZE,
    DEFAULT_LEVEL_FACTOR,
    PYRAMID_BUCKET_DTYPE,
)


def _extrema_of_1d(
    values: NDArray[np.float64],
    base_offset: int,
) -> tuple[float, float, int, int]:
    """Compute exact (min_val, max_val, min_idx, max_idx) for a non-empty 1D slice."""
    n = int(values.shape[0])
    if n == 0:
        raise PyramidError("EMPTY_BUCKET", "Cannot compute extrema of an empty bucket.")
    if not np.isnan(values).any():
        min_pos = int(np.argmin(values))
        max_pos = int(np.argmax(values))
        return (
            float(values[min_pos]),
            float(values[max_pos]),
            base_offset + min_pos,
            base_offset + max_pos,
        )
    valid_mask = ~np.isnan(values)
    if not valid_mask.any():
        return (float("nan"), float("nan"), base_offset, base_offset)
    min_pos = int(np.nanargmin(values))
    max_pos = int(np.nanargmax(values))
    return (
        float(values[min_pos]),
        float(values[max_pos]),
        base_offset + min_pos,
        base_offset + max_pos,
    )


def build_channel_level0(
    series: NDArray[np.float64],
    bucket_size: int = DEFAULT_BASE_BUCKET_SIZE,
) -> NDArray[Any]:
    """Build level-0 Min/Max pyramid buckets from valid samples (strictly excluding tail pad)."""
    if bucket_size < 2:
        raise PyramidError(
            "INVALID_BUCKET_SIZE",
            f"Pyramid base bucket_size must be >= 2, got {bucket_size}.",
            evidence={"bucket_size": bucket_size},
        )
    arr = np.asarray(series, dtype="<f8")
    if arr.ndim != 1:
        raise PyramidError(
            "INVALID_SERIES_SHAPE",
            f"Expected 1D channel series, got ndim={arr.ndim}.",
            evidence={"ndim": arr.ndim},
        )
    n = int(arr.shape[0])
    if n == 0:
        return np.empty(0, dtype=PYRAMID_BUCKET_DTYPE)

    n_full = n // bucket_size
    rem = n % bucket_size
    total_buckets = n_full + (1 if rem > 0 else 0)
    out: NDArray[Any] = np.empty(total_buckets, dtype=PYRAMID_BUCKET_DTYPE)

    if n_full > 0:
        full_part = arr[: n_full * bucket_size].reshape(n_full, bucket_size)
        base_offsets = np.arange(n_full, dtype=np.uint64) * np.uint64(bucket_size)
        if not np.isnan(full_part).any():
            rows = np.arange(n_full)
            local_min = np.argmin(full_part, axis=1)
            local_max = np.argmax(full_part, axis=1)
            out["min_val"][:n_full] = full_part[rows, local_min]
            out["max_val"][:n_full] = full_part[rows, local_max]
            out["min_idx"][:n_full] = base_offsets + local_min.astype(np.uint64)
            out["max_idx"][:n_full] = base_offsets + local_max.astype(np.uint64)
        else:
            for k in range(n_full):
                mn, mx, mn_i, mx_i = _extrema_of_1d(full_part[k], k * bucket_size)
                out["min_val"][k] = mn
                out["max_val"][k] = mx
                out["min_idx"][k] = mn_i
                out["max_idx"][k] = mx_i

    if rem > 0:
        mn, mx, mn_i, mx_i = _extrema_of_1d(arr[n_full * bucket_size :], n_full * bucket_size)
        out["min_val"][n_full] = mn
        out["max_val"][n_full] = mx
        out["min_idx"][n_full] = mn_i
        out["max_idx"][n_full] = mx_i

    return out


def _nan_safe_argextrema(
    vals: NDArray[Any],
    idxs: NDArray[Any],
    *,
    find_max: bool,
) -> tuple[float, int]:
    """Return exact (val, orig_idx) for min or max across a non-empty bucket slice."""
    if not np.isnan(vals).any():
        pos = int(np.argmax(vals) if find_max else np.argmin(vals))
        return float(vals[pos]), int(idxs[pos])
    if (~np.isnan(vals)).any():
        pos = int(np.nanargmax(vals) if find_max else np.nanargmin(vals))
        return float(vals[pos]), int(idxs[pos])
    return float("nan"), int(idxs[0])


def _reduce_bucket_group(group: NDArray[Any]) -> tuple[float, float, int, int]:
    """Merge a non-empty 1D slice of pyramid buckets into one exact (min, max, min_idx, max_idx)."""
    min_v, min_i = _nan_safe_argextrema(group["min_val"], group["min_idx"], find_max=False)
    max_v, max_i = _nan_safe_argextrema(group["max_val"], group["max_idx"], find_max=True)
    return (min_v, max_v, min_i, max_i)


def downsample_pyramid_level(
    prev_level: NDArray[Any],
    factor: int = DEFAULT_LEVEL_FACTOR,
) -> NDArray[Any]:
    """Merge every `factor` consecutive buckets from `prev_level` into a coarser pyramid level."""
    if factor < 2:
        raise PyramidError(
            "INVALID_LEVEL_FACTOR",
            f"Pyramid downsample factor must be >= 2, got {factor}.",
            evidence={"factor": factor},
        )
    n = int(prev_level.shape[0])
    if n == 0:
        return np.empty(0, dtype=PYRAMID_BUCKET_DTYPE)

    n_full = n // factor
    rem = n % factor
    total = n_full + (1 if rem > 0 else 0)
    out: NDArray[Any] = np.empty(total, dtype=PYRAMID_BUCKET_DTYPE)

    if n_full > 0:
        full_mins = prev_level["min_val"][: n_full * factor].reshape(n_full, factor)
        full_maxs = prev_level["max_val"][: n_full * factor].reshape(n_full, factor)
        full_min_i = prev_level["min_idx"][: n_full * factor].reshape(n_full, factor)
        full_max_i = prev_level["max_idx"][: n_full * factor].reshape(n_full, factor)

        if not (np.isnan(full_mins).any() or np.isnan(full_maxs).any()):
            rows = np.arange(n_full)
            p_min = np.argmin(full_mins, axis=1)
            p_max = np.argmax(full_maxs, axis=1)
            out["min_val"][:n_full] = full_mins[rows, p_min]
            out["max_val"][:n_full] = full_maxs[rows, p_max]
            out["min_idx"][:n_full] = full_min_i[rows, p_min]
            out["max_idx"][:n_full] = full_max_i[rows, p_max]
        else:
            for k in range(n_full):
                grp = prev_level[k * factor : (k + 1) * factor]
                mn, mx, mn_i, mx_i = _reduce_bucket_group(grp)
                out["min_val"][k] = mn
                out["max_val"][k] = mx
                out["min_idx"][k] = mn_i
                out["max_idx"][k] = mx_i

    if rem > 0:
        mn, mx, mn_i, mx_i = _reduce_bucket_group(prev_level[n_full * factor :])
        out["min_val"][n_full] = mn
        out["max_val"][n_full] = mx
        out["min_idx"][n_full] = mn_i
        out["max_idx"][n_full] = mx_i

    return out


def build_channel_pyramid_levels(
    series: NDArray[np.float64],
    *,
    base_bucket_size: int = DEFAULT_BASE_BUCKET_SIZE,
    factor: int = DEFAULT_LEVEL_FACTOR,
) -> tuple[tuple[int, NDArray[Any]], ...]:
    """Build all pyramid levels for a single channel's valid samples."""
    n = int(series.shape[0])
    if n < base_bucket_size:
        return ()

    levels: list[tuple[int, NDArray[Any]]] = []
    cur_bucket_size = base_bucket_size
    cur = build_channel_level0(series, bucket_size=base_bucket_size)
    levels.append((cur_bucket_size, cur))

    while int(cur.shape[0]) > factor:
        nxt = downsample_pyramid_level(cur, factor=factor)
        if int(nxt.shape[0]) == int(cur.shape[0]):
            break
        cur_bucket_size *= factor
        cur = nxt
        levels.append((cur_bucket_size, cur))

    return tuple(levels)


def planned_bucket_sizes(
    valid_samples: int,
    *,
    base_bucket_size: int = DEFAULT_BASE_BUCKET_SIZE,
    factor: int = DEFAULT_LEVEL_FACTOR,
) -> tuple[int, ...]:
    """Compute the deterministic sequence of bucket sizes for a signal of `valid_samples`."""
    if valid_samples < base_bucket_size:
        return ()
    sizes: list[int] = []
    cur_size = base_bucket_size
    cur_count = (valid_samples + cur_size - 1) // cur_size
    sizes.append(cur_size)
    while cur_count > factor:
        nxt_count = (cur_count + factor - 1) // factor
        if nxt_count == cur_count:
            break
        cur_size *= factor
        cur_count = nxt_count
        sizes.append(cur_size)
    return tuple(sizes)


def emit_ordered_points(
    buckets: NDArray[Any],
) -> tuple[NDArray[np.uint64], NDArray[np.float64]]:
    """Emit (sample_indices, values) from buckets sorted by original sample index.

    For each bucket:
    - If min_idx < max_idx: emits (min_idx, min_val), (max_idx, max_val)
    - If max_idx < min_idx: emits (max_idx, max_val), (min_idx, min_val)
    - If min_idx == max_idx: emits one point (min_idx, min_val) so indices stay strictly increasing.
    """
    n = int(buckets.shape[0])
    if n == 0:
        return (
            np.empty(0, dtype=np.uint64),
            np.empty(0, dtype="<f8"),
        )

    min_idx = buckets["min_idx"]
    max_idx = buckets["max_idx"]
    min_val = buckets["min_val"]
    max_val = buckets["max_val"]

    # Fast vectorized path when all buckets have distinct min_idx and max_idx.
    same_mask = min_idx == max_idx
    if not same_mask.any():
        min_first = min_idx < max_idx
        out_idx = np.empty(n * 2, dtype=np.uint64)
        out_val = np.empty(n * 2, dtype="<f8")
        out_idx[0::2] = np.where(min_first, min_idx, max_idx)
        out_val[0::2] = np.where(min_first, min_val, max_val)
        out_idx[1::2] = np.where(min_first, max_idx, min_idx)
        out_val[1::2] = np.where(min_first, max_val, min_val)
        return out_idx, out_val

    idx_list: list[int] = []
    val_list: list[float] = []
    for k in range(n):
        mi = int(min_idx[k])
        xi = int(max_idx[k])
        mv = float(min_val[k])
        xv = float(max_val[k])
        if mi < xi:
            idx_list.append(mi)
            val_list.append(mv)
            idx_list.append(xi)
            val_list.append(xv)
        elif xi < mi:
            idx_list.append(xi)
            val_list.append(xv)
            idx_list.append(mi)
            val_list.append(mv)
        else:
            idx_list.append(mi)
            val_list.append(mv)
    return (
        np.asarray(idx_list, dtype=np.uint64),
        np.asarray(val_list, dtype="<f8"),
    )


def _clip_edge_bucket(
    bucket: Any,
    *,
    edge_lo: int,
    edge_hi: int,
    window_start: int,
    window_stop: int,
    raw_fallback_reader: Callable[[int, int], NDArray[np.float64]] | None,
) -> tuple[float, float, int, int] | None:
    """Recompute extrema for a partial edge bucket when cached extrema fall outside window."""
    b_min_i = int(bucket["min_idx"])
    b_max_i = int(bucket["max_idx"])
    out_of_bounds = (
        b_min_i < window_start
        or b_min_i >= window_stop
        or b_max_i < window_start
        or b_max_i >= window_stop
    )
    if not out_of_bounds:
        return None
    if raw_fallback_reader is None:
        raise PyramidError(
            "UNALIGNED_EDGE_REQUIRES_RAW_READER",
            (
                f"Edge bucket extrema ({b_min_i}, {b_max_i}) fall outside requested window "
                f"[{window_start}, {window_stop}) and no raw_fallback_reader was provided."
            ),
            evidence={
                "window_start": window_start,
                "window_stop": window_stop,
                "edge_lo": edge_lo,
                "edge_hi": edge_hi,
            },
        )
    edge_vals = raw_fallback_reader(edge_lo, edge_hi)
    return _extrema_of_1d(edge_vals, edge_lo)


def query_pyramid_buckets_for_window(
    level_buckets: NDArray[Any],
    *,
    bucket_size: int,
    valid_samples: int,
    start: int,
    stop: int,
    target_bins: int,
    raw_fallback_reader: Callable[[int, int], NDArray[np.float64]] | None = None,
) -> tuple[NDArray[np.uint64], NDArray[np.float64]]:
    """Query exact Min/Max points for [start, stop) from a pyramid level.

    Handles non-bucket-aligned window edges cleanly so no sample outside [start, stop)
    is ever emitted and no edge spike inside [start, stop) is lost.
    """
    first_b = start // bucket_size
    last_b = (stop - 1) // bucket_size
    sub = np.array(level_buckets[first_b : last_b + 1], dtype=PYRAMID_BUCKET_DTYPE, copy=True)

    # Fix left partial bucket if start/stop clips the first bucket.
    left_lo = first_b * bucket_size
    left_hi = min((first_b + 1) * bucket_size, valid_samples)
    if start > left_lo or stop < left_hi:
        clipped = _clip_edge_bucket(
            sub[0],
            edge_lo=start,
            edge_hi=min(left_hi, stop),
            window_start=start,
            window_stop=stop,
            raw_fallback_reader=raw_fallback_reader,
        )
        if clipped is not None:
            sub[0] = clipped

    # Fix right partial bucket if distinct from left bucket and stop clips it.
    if last_b > first_b:
        right_lo = last_b * bucket_size
        right_hi = min((last_b + 1) * bucket_size, valid_samples)
        if stop < right_hi:
            clipped = _clip_edge_bucket(
                sub[-1],
                edge_lo=right_lo,
                edge_hi=stop,
                window_start=start,
                window_stop=stop,
                raw_fallback_reader=raw_fallback_reader,
            )
            if clipped is not None:
                sub[-1] = clipped

    m = int(sub.shape[0])
    if m > target_bins:
        # Partition `m` buckets into `target_bins` contiguous non-empty groups.
        edges = np.linspace(0, m, target_bins + 1, dtype=np.int64)
        group_starts = edges[:-1]
        mins = sub["min_val"]
        maxs = sub["max_val"]
        reduced: NDArray[Any] = np.empty(target_bins, dtype=PYRAMID_BUCKET_DTYPE)
        if not (np.isnan(mins).any() or np.isnan(maxs).any()):
            group_mins = np.minimum.reduceat(mins, group_starts)
            group_maxs = np.maximum.reduceat(maxs, group_starts)
            group_ids = np.repeat(np.arange(target_bins, dtype=np.int64), np.diff(edges))
            min_hits = np.flatnonzero(mins == group_mins[group_ids])
            max_hits = np.flatnonzero(maxs == group_maxs[group_ids])
            first_min_b = min_hits[np.searchsorted(min_hits, group_starts)]
            first_max_b = max_hits[np.searchsorted(max_hits, group_starts)]
            reduced["min_val"] = group_mins
            reduced["max_val"] = group_maxs
            reduced["min_idx"] = sub["min_idx"][first_min_b]
            reduced["max_idx"] = sub["max_idx"][first_max_b]
        else:
            for i in range(target_bins):
                g_lo = int(edges[i])
                g_hi = int(edges[i + 1])
                mn, mx, mn_i, mx_i = _reduce_bucket_group(sub[g_lo:g_hi])
                reduced[i] = (mn, mx, mn_i, mx_i)
        sub = reduced

    return emit_ordered_points(sub)


__all__ = [
    "build_channel_level0",
    "build_channel_pyramid_levels",
    "downsample_pyramid_level",
    "emit_ordered_points",
    "planned_bucket_sizes",
    "query_pyramid_buckets_for_window",
]
