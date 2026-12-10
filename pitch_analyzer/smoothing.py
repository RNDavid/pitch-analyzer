"""Clean up per-frame landmark tracks: fill gaps, drop one-frame glitches, smooth."""

from __future__ import annotations

import numpy as np


def fill_gaps(x: np.ndarray) -> np.ndarray:
    """Linearly interpolate NaNs along axis 0 (time), independently per column."""
    x = np.array(x, dtype=float, copy=True)
    flat = x.reshape(x.shape[0], -1)
    t = np.arange(x.shape[0])
    for c in range(flat.shape[1]):
        col = flat[:, c]
        ok = ~np.isnan(col)
        if ok.all() or not ok.any():
            continue
        col[~ok] = np.interp(t[~ok], t[ok], col[ok])
    return flat.reshape(x.shape)


def median_filter(x: np.ndarray, window: int = 5) -> np.ndarray:
    """Running median along time; removes single-frame jumps (e.g. a left/right swap)."""
    if window <= 1 or x.shape[0] < window:
        return x
    pad = window // 2
    padded = np.concatenate([np.repeat(x[:1], pad, 0), x, np.repeat(x[-1:], pad, 0)])
    windows = np.lib.stride_tricks.sliding_window_view(padded, window, axis=0)
    return np.median(windows, axis=-1)


def gaussian_smooth(x: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian smoothing along time with edge padding."""
    if sigma <= 0:
        return x
    radius = max(1, int(round(3 * sigma)))
    k = np.exp(-0.5 * (np.arange(-radius, radius + 1) / sigma) ** 2)
    k /= k.sum()
    padded = np.concatenate([np.repeat(x[:1], radius, 0), x, np.repeat(x[-1:], radius, 0)])
    flat = padded.reshape(padded.shape[0], -1)
    out = np.stack([np.convolve(flat[:, c], k, mode="valid") for c in range(flat.shape[1])], axis=1)
    return out.reshape((x.shape[0],) + x.shape[1:])


def clean(x: np.ndarray, sigma: float, median_window: int = 5) -> np.ndarray:
    return gaussian_smooth(median_filter(fill_gaps(x), median_window), sigma)
