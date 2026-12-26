"""Batched JAX kernels for the per-frame maths.

Inputs are padded to fixed sizes so XLA compiles each kernel once. On one drone the arrays are
tiny; the point is that the same functions `vmap` over many drones and run on an accelerator.
"""

from __future__ import annotations

from functools import partial

import jax
import jax.numpy as jnp
import numpy as np
from jax import Array
from jax.typing import ArrayLike

# x, y and altitude in metres, then heading and pitch in degrees.
Pose = tuple[float, float, float, float, float]

MAX_DET = 32
MAX_TRACK = 64


def camera_axes(heading_deg: ArrayLike, pitch_deg: ArrayLike) -> tuple[Array, Array, Array]:
    """Forward, right and up directions of a camera, in site coordinates."""
    h, p = jnp.deg2rad(heading_deg), jnp.deg2rad(pitch_deg)
    forward = jnp.array([jnp.sin(h) * jnp.cos(p), jnp.cos(h) * jnp.cos(p), jnp.sin(p)])
    right = jnp.array([jnp.cos(h), -jnp.sin(h), 0.0])
    return forward, right, jnp.cross(right, forward)


@jax.jit
def _pixel_to_ground(uv: Array, pose: Array, hfov_deg: ArrayLike, aspect: ArrayLike) -> Array:
    """uv: (N, 2) image fractions. pose: x, y, alt, heading, pitch."""
    forward, right, up = camera_axes(pose[3], pose[4])
    half = jnp.tan(jnp.deg2rad(hfov_deg) / 2)

    def cast(p: Array) -> Array:
        ray = forward + (2 * p[0] - 1) * half * right + (1 - 2 * p[1]) * half / aspect * up
        hits = ray[2] < -1e-3
        t = pose[2] / jnp.where(hits, -ray[2], 1.0)
        return jnp.where(hits, pose[:2] + t * ray[:2], jnp.nan)

    return jax.vmap(cast)(uv)


def pixel_to_ground(uv: np.ndarray, pose: Pose, hfov_deg: float, aspect: float) -> np.ndarray:
    """Ground position of each pixel, NaN where the ray misses the ground."""
    n = len(uv)
    out = []
    for i in range(0, n, MAX_DET):
        chunk = np.zeros((MAX_DET, 2), np.float32)
        part = uv[i : i + MAX_DET]
        chunk[: len(part)] = part
        out.append(np.asarray(_pixel_to_ground(chunk, jnp.asarray(pose, jnp.float32), hfov_deg, aspect))[: len(part)])
    return np.concatenate(out) if out else np.zeros((0, 2))


def ground_to_pixel(xy: np.ndarray, pose: Pose, hfov_deg: float, aspect: float) -> np.ndarray:
    """Inverse of pixel_to_ground, used by the simulator. NaN behind the camera."""
    forward, right, up = (np.asarray(a) for a in camera_axes(pose[3], pose[4]))
    d = np.concatenate([np.asarray(xy, float) - np.asarray(pose[:2]), np.full((len(xy), 1), -pose[2])], axis=1)
    depth = d @ forward
    half = np.tan(np.deg2rad(hfov_deg) / 2)
    with np.errstate(divide="ignore", invalid="ignore"):
        u = (d @ right / depth / half + 1) / 2
        v = (1 - d @ up / depth / half * aspect) / 2
    return np.where(depth[:, None] > 0.1, np.stack([u, v], 1), np.nan)


@jax.jit
def _inside(points: Array, polys: Array, counts: Array) -> Array:
    """Even-odd test. polys: (Z, V, 2), padded by repeating the last vertex."""

    def one(p: Array, poly: Array, n: Array) -> Array:
        nxt = jnp.where(jnp.arange(poly.shape[0]) + 1 < n, jnp.arange(poly.shape[0]) + 1, 0)
        a, b = poly, poly[nxt]
        crosses = (a[:, 1] > p[1]) != (b[:, 1] > p[1])
        dy = jnp.where(crosses, b[:, 1] - a[:, 1], 1.0)
        x = a[:, 0] + (p[1] - a[:, 1]) / dy * (b[:, 0] - a[:, 0])
        valid = jnp.arange(poly.shape[0]) < n
        return jnp.sum(crosses & valid & (p[0] < x)) % 2 == 1

    return jax.vmap(lambda p: jax.vmap(partial(one, p))(polys, counts))(points)


