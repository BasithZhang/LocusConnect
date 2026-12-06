"""Booth, sponsor and organizer insights from an exported venue run (Phase 1 of the analytics plan: no hardware).

    <venue-sim>/.venv/Scripts/python.exe scripts/venue_insights.py              # every run with no insights.json yet
    <venue-sim>/.venv/Scripts/python.exe scripts/venue_insights.py --all        # recompute every run
    <venue-sim>/.venv/Scripts/python.exe scripts/venue_insights.py nycu_festival nycu_full_event

Reads data/venues/<run>/{meta,map,org_zones,moments}.json, truth.bin and readings.bin; writes
data/venues/<run>/insights.json, served by GET /api/venue/insights?run=<run> and shown on the Insights page.

Everything is computed twice: from the exact simulated positions ("truth") and from the UWB fixes the fog node would
have ("uwb": each tag's newest reading that has arrived, at most 1 s old), so the page can show how far UWB error moves
each number.

Definitions (starting values, to be tuned in a pilot):
  near a booth     within RING_M of the booth footprint; a person near several booths belongs to the nearest one
  session          consecutive samples near the same booth; gaps up to GAP_S are bridged
  passer-by        any session at the booth (every person who came within RING_M)
  visitor          a session of at least VISIT_S;   engaged: a session of at least ENGAGED_S
  engagement rate  engaged people / passers-by;     visit rate: visitors / passers-by
  spot tier        by passers-by (traffic past the spot, which the location decides): top 20 % prime, bottom 30 % low
  attraction index visitors / median visitors over all booths x 100 (100 = a typical booth)
  crowded cell     a 1 m x 1 m cell holding 5 or more people (the dashboard's rule), from exact positions
"""
import json
import math
import struct
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
VENUES = ROOT / "data" / "venues"
RING_M = 3.0
GAP_S = 2.0
VISIT_S = 10.0
ENGAGED_S = 60.0
STALE_S = 1.0
CELL_M = 1.0
CELL_PEOPLE = 5
DWELL_BINS = [10, 20, 30, 45, 60, 90, 120, 180, 300]
SHOW_WINDOW_S = 120.0
TOP_PAIRS = 15


# ------------------------------------------------------------------ geometry
def in_ring(px, py, ring):
    """Even-odd point-in-polygon for arrays of points."""
    inside = np.zeros(px.shape, bool)
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        if y1 == y2:
            continue
        cross = ((y1 > py) != (y2 > py)) & (px < (x2 - x1) * (py - y1) / (y2 - y1) + x1)
        inside ^= cross
    return inside


def in_zone(px, py, rings):
    """rings = [{'outer': [...], 'holes': [[...]]}]"""
    out = np.zeros(px.shape, bool)
    for r in rings:
        m = in_ring(px, py, r["outer"])
        for h in r.get("holes") or []:
            m &= ~in_ring(px, py, h)
        out |= m
    return out


def dist_to_ring(px, py, ring):
    """Distance from points to a polygon's boundary (0 inside)."""
    d = np.full(px.shape, np.inf)
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy
        u = np.clip(((px - x1) * dx + (py - y1) * dy) / L2, 0, 1) if L2 else np.zeros(px.shape)
        d = np.minimum(d, np.hypot(px - (x1 + u * dx), py - (y1 + u * dy)))
    d[in_ring(px, py, ring)] = 0.0
    return d


def centroid(ring):
    a = np.array(ring[:-1] if ring[0] == ring[-1] else ring, float)
    return float(a[:, 0].mean()), float(a[:, 1].mean())


def bbox(rings):
    pts = np.array([p for r in rings for p in r["outer"]], float)
    return pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()


# ------------------------------------------------------------------ data
def load_tracks(d, meta):
    """Exact positions as (T, N) arrays with NaN where a person is not on site."""
    T = meta["times"]
    raw = (d / "truth.bin").read_bytes()
    off, rows = 0, []
    nmax = 0
    for _ in range(T):
        (cnt,) = struct.unpack_from("<I", raw, off); off += 4
        rec = np.frombuffer(raw, dtype=[("k", "<u4"), ("x", "<f4"), ("y", "<f4")], count=cnt, offset=off)
        off += 12 * cnt
        rows.append(rec)
        if cnt:
            nmax = max(nmax, int(rec["k"].max()) + 1)
    X = np.full((T, nmax), np.nan, np.float32)
    Y = np.full((T, nmax), np.nan, np.float32)
    for i, rec in enumerate(rows):
        X[i, rec["k"]] = rec["x"]
        Y[i, rec["k"]] = rec["y"]
    return X, Y


