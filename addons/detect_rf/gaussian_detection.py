"""Independent Poisson detection of one axis-aligned Gaussian RF on a count map.

The source for the desktop add-on copy is RF/rflocate/gaussian_detection.py.
"""

import numpy as np

from RF.rflocate._cache import build_rf_result_cache_key
from RF.rflocate.results import RFResult


def detect_gaussian_rf(count_map, *, polarity="excitatory", min_delta_bic=10.0, x_period=None):
    """Compare a signed Gaussian plus offset with a spatially constant rate.

    The input is one unit's counts summed across one response window. Exposure
    is presentations times window duration. BIC uses the number of observed
    spatial bins; the Gaussian adds five parameters to the one-rate null.
    The mask covers observed bins at half the fitted amplitude or higher.
    Optional periodic distances and fitted widths use the native x units.
    """
    if polarity not in ("excitatory", "inhibitory"):
        raise ValueError("Choose excitatory or inhibitory detection.")
    if not np.isfinite(min_delta_bic) or min_delta_bic < 0:
        raise ValueError("Minimum ΔBIC must be a finite, nonnegative number.")
    if count_map.n_time_bins != 1 or count_map.metadata.get("responseUnits", "spike_count") != "spike_count":
        raise ValueError("Gaussian detection requires counts summed across one response window.")
    if count_map.presentation_counts is None:
        raise ValueError("Gaussian detection requires stimulus presentation counts.")
    x = np.asarray(count_map.x_positions, dtype=float)
    y = np.asarray(count_map.y_positions, dtype=float)
    counts = np.asarray(count_map.to_2d_array(), dtype=float)
    t0, t1 = count_map.time_window_s
    exposure = np.asarray(count_map.presentation_counts, dtype=float) * (t1 - t0)
    if np.any(counts < 0) or np.any(exposure < 0) or np.any(np.isinf(counts)) or np.any(np.isinf(exposure)):
        raise ValueError("Counts and exposure must be nonnegative.")
    if not (np.isfinite(x).all() and np.isfinite(y).all()):
        raise ValueError("Gaussian detection requires finite spatial coordinates.")
    observed = np.isfinite(counts) & np.isfinite(exposure) & (exposure > 0)
    iy, ix = np.nonzero(observed)
    if len(ix) <= 6 or np.unique(x[ix]).size < 3 or np.unique(y[iy]).size < 3:
        raise ValueError("A 2D Gaussian needs at least three sampled positions on each axis and seven observed bins.")
    if x_period is not None and (not np.isfinite(x_period) or x_period <= np.ptp(x)):
        raise ValueError("The horizontal period must exceed the span of the native x centers.")

    # Optimize in field-width units so degrees, pixels and uneven axis scales
    # give the optimizer comparable steps. Only observed bins enter either fit.
    x_scale = x_period if x_period is not None else np.ptp(x)
    y_scale = np.ptp(y)
    xx = (x[ix] - x.min()) / x_scale
    yy = (y[iy] - y.min()) / y_scale
    if not observed.all() and np.linalg.matrix_rank(np.column_stack((np.ones_like(xx), xx, yy, xx**2, yy**2))) < 5:
        raise ValueError("The sampled positions cannot resolve two independent Gaussian widths.")
    n, e = counts[observed], exposure[observed]
    total = n.sum()
    null_rate = total / e.sum()
    penalty = 5.0 * np.log(n.size)
    score = -penalty
    fit = None
    mask = np.zeros_like(observed)
    center = np.zeros_like(observed)
    if total and not np.allclose(n / e, null_rate, rtol=1e-12, atol=0):
        from scipy.optimize import minimize

        greater = polarity == "excitatory"
        sign = 1 if greater else -1
        min_sx = np.median(np.diff(np.unique((x - x.min()) / x_scale))) / 2
        min_sy = np.median(np.diff(np.unique((y - y.min()) / y_scale))) / 2

        def profile(params):
            a, cx, cy, log_sx, log_sy = params
            dx = xx - cx
            if x_period is not None:
                dx = (dx + 0.5) % 1.0 - 0.5
            sx, sy = np.exp(log_sx), np.exp(log_sy)
            ux, uy = dx / sx, (yy - cy) / sy
            g = np.exp(-0.5 * (ux * ux + uy * uy))
            change = g - 1 if greater else -g
            return 1 + a * change, g, change, ux, uy, sx, sy

        def objective(params):
            shape, g, change, ux, uy, sx, sy = profile(params)
            weighted_shape = e @ shape
            # Profile out the overall rate analytically. Dividing by the total
            # spike count keeps the objective well scaled for high-exposure bins.
            loss = np.log(weighted_shape / e.sum()) - (n @ np.log(shape)) / total
            w = e / weighted_shape - n / (total * shape)
            wg = w * (sign * params[0]) * g
            return loss, np.array([w @ change, wg @ ux / sx, wg @ uy / sy,
                                   wg @ (ux * ux), wg @ (uy * uy)])

        # The strongest rate contrast and strongest Poisson residual can occur
        # in different bins when there are unequal numbers of presentations.
        starts = dict.fromkeys([np.argmax(sign * (n / e - null_rate)),
                                np.argmax(sign * (n - e * null_rate) / np.sqrt(e))])
        bounds = [(0., 1. - 1e-9), (-0.5, 1.5) if x_period is not None else (0., 1.),
                  (0., 1.), (np.log(min_sx), 0.), (np.log(min_sy), 0.)]
        candidates = []
        for idx in starts:
            for width in (0.12, 0.32):
                initial = (0.5, xx[idx], yy[idx], np.log(max(width, min_sx)), np.log(max(width, min_sy)))
                result = minimize(objective, initial, jac=True, bounds=bounds, method="L-BFGS-B",
                                  options={"ftol": 1e-13, "gtol": 1e-9, "maxiter": 350})
                if result.success and np.isfinite(result.fun):
                    candidates.append(result)
        if not candidates:
            raise ValueError("The Gaussian fit did not converge.")
        best = min(candidates, key=lambda candidate: candidate.fun)
        shape, g, _, _, _, sx, sy = profile(best.x)
        a, cx, cy = best.x[:3]
        scale = total / (e @ shape)
        score = max(0., -2 * total * best.fun) - penalty
        fit = dict(center_x=float(x.min() + (cx % 1 if x_period is not None else cx) * x_scale),
                   center_y=float(y.min() + cy * y_scale), sigma_x=float(sx * x_scale),
                   sigma_y=float(sy * y_scale), offset_hz=float(scale * (1 - a) if greater else scale),
                   amplitude_hz=float(sign * scale * a))
        if score >= min_delta_bic:
            mask[observed] = g >= 0.5
            if mask.any():
                idx = np.argmax(g)
                center[iy[idx], ix[idx]] = True

    manifest = dict(schema_name="rfmapping-rf-result", detector_algorithm="poisson-gaussian-2d-v1",
                    grid_shape=list(mask.shape), storage_shape=[1, *mask.shape],
                    x_positions=x.tolist(), y_positions=y.tolist(), source_path=str(count_map.source_path),
                    time_range_s=[t0, t1], response_units="Hz", response_normalization="presentation_count_time",
                    parameters=dict(alternative="greater" if polarity == "excitatory" else "less",
                                    min_delta_bic=float(min_delta_bic), half_max_fraction=0.5, x_period=x_period),
                    gaussian=dict(fit=fit, delta_bic=float(score), observed_bins=int(n.size), null_rate_hz=float(null_rate)))
    ids = np.array([count_map.unit_id], dtype=np.int64)
    key = build_rf_result_cache_key(manifest=manifest, arrays=dict(
        responses=counts.reshape(1, -1), exposure_s=exposure, position_ids=np.arange(counts.size),
        stratum_ids=None, unit_ids=ids, x_positions=x, y_positions=y))
    return RFResult(mask[None], center[None], ids, manifest, key)