class ZoneIndex:
    """Finds which zone each ground point is in."""

    def __init__(self, polygons: list[list[tuple[float, float]]]) -> None:
        size = max(len(p) for p in polygons)
        self.counts = jnp.array([len(p) for p in polygons])
        self.polys = jnp.array([list(p) + [p[-1]] * (size - len(p)) for p in polygons], jnp.float32)

    def locate(self, points: np.ndarray) -> list[int | None]:
        """Index of the first polygon holding each point."""
        result: list[int | None] = []
        for i in range(0, len(points), MAX_DET):
            part = points[i : i + MAX_DET]
            padded = np.full((MAX_DET, 2), np.nan, np.float32)
            padded[: len(part)] = part
            hits = np.asarray(_inside(padded, self.polys, self.counts))[: len(part)]
            result += [int(np.argmax(row)) if row.any() else None for row in hits]
        return result


@jax.jit
def _predict_and_distance(states: Array, covs: Array, dt: ArrayLike, dets: Array) -> tuple[Array, Array, Array]:
    """Constant-velocity Kalman predict for all tracks, then track-to-detection distance."""
    # State is x, y, vx, vy: position advances by velocity times dt, and doubt (q) grows with time.
    f = jnp.eye(4).at[0, 2].set(dt).at[1, 3].set(dt)
    q = jnp.diag(jnp.array([0.25 * dt**2, 0.25 * dt**2, 0.5 * dt, 0.5 * dt]))
    pred = states @ f.T
    pcov = jax.vmap(lambda p: f @ p @ f.T + q)(covs)
    return pred, pcov, jnp.linalg.norm(pred[:, None, :2] - dets[None], axis=-1)


@jax.jit
def _update(state: Array, cov: Array, z: Array, noise: ArrayLike) -> tuple[Array, Array]:
    """One Kalman correction step."""
    h = jnp.eye(2, 4)  # we measure position, never velocity
    s = h @ cov @ h.T + noise * jnp.eye(2)
    k = cov @ h.T @ jnp.linalg.inv(s)
    return state + k @ (z - h @ state), (jnp.eye(4) - k @ h) @ cov


def predict_and_distance(states: np.ndarray, covs: np.ndarray, dt: float, dets: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Predict every track and measure its distance to every detection. Pads, then trims."""
    n, m = len(states), len(dets)
    tracks = MAX_TRACK * -(-max(n, 1) // MAX_TRACK)
    size = MAX_DET * -(-max(m, 1) // MAX_DET)
    s, c, d = np.zeros((tracks, 4), np.float32), np.zeros((tracks, 4, 4), np.float32), np.zeros((size, 2), np.float32)
    s[:n], c[:n], d[:m] = states, covs, dets
    pred, pcov, dist = _predict_and_distance(s, c, jnp.float32(dt), d)
    return np.asarray(pred)[:n], np.asarray(pcov)[:n], np.asarray(dist)[:n, :m]


def kalman_update(state: np.ndarray, cov: np.ndarray, z: np.ndarray, noise: float) -> tuple[np.ndarray, np.ndarray]:
    """Correct one track with the position it was matched to."""
    s, c = _update(jnp.asarray(state, jnp.float32), jnp.asarray(cov, jnp.float32), jnp.asarray(z, jnp.float32), noise)
    return np.asarray(s), np.asarray(c)


@jax.jit
def _change(a: Array, b: Array) -> Array:
    """1 minus the correlation of two small grey images, so uniform brightness shifts score low."""
    a, b = a - a.mean(), b - b.mean()
    return 0.5 * (1 - (a * b).sum() / jnp.maximum(jnp.sqrt((a * a).sum() * (b * b).sum()), 1e-6))


def change_score(previous: np.ndarray | None, current: np.ndarray) -> float:
    """How different two thumbnails are, from 0 (same) to 1."""
    if previous is None:
        return 1.0
    return float(_change(previous.astype(np.float32), current.astype(np.float32)))


def warm_up(zones: ZoneIndex) -> None:
    """Compile at start-up so the first frame is not slow."""
    pixel_to_ground(np.zeros((1, 2)), (0, 0, 10, 0, -90), 84, 1.78)
    zones.locate(np.zeros((1, 2)))
    predict_and_distance(np.zeros((1, 4)), np.zeros((1, 4, 4)), 1.0, np.zeros((1, 2)))
    kalman_update(np.zeros(4), np.eye(4), np.zeros(2), 1.0)
    change_score(np.zeros((36, 64)), np.ones((36, 64)))