def load_fixes(d, meta, n_tags):
    """UWB fixes at each sample time: the newest arrived reading of each tag, at most STALE_S old (else NaN)."""
    T, dt = meta["times"], meta["sample_interval_s"]
    rec = np.fromfile(d / "readings.bin", dtype=[("a", "<f4"), ("t", "<f4"), ("k", "<u4"), ("x", "<f4"), ("y", "<f4")])
    times = np.arange(T) * dt
    X = np.full((T, n_tags), np.nan, np.float32)
    Y = np.full((T, n_tags), np.nan, np.float32)
    order = np.argsort(rec["k"], kind="stable")          # stays sorted by arrival inside each tag
    ks = rec["k"][order]
    bounds = np.searchsorted(ks, np.arange(n_tags + 1))
    for k in range(n_tags):
        s = order[bounds[k]:bounds[k + 1]]
        if not len(s):
            continue
        a, t = rec["a"][s], rec["t"][s]
        j = np.searchsorted(a, times + 1e-6, side="right") - 1
        ok = j >= 0
        jj = np.where(ok, j, 0)
        ok &= t[jj] >= times - STALE_S - 1e-6
        X[ok, k] = rec["x"][s][jj[ok]]
        Y[ok, k] = rec["y"][s][jj[ok]]
    return X, Y


# ------------------------------------------------------------------ analysis
def assign_booths(X, Y, booths):
    """(T, N) int16: index of the nearest booth within RING_M, -1 if none (or not on site)."""
    best = np.full(X.shape, np.inf, np.float32)
    idx = np.full(X.shape, -1, np.int16)
    present = ~np.isnan(X)
    for b, bo in enumerate(booths):
        x0, y0, x1, y1 = bo["bbox"]
        m = present & (X >= x0 - RING_M) & (X <= x1 + RING_M) & (Y >= y0 - RING_M) & (Y <= y1 + RING_M)
        if not m.any():
            continue
        d = dist_to_ring(X[m].astype(float), Y[m].astype(float), bo["ring"])
        cur = best[m]
        win = (d <= RING_M) & (d < cur)
        cur[win] = d[win]
        best[m] = cur
        ii = idx[m]
        ii[win] = b
        idx[m] = ii
    return idx


def sessions(assign, dt):
    """Per person, the ordered booth sessions: list of (booth, start_index, end_index_exclusive)."""
    gap = int(round(GAP_S / dt))
    out = []
    T, N = assign.shape
    for k in range(N):
        col = assign[:, k]
        nz = np.flatnonzero(col >= 0)
        if not len(nz):
            out.append([])
            continue
        v = col[nz]
        # runs of the same booth over consecutive indices, gaps <= gap bridged
        brk = np.flatnonzero((np.diff(nz) > gap + 1) | (np.diff(v) != 0)) + 1
        starts = np.r_[0, brk]
        ends = np.r_[brk, len(nz)]
        out.append([(int(v[s]), int(nz[s]), int(nz[e - 1]) + 1) for s, e in zip(starts, ends)])
    return out


