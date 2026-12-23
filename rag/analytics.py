"""Observed concentration series and exploratory IFT estimates."""

from collections import defaultdict
from functools import lru_cache
from math import log10
from statistics import median

import numpy as np

from .criteria import criteria


def series(rows):
    groups = defaultdict(list)
    for r in rows:
        c = r["condition"]
        if (
            r["code"] != "oil_water_ift"
            or r["unit"] != "mN/m"
            or r["value"] is None
            or not r["sources"]
        ):
            continue
        if c.get("surfactant_concentration_unit") != "wt%" or r["conc"] is None:
            continue
        if r["salt"] is None or r["temp"] is None:
            continue
        # Preserve all reported variables except the axis and database IDs.
        fixed = tuple(
            sorted(
                (k, str(v))
                for k, v in c.items()
                if k not in ("uid", "legacy_id", "surfactant_concentration")
            )
        )
        key = (r["id"], tuple(s["uid"] for s in r["sources"]), r["method"], fixed)
        groups[key].append(r)
    for group in groups.values():
        if len({r["conc"] for r in group}) >= criteria.minimum_series_points:
            yield sorted(group, key=lambda r: r["conc"])


def estimate(group, x, extrapolate):
    points = defaultdict(list)
    for r in group:
        if r["value"] > 0:
            points[r["conc"]].append(r["value"])
    xs = sorted(points)
    if len(xs) < 3 or x in points or x <= 0:
        return
    outside = x < xs[0] or x > xs[-1]
    if outside != extrapolate:
        return
    i = max(1, min(len(xs) - 1, sum(v < x for v in xs)))
    a, b = xs[i - 1 : i + 1]
    t = (x - a) / (b - a)
    if t < -1 or t > 2:
        return
    ya, yb = [log10(median(points[k])) for k in (a, b)]
    # Leave one interior concentration out at a time.
    errors = []
    for u, v, w in zip(xs, xs[1:], xs[2:]):
        pred = log10(median(points[u])) * (w - v) / (w - u) + log10(
            median(points[w])
        ) * (v - u) / (w - u)
        errors.append(abs(pred - log10(median(points[v]))))
    return {
        "value": 10 ** (ya + t * (yb - ya)),
        "support": [a, b],
        "x": x,
        "interpolation_mae_log10": sum(errors) / len(errors),
        "n": len(xs),
        "method": "Экстраполяция log₁₀ МФН" if outside else "Интерполяция log₁₀ МФН",
    }


@lru_cache(maxsize=1024)
def descriptors(smiles):
    from rdkit import Chem
    from rdkit.Chem import Descriptors as d

    mol = Chem.MolFromSmiles(smiles)
    if mol:
        return [
            d.MolWt(mol),
            d.TPSA(mol),
            d.MolLogP(mol),
            d.NumRotatableBonds(mol),
            d.NumHDonors(mol),
            d.NumHAcceptors(mol),
        ]


def features(s):
    if len(s["components"]) == 1 and s["components"][0]["smiles"]:
        return descriptors(s["components"][0]["smiles"])


class Neighbours:
    """Inverse-distance regression. Evaluate on unseen structures, refit on all rows."""

    def __init__(self, samples, rows):
        data = []
        for r in rows:
            if (
                r["code"] != "oil_water_ift"
                or r["unit"] != "mN/m"
                or r["calculated"]
                or (r["value"] or 0) <= 0
            ):
                continue
            if r["condition"].get("surfactant_concentration_unit") != "wt%" or None in (
                r["temp"],
                r["salt"],
                r["conc"],
            ):
                continue
            if r["id"] not in samples:
                continue
            s = samples[r["id"]]
            desc = features(s)
            if desc:
                data.append(
                    (
                        desc + [r["temp"], r["salt"], r["conc"]],
                        log10(r["value"]),
                        s["components"][0]["smiles"],
                        r["uid"],
                    )
                )
        if len({d[2] for d in data}) < 10:
            raise ValueError("Недостаточно структур для проверки модели.")
        X, y, groups, self.ids = zip(*data)
        self.groups = np.array(groups)
        self.X = np.array(X)
        self.y = np.array(y)
        unique = sorted(set(groups))
        test = set(unique[::5])
        mask = np.array([g in test for g in groups])
        errors = [
            abs(self.predict(x, ~mask)[0] - v)
            for x, v in zip(self.X[mask], self.y[mask])
        ]
        self.report = {
            "n": len(y),
            "structures": len(unique),
            "test_structures": len(test),
            "test_rows": len(errors),
            "mae_log10": float(np.mean(errors)),
            "baseline_mae_log10": float(
                np.mean(abs(self.y[mask] - np.median(self.y[~mask])))
            ),
        }

    def predict(self, x, mask):
        scale = self.X[mask].std(axis=0)
        d = np.linalg.norm((self.X - x) / np.where(scale > 0, scale, 1), axis=1)
        indices = np.argsort(np.where(mask, d, np.inf))[:7]
        return float(
            np.average(self.y[indices], weights=1 / (d[indices] + 0.05))
        ), indices

    def run(self, s, temp, salt, conc, exclude_structure=False):
        desc = features(s)
        if not desc:
            return
        x = np.array(desc + [temp, salt, conc])
        if np.any(x < self.X.min(axis=0)) or np.any(x > self.X.max(axis=0)):
            return
        mask = np.ones(len(self.y), dtype=bool)
        if exclude_structure:
            mask = self.groups != s["components"][0]["smiles"]
        value, idx = self.predict(x, mask)
        return dict(
            method="kNN · 7 соседей · log₁₀ МФН",
            value=10**value,
            x=conc,
            temp=temp,
            salt=salt,
            exclude_structure=exclude_structure,
            support=[self.ids[i] for i in idx],
            **self.report,
        )