def booth_stats(assign, sess, booths, dt, times, shows):
    nb = len(booths)
    T = assign.shape[0]
    longest = [dict() for _ in range(nb)]           # person -> longest session (s)
    durs = [[] for _ in range(nb)]
    for k, ss in enumerate(sess):
        for b, s, e in ss:
            L = (e - s) * dt
            if L > longest[b].get(k, 0):
                longest[b][k] = L
            if L >= VISIT_S:
                durs[b].append(L)
    # occupancy over time per booth
    occ = np.zeros((T, nb), np.int32)
    valid = assign >= 0
    ti, _ = np.nonzero(valid)
    np.add.at(occ, (ti, assign[valid].astype(np.int64)), 1)
    minute = (times // 60).astype(int)
    nmin = minute.max() + 1
    occ_min = np.zeros((nmin, nb))
    np.add.at(occ_min, minute, occ)
    occ_min /= np.bincount(minute, minlength=nmin)[:, None]
    rows = []
    for b, bo in enumerate(booths):
        lv = np.array(list(longest[b].values()) or [0.0])
        passers = len(longest[b])
        visitors = int((lv >= VISIT_S).sum()) if passers else 0
        engaged = int((lv >= ENGAGED_S).sum()) if passers else 0
        dd = np.array(durs[b]) if durs[b] else None
        show = []
        for ts in shows:
            pre = (times >= ts - SHOW_WINDOW_S) & (times < ts)
            dur = (times >= ts) & (times < ts + SHOW_WINDOW_S)
            a, c = occ[pre, b].mean() if pre.any() else 0.0, occ[dur, b].mean() if dur.any() else 0.0
            show.append({"before": round(float(a), 2), "during": round(float(c), 2),
                         "change": round(float((c - a) / a), 3) if a > 0.05 else None})
        rows.append({"id": bo["id"], "name": bo["name"], "passers": passers, "visitors": visitors, "engaged": engaged,
                     "visit_rate": round(visitors / passers, 3) if passers else None,
                     "engagement_rate": round(engaged / passers, 3) if passers else None,
                     "dwell_median": round(float(np.median(dd)), 1) if dd is not None else None,
                     "dwell_p90": round(float(np.percentile(dd, 90)), 1) if dd is not None else None,
                     "dwell_mean": round(float(dd.mean()), 1) if dd is not None else None,
                     "sessions": len(durs[b]),
                     "peak_occ": int(occ[:, b].max()), "peak_t": float(times[int(occ[:, b].argmax())]),
                     "mean_occ": round(float(occ[:, b].mean()), 2),
                     "occ_min": [round(float(v), 2) for v in occ_min[:, b]],
                     "show": show})
    # spot tier and attraction index
    p = np.array([r["passers"] for r in rows], float)
    v = np.array([r["visitors"] for r in rows], float)
    hi, lo = (np.percentile(p, 80), np.percentile(p, 30)) if len(p) else (0, 0)
    med = float(np.median(v)) if len(v) else 0
    order = np.argsort(-v, kind="stable")
    for rank, b in enumerate(order, 1):
        rows[b]["rank"] = rank
    for r in rows:
        r["tier"] = "prime" if r["passers"] >= hi else ("low" if r["passers"] <= lo else "standard")
        r["attraction"] = round(r["visitors"] / med * 100) if med else None
    hist = np.histogram(np.concatenate([np.array(x) for x in durs if x]) if any(durs) else np.array([]),
                        bins=DWELL_BINS + [1e9])[0]
    return rows, [int(h) for h in hist], occ


def journeys(sess, booths, dt):
    names = [b["name"] for b in booths]
    pairs, per_person, came, went = {}, [], {}, {}
    for ss in sess:
        visits = [b for b, s, e in ss if (e - s) * dt >= VISIT_S]
        seq = [b for i, b in enumerate(visits) if i == 0 or b != visits[i - 1]]
        if ss:
            per_person.append(len(set(seq)))
        for a, b in zip(seq, seq[1:]):
            pairs[(a, b)] = pairs.get((a, b), 0) + 1
            went.setdefault(a, {}).setdefault(b, 0); went[a][b] += 1
            came.setdefault(b, {}).setdefault(a, 0); came[b][a] += 1
    top = sorted(pairs.items(), key=lambda kv: -kv[1])[:TOP_PAIRS]
    cnt = np.bincount(per_person) if per_person else np.array([0])
    def best(dct, b):
        return [{"booth": names[o], "n": n} for o, n in sorted(dct.get(b, {}).items(), key=lambda kv: -kv[1])[:3]]
    return ({"pairs": [{"from": names[a], "to": names[b], "n": n} for (a, b), n in top],
             "booths_per_person": [int(c) for c in cnt[:16]],
             "mean_booths": round(float(np.mean(per_person)), 2) if per_person else 0.0,
             "next": {names[b]: best(went, b) for b in range(len(booths))},
             "prev": {names[b]: best(came, b) for b in range(len(booths))}})


def gate_flow(X, Y, times, gates_in, gates_out):
    """Arrivals per minute by nearest entrance (first sample on site, after t = 0) and departures by nearest exit
    (last sample on site, before the end, within 25 m of an exit)."""
    T, N = X.shape
    present = ~np.isnan(X)
    seen = present.any(0)
    first = np.where(seen, present.argmax(0), -1)
    last = np.where(seen, T - 1 - present[::-1].argmax(0), -1)
    minute = (times // 60).astype(int)
    nmin = int(minute.max()) + 1
    def assign(ids, gates, maxd):
        out = {g["id"]: np.zeros(nmin, int) for g in gates}
        other = 0
        for k in ids:
            i = first[k] if gates is gates_in else last[k]
            x, y = float(X[i, k]), float(Y[i, k])
            dd = [math.hypot(x - g["c"][0], y - g["c"][1]) for g in gates]
            j = int(np.argmin(dd)) if dd else -1
            if j >= 0 and dd[j] <= maxd:
                out[gates[j]["id"]][minute[i]] += 1
            else:
                other += 1
        return out, other
    arr_ids = np.flatnonzero(seen & (first > 0))
    dep_ids = np.flatnonzero(seen & (last < T - 1))
    a, a_other = assign(arr_ids, gates_in, 1e9) if gates_in else ({}, len(arr_ids))
    dp, d_other = assign(dep_ids, gates_out, 25.0) if gates_out else ({}, len(dep_ids))
    on_site = present.sum(1)
    def rows(dct, gates):
        return [{"id": g["id"], "name": g["name"], "width_m": g["w"], "per_min": [int(v) for v in dct[g["id"]]],
                 "total": int(dct[g["id"]].sum()), "peak": int(dct[g["id"]].max()),
                 "peak_min": int(dct[g["id"]].argmax())} for g in gates]
    return {"in": rows(a, gates_in), "out": rows(dp, gates_out), "in_other": int(a_other), "out_other": int(d_other),
            "already_inside": int((seen & (first == 0)).sum()),
            "still_inside": int((seen & (last == T - 1)).sum()),
            "on_site": [int(v) for v in on_site[::int(round(10 / (times[1] - times[0])))]]}   # every 10 s


def zone_report(X, Y, times, org, moments, dt):
    T, N = X.shape
    minute = (times // 60).astype(int)
    nmin = int(minute.max()) + 1
    counts = np.zeros((T, len(org)), np.int32)
    crowded = np.zeros((T, len(org)), np.int32)              # crowded 1 m cells inside the zone
    cell_zone = {}
    def zone_of_cell(c):
        if c not in cell_zone:
            cx, cy = np.array([c[0] * CELL_M + CELL_M / 2]), np.array([c[1] * CELL_M + CELL_M / 2])
            cell_zone[c] = next((j for j, z in enumerate(org) if in_zone(cx, cy, z["rings"])[0]), -1)
        return cell_zone[c]
    present = ~np.isnan(X)
    for j, z in enumerate(org):
        x0, y0, x1, y1 = z["bbox"]
        m = present & (X >= x0) & (X <= x1) & (Y >= y0) & (Y <= y1)
        ti, ki = np.nonzero(m)
        inz = in_zone(X[ti, ki].astype(float), Y[ti, ki].astype(float), z["rings"])
        np.add.at(counts[:, j], ti[inz], 1)
    total_crowded = np.zeros(T, np.int32)
    for i in range(T):
        p = present[i]
        if not p.any():
            continue
        cx = np.floor(X[i, p] / CELL_M).astype(np.int64)
        cy = np.floor(Y[i, p] / CELL_M).astype(np.int64)
        key = cx * 100003 + cy
        u, c = np.unique(key, return_counts=True)
        hot = u[c >= CELL_PEOPLE]
        total_crowded[i] = len(hot)
        if len(hot):
            sel = np.isin(key, hot)
            pairs = set(zip(cx[sel].tolist(), cy[sel].tolist()))
            for c_ in pairs:
                j = zone_of_cell(c_)
                if j >= 0:
                    crowded[i, j] += 1
    rows = []
    for j, z in enumerate(org):
        c = counts[:, j]
        cm = np.zeros(nmin); np.add.at(cm, minute, c); cm /= np.bincount(minute, minlength=nmin)
        rows.append({"id": z["id"], "name": z["name"], "kind": z["kind"], "area_m2": z["area"],
                     "peak": int(c.max()), "peak_t": float(times[int(c.argmax())]),
                     "peak_density": round(float(c.max() / z["area"]), 2) if z["area"] else None,
                     "mean": round(float(c.mean()), 1),
                     "crowded_s": round(float((crowded[:, j] > 0).sum() * dt), 1),
                     "max_crowded_cells": int(crowded[:, j].max()),
                     "busiest_min": int(cm.argmax()), "per_min": [round(float(v), 1) for v in cm]})
    on_site = present.sum(1)
    out = {"zones": rows, "peak_on_site": int(on_site.max()), "peak_on_site_t": float(times[int(on_site.argmax())]),
           "people": int(present.any(0).sum()), "crowded_s": round(float((total_crowded > 0).sum() * dt), 1),
           "max_crowded_cells": int(total_crowded.max()), "max_crowded_t": float(times[int(total_crowded.argmax())]),
           "crowded_per_10s": [int(v) for v in total_crowded[::int(round(10 / dt))]]}
    # mean stay on site
    seen = present.any(0)
    stay = present.sum(0)[seen] * dt
    out["mean_stay_s"] = round(float(stay.mean()), 1) if len(stay) else None
    ev = next((m["t"] for m in moments if m.get("kind") == "evacuation"), None)
    if ev is not None:
        i0 = int(np.searchsorted(times, ev))
        n0 = int(on_site[i0])
        left = np.flatnonzero(on_site[i0:] <= max(0, round(n0 * 0.05)))
        out["evacuation"] = {"start": ev, "people": n0,
                             "t95": round(float(times[i0 + left[0]] - ev), 1) if len(left) else None,
                             "remaining_at_end": int(on_site[-1]),
                             "remaining_share": round(on_site[-1] / n0, 3) if n0 else None}
    return out


def agreement(truth_rows, uwb_rows):
    def spearman(a, b):
        a, b = np.asarray(a, float), np.asarray(b, float)
        if len(a) < 3 or a.std() == 0 or b.std() == 0:
            return None
        ra, rb = a.argsort().argsort().astype(float), b.argsort().argsort().astype(float)
        return round(float(np.corrcoef(ra, rb)[0, 1]), 3)
    out = {}
    for key in ("passers", "visitors", "engaged", "dwell_median"):
        a = [r[key] for r in truth_rows]
        b = [u[key] for u in uwb_rows]
        pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
        err = [abs(y - x) / x for x, y in pairs if x]
        out[key] = {"spearman": spearman([p[0] for p in pairs], [p[1] for p in pairs]),
                    "median_abs_pct_error": round(float(np.median(err)), 3) if err else None,
                    "total_truth": round(float(sum(p[0] for p in pairs)), 1),
                    "total_uwb": round(float(sum(p[1] for p in pairs)), 1)}
    out["tier_match"] = round(sum(r["tier"] == u["tier"] for r, u in zip(truth_rows, uwb_rows)) / len(truth_rows), 3) \
        if truth_rows else None
    out["top10_overlap"] = len({r["name"] for r in truth_rows if r["rank"] <= 10} &
                               {u["name"] for u in uwb_rows if u["rank"] <= 10}) if truth_rows else None
    return out


# ------------------------------------------------------------------ driver
def run(run_id):
    t0 = time.time()
    d = VENUES / run_id
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    mp = json.loads((d / "map.json").read_text(encoding="utf-8"))
    org_raw = json.loads((d / "org_zones.json").read_text(encoding="utf-8")).get("zones", []) \
        if (d / "org_zones.json").exists() else []
    moments = json.loads((d / "moments.json").read_text(encoding="utf-8")) if (d / "moments.json").exists() else []
    dt = meta["sample_interval_s"]
    layout = mp.get("layout") or []
    booths = []
    for e in layout:
        if e.get("type") == "booth" and e.get("part", "footprint") == "footprint" and e.get("rings"):
            ring = e["rings"][0]["outer"]
            num = e["id"].split("_")[-1]
            booths.append({"id": e["id"], "name": f"Booth {num}" if e["name"] == e["id"] else e["name"],
                           "ring": ring, "bbox": bbox(e["rings"]), "c": centroid(ring)})
    def gates(kind):
        out = []
        for e in layout:
            if e.get("type") == kind and e.get("part", "footprint") == "footprint" and e.get("rings"):
                ring = e["rings"][0]["outer"]
                a = np.array(ring, float)
                sides = np.hypot(*np.diff(a, axis=0).T)
                num = e["id"].split("_")[-1]
                out.append({"id": e["id"], "name": f"{kind.title()} {num}" if e["name"] == e["id"] else e["name"],
                            "c": centroid(ring), "w": round(float(sides.max()), 1)})
        return out
    gin, gout = gates("entrance"), gates("exit")
    org = [{"id": z["id"], "name": z.get("name") or z["id"], "kind": z.get("kind", "block"),
            "area": float(z.get("area_m2") or 0), "rings": z["rings"], "bbox": bbox(z["rings"])}
           for z in org_raw if z.get("rings")]
    shows = [m["t"] for m in moments if m.get("kind") == "show"]

    X, Y = load_tracks(d, meta)
    times = np.arange(X.shape[0]) * dt
    res = {"run": run_id, "title": meta.get("title"), "location": meta.get("location"),
           "behaviour": meta.get("behaviour"), "people": meta.get("people"), "duration_s": meta.get("duration_s"),
           "sample_s": dt, "moments": moments,
           "rules": {"ring_m": RING_M, "gap_s": GAP_S, "visit_s": VISIT_S, "engaged_s": ENGAGED_S,
                     "cell_m": CELL_M, "cell_people": CELL_PEOPLE, "show_window_s": SHOW_WINDOW_S,
                     "dwell_bins": DWELL_BINS, "tiers": "prime = top 20 % passers-by, low = bottom 30 %"},
           "geometry": {"bounds": mp.get("bounds"), "walkable": mp.get("walkable"), "buildings": mp.get("buildings"),
                        "layout": [{"id": e["id"], "type": e["type"], "part": e.get("part"), "rings": e["rings"]}
                                   for e in layout if e.get("rings")],
                        "booths": [{"id": b["id"], "name": b["name"], "ring": b["ring"]} for b in booths]},
           "sources": {}}
    res["zones"] = zone_report(X, Y, times, org, moments, dt)
    res["gates"] = gate_flow(X, Y, times, gin, gout)
    for src in ("truth", "uwb"):
        if src == "uwb":
            if not (d / "readings.bin").exists():
                break
            n = X.shape[1]
            del X, Y
            X, Y = load_fixes(d, meta, n)
        a = assign_booths(X, Y, booths) if booths else None
        if a is None:
            res["sources"][src] = {"booths": [], "dwell_hist": [], "journeys": None}
            continue
        ss = sessions(a, dt)
        rows, hist, occ = booth_stats(a, ss, booths, dt, times, shows)
        total = occ.sum(1)
        res["sources"][src] = {"booths": rows, "dwell_hist": hist, "journeys": journeys(ss, booths, dt),
                               "at_booths_per_10s": [int(v) for v in total[::int(round(10 / dt))]]}
    if booths and "uwb" in res["sources"]:
        res["agreement"] = agreement(res["sources"]["truth"]["booths"], res["sources"]["uwb"]["booths"])
    res["seconds"] = round(time.time() - t0, 1)
    (d / "insights.json").write_text(json.dumps(res, separators=(",", ":")), encoding="utf-8")
    tb = res["sources"].get("truth", {}).get("booths") or []
    print(f"{run_id}: {len(booths)} booths, {res['zones']['people']} people, "
          f"median engagement {np.median([r['engagement_rate'] or 0 for r in tb]) if tb else 0:.2f}, "
          f"{res['seconds']} s", flush=True)


def main(argv):
    runs = sorted(p.name for p in VENUES.iterdir() if (p / "meta.json").exists() and (p / "truth.bin").exists())
    picked = [a for a in argv if not a.startswith("--")]
    if picked:
        runs = [r for r in runs if r in picked]
    elif "--all" not in argv:
        runs = [r for r in runs if not (VENUES / r / "insights.json").exists()]
    for r in runs:
        try:
            run(r)
        except Exception as e:                                   # keep going: one broken run must not stop the rest
            print(f"{r}: FAILED {type(e).__name__}: {e}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
