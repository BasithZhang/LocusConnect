"""Time-resolved venue state for the Crowd Companion (attendee app) and the organizer's live operations view.

    <venue-sim>/.venv/Scripts/python.exe scripts/venue_live.py               # runs with booths and no live.json yet
    <venue-sim>/.venv/Scripts/python.exe scripts/venue_live.py --all
    <venue-sim>/.venv/Scripts/python.exe scripts/venue_live.py nycu_full_event

Writes data/venues/<run>/live.json (served by GET /api/companion/data?run=<run>), every FRAME_S seconds of the run:
  zones    people, density, crowded 1 m cells, crowd pressure, heat (WBGT), sound, CO2, PM2.5, sensor estimate
  booths   people near, people queuing (standing), estimated wait
  cells    1 m cells holding 2+ people (for crowd-aware routes and the risk map)
  forecast crowded cells and zone counts 5 minutes ahead (linear trend over the last 2 minutes) and how it scored
plus static data: a 1 m walkable grid, the booth catalog (data/venues/<run>/booths.json, made here once with sample
content for organizers to edit), the virtual environmental sensors and 40 sample visitors' tracks ("You are ...").

Models and their assumptions (simulation only; every constant is a stated assumption, not a measurement):
  heat     WBGT in sun from air temperature and humidity (Australian Bureau of Meteorology approximation
           0.567 Ta + 0.393 e + 3.94), minus SHADE_C where buildings shade the zone, plus up to CROWD_HEAT_C in dense
           crowds; bands of the Japan Ministry of the Environment heat index (31 = danger)
  sound    the stage as a point source: SHOW_DB at 10 m during a show (BGM_DB otherwise), -6 dB per doubling of
           distance, on top of crowd chatter; compared with the WHO limit 100 dB LAeq over 15 min
  CO2      open air: outdoor 420 ppm plus a small plume in dense crowds (it matters in tents and halls)
  PM2.5    background plus the smoke of food stalls, falling off with distance
  pressure crowd pressure = local density x variance over 10 s of the local mean velocity (Helbing, Johansson &
           Al-Abideen 2007), on 2 m cells holding 12+ people (3/m2);
           above about 0.02 /s^2 they observed crowd turbulence.
  wait     people standing near the booth / visitors served per minute (Little's law)
  sensors  one unit per stage, stall row and gate zone: the model value at the unit + noise every 10 s, sent through
           the fog node; each zone's estimate is the inverse-distance mix of the units (the organizer sees only these)
"""
import base64
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import Polygon, shape

sys.path.insert(0, str(Path(__file__).resolve().parent))
from venue_insights import RING_M, VISIT_S, assign_booths, bbox, centroid, in_zone, load_tracks, sessions  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
VENUES = ROOT / "data" / "venues"
FRAME_S = 5.0
SAMPLE_TRACKS = 40
FORECAST_S = 300.0
FIT_S = 120.0
AIR_C, RH = 26.0, 0.65                 # a mild autumn afternoon in Hsinchu (assumed)
SHADE_C, CROWD_HEAT_C = 1.5, 2.0
SHOW_DB, BGM_DB = 102.0, 85.0          # at 10 m from the stage (assumed sound design)
CHAT_DB = 55.0
CO2_OUT, CO2_PER_DENSITY = 420.0, 80.0
PM_BG, PM_FOOD, PM_FOOD_M = 18.0, 35.0, 6.0
SENSOR_NOISE = {"wbgt": 0.3, "db": 1.0, "co2": 15.0, "pm25": 3.0}
STAND_MS = 0.25
PRESSURE_CELL_M = 2.0
PRESSURE_WINDOW_S = 10.0
PRESSURE_MIN_N = 12          # 3 people/m2 on a 2 m cell: turbulence needs a dense crowd; fewer = sampling noise
WBGT_BANDS = [(21, "almost safe"), (25, "caution"), (28, "warning"), (31, "severe warning"), (99, "danger")]

CATEGORIES = [
    ("food", "Food", [("Dumpling Corner", "Pan-fried and steamed dumplings made on the spot.",
                       [("Pork dumplings (8)", 80), ("Veggie dumplings (8)", 70), ("Hot and sour soup", 50)]),
                      ("Night Market Grill", "Skewers grilled over charcoal: chicken, pork, mushrooms and corn.",
                       [("Chicken skewer", 45), ("Grilled corn", 50), ("Mushroom skewer", 40)]),
                      ("Scallion Pancake Stand", "Crispy scallion pancakes with egg and basil.",
                       [("Scallion pancake", 45), ("With egg", 55), ("With cheese", 60)]),
                      ("Fried Chicken Cutlet", "Large pepper-salted chicken cutlets.",
                       [("Chicken cutlet", 90), ("Sweet potato fries", 50)])]),
    ("drinks", "Drinks", [("Bubble Tea Bar", "Milk tea and fruit tea with tapioca pearls, ice and sugar to taste.",
                           [("Pearl milk tea", 55), ("Passion fruit green tea", 50), ("Winter melon tea", 40)]),
                          ("Fresh Juice Cart", "Fruit pressed while you wait.",
                           [("Watermelon juice", 60), ("Guava juice", 60), ("Lemon water", 35)])]),
    ("games", "Games", [("Ring Toss Challenge", "Three rings, win a prize on the first try.", [("3 rings", 30), ("10 rings", 80)]),
                        ("Board Game Corner", "Sit down for a quick round of a club favourite.", [("Free play", 0)])]),
    ("tech", "Tech and clubs", [("Robotics Club", "Line-following robots and a drone demo every 15 minutes.", [("Demo", 0)]),
                                ("VR Experience", "Five-minute virtual reality ride.", [("Ride", 100)]),
                                ("Coding Club", "Solve a puzzle on the screen, win a sticker.", [("Puzzle", 0)])]),
    ("crafts", "Crafts", [("Handmade Jewellery", "Beaded bracelets and earrings by student makers.",
                           [("Bracelet", 150), ("Earrings", 180)]),
                          ("Print Studio", "Screen-print a tote bag with the festival design.", [("Tote bag", 200)])]),
    ("sponsor", "Sponsors", [("Sponsor Lounge A", "Phone charging, seats and a photo wall. Scan to enter the lucky draw.",
                              [("Charging", 0), ("Lucky draw", 0)]),
                             ("Sponsor Booth B", "Try the new product and get a free sample.", [("Free sample", 0)])]),
]
OFFERS = ["10 % off before the show", "Buy 2 get 1 free", "Free sticker with any purchase", "", "", "Student discount NT$10"]


def catalog_for(booth_ids):
    """Sample booth content (organizers replace it in booths.json): category, description, menu, offer."""
    out = {}
    flat = [(c, lbl, it) for c, lbl, items in CATEGORIES for it in items]
    weights = {"food": 4, "drinks": 3, "games": 2, "tech": 2, "crafts": 2, "sponsor": 1}
    pool = [f for f in flat for _ in range(weights[f[0]])]
    rng = np.random.default_rng(7)
    deck = []
    for i, bid in enumerate(booth_ids):
        if not deck:                     # every item once (in a random, category-weighted order), then again
            deck = list(rng.permutation(len(flat)))
            deck.sort(key=lambda j: -weights[flat[j][0]] * rng.random())
        c, lbl, (name, desc, menu) = flat[deck.pop(0)]
        num = bid.split("_")[-1]
        out[bid] = {"name": f"{name} ({num})", "category": c, "category_label": lbl, "description": desc,
                    "menu": [{"item": m, "price_twd": p} for m, p in menu], "offer": OFFERS[int(rng.integers(len(OFFERS)))]}
    return out


def wbgt_sun(ta, rh):
    e = rh * 6.105 * math.exp(17.27 * ta / (237.7 + ta))
    return 0.567 * ta + 0.393 * e + 3.94


def band(w):
    return next(lbl for lim, lbl in WBGT_BANDS if w < lim)


def run(run_id):
    t0 = time.time()
    d = VENUES / run_id
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    mp = json.loads((d / "map.json").read_text(encoding="utf-8"))
    org_raw = json.loads((d / "org_zones.json").read_text(encoding="utf-8")).get("zones", [])
    moments = json.loads((d / "moments.json").read_text(encoding="utf-8")) if (d / "moments.json").exists() else []
    dt = meta["sample_interval_s"]
    layout = mp.get("layout") or []
    booths = []
    for e in layout:
        if e.get("type") == "booth" and e.get("part", "footprint") == "footprint" and e.get("rings"):
            ring = e["rings"][0]["outer"]
            booths.append({"id": e["id"], "ring": ring, "bbox": bbox(e["rings"]), "c": centroid(ring)})
    cat_path = d / "booths.json"
    if not cat_path.exists():
        cat_path.write_text(json.dumps({"note": "Sample booth content for the Crowd Companion. Organizers: replace "
                                                "names, descriptions, menus (prices in NT$) and offers.",
                                        "booths": catalog_for([b["id"] for b in booths])}, indent=1, ensure_ascii=False),
                            encoding="utf-8")
    catalog = json.loads(cat_path.read_text(encoding="utf-8"))["booths"]
    stage_fp = [shape({"type": "Polygon", "coordinates": [e["rings"][0]["outer"]]}) for e in layout
                if e.get("type") == "stage" and e.get("part") == "footprint"]
    stage_geom = shapely.union_all(stage_fp) if stage_fp else None
    shows = [(m["t"], m["t"] + 10_000) for m in moments if m.get("kind") == "show"]
    evac_t = next((m["t"] for m in moments if m.get("kind") == "evacuation"), None)
    buildings = [Polygon(b["outer"], b.get("holes") or []) for b in mp.get("buildings") or [] if len(b.get("outer", [])) > 2]
    bshape = shapely.union_all(buildings).buffer(3.0) if buildings else None
    food_pts = np.array([b["c"] for b in booths if catalog.get(b["id"], {}).get("category") == "food"] or np.zeros((0, 2)))

    # walkable 1 m grid (bit mask, row-major from (gx0, gy0), x fastest)
    bx0, by0, bx1, by1 = mp["bounds"]
    gx0, gy0 = math.floor(bx0), math.floor(by0)
    gw, gh = math.ceil(bx1) - gx0, math.ceil(by1) - gy0
    cx = np.arange(gw) + gx0 + 0.5
    cy = np.arange(gh) + gy0 + 0.5
    XX, YY = np.meshgrid(cx, cy)
    walk = in_zone(XX.ravel(), YY.ravel(), mp["walkable"]).reshape(gh, gw)
    for b in booths:
        walk &= ~in_zone(XX.ravel(), YY.ravel(), [{"outer": b["ring"]}]).reshape(gh, gw)
    mask_b64 = base64.b64encode(np.packbits(walk.ravel()).tobytes()).decode()

    # zones: their 1 m cells, shade, distance to stage and food stalls
    org = []
    for z in org_raw:
        if not z.get("rings"):
            continue
        inside = in_zone(XX.ravel(), YY.ravel(), z["rings"]) & walk.ravel()
        idx = np.flatnonzero(inside)
        if not len(idx):
            idx = np.flatnonzero(in_zone(XX.ravel(), YY.ravel(), z["rings"]))
        px, py = XX.ravel()[idx], YY.ravel()[idx]
        shade = float(shapely.contains_xy(bshape, px, py).mean()) if bshape is not None and len(px) else 0.0
        dstage = shapely.distance(stage_geom, shapely.points(px, py)) if stage_geom is not None and len(px) else np.full(len(px), 1e9)
        dfood = (np.min(np.hypot(px[:, None] - food_pts[None, :, 0], py[:, None] - food_pts[None, :, 1]), axis=1)
                 if len(food_pts) and len(px) else np.full(len(px), 1e9))
        org.append({"id": z["id"], "name": z.get("name") or z["id"], "kind": z.get("kind", "block"),
                    "area": float(z.get("area_m2") or len(idx)), "rings": z["rings"], "bbox": bbox(z["rings"]),
                    "cells": set(zip(np.floor(px).astype(int).tolist(), np.floor(py).astype(int).tolist())),
                    "c": (float(px.mean()), float(py.mean())) if len(px) else centroid(z["rings"][0]["outer"]),
                    "shade": round(shade, 2), "dstage": np.maximum(dstage, 1.0), "dfood": dfood})
    # sensors: one per stage, stall and gate zone (at the zone's centre), at most 8
    sensors = [{"id": f"S{i + 1}", "zone": z["id"], "x": round(z["c"][0], 1), "y": round(z["c"][1], 1)}
               for i, z in enumerate([z for z in org if z["kind"] in ("stage", "stalls", "entrance", "exit")][:8])]

    X, Y = load_tracks(d, meta)
    T, N = X.shape
    times = np.arange(T) * dt
    step = int(round(FRAME_S / dt))
    fidx = np.arange(0, T, step)
    ftimes = times[fidx]
    # booth assignment and service rate
    assign = assign_booths(X, Y, booths) if booths else np.full(X.shape, -1, np.int16)
    sess = sessions(assign, dt) if booths else []
    served = np.zeros(len(booths))
    first_seen = np.full(len(booths), np.inf)
    for ss in sess:
        for b, s, e in ss:
            first_seen[b] = min(first_seen[b], times[s])
            if (e - s) * dt >= VISIT_S:
                served[b] += 1
    active_min = np.maximum((times[-1] - np.where(np.isfinite(first_seen), first_seen, times[-1])) / 60, 1.0)
    rate = served / active_min                                         # visitors served per minute
    # speeds
    VX = np.vstack([np.full((1, N), np.nan, np.float32), np.diff(X, axis=0) / dt])
    VY = np.vstack([np.full((1, N), np.nan, np.float32), np.diff(Y, axis=0) / dt])
    SP = np.hypot(VX, VY)

    rng = np.random.default_rng(11)
    PW = int(round(PRESSURE_WINDOW_S / dt))
    wb = wbgt_sun(AIR_C, RH)
    zone_frames, booth_frames, cell_frames, glob = [], [], [], []
    sensor_frames = []
    for i in fidx:
        t = times[i]
        p = ~np.isnan(X[i])
        xs, ys = X[i, p], Y[i, p]
        cxs, cys = np.floor(xs).astype(np.int64), np.floor(ys).astype(np.int64)
        keys = (cxs - gx0) * 100000 + (cys - gy0)
        u, c = np.unique(keys, return_counts=True)
        cnt = dict(zip(u.tolist(), c.tolist()))
        hot = [(int(k // 100000 + gx0), int(k % 100000 + gy0), int(n)) for k, n in cnt.items() if n >= 2]
        cell_frames.append([v for h in hot for v in h])
        crowded = sum(1 for h in hot if h[2] >= 5)
        # crowd pressure (Helbing, Johansson & Al-Abideen 2007): local density x the variance OVER TIME of the local
        # mean velocity, on 2 m cells over the last PRESSURE_WINDOW_S (velocities from 1 s displacements). Two streams
        # passing each other do not count; a flow that keeps surging and stopping does.
        acc = {}
        for k in range(max(2, i - PW + 1), i + 1):
            pk = ~np.isnan(X[k]) & ~np.isnan(X[k - 2])
            if not pk.any():
                continue
            vx = (X[k, pk] - X[k - 2, pk]) / (2 * dt)
            vy = (Y[k, pk] - Y[k - 2, pk]) / (2 * dt)
            keys = np.stack([np.floor(X[k, pk] / PRESSURE_CELL_M), np.floor(Y[k, pk] / PRESSURE_CELL_M)], 1).astype(np.int64)
            u, inv, ct = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
            inv = inv.ravel()
            mx, my = np.bincount(inv, vx) / ct, np.bincount(inv, vy) / ct
            for (a_, b_), n, ux, uy in zip(u.tolist(), ct.tolist(), mx.tolist(), my.tolist()):
                if n >= PRESSURE_MIN_N:
                    acc.setdefault((a_, b_), []).append((n, ux, uy))
        press = {}
        for key, rows in acc.items():
            if len(rows) >= PW // 2:
                r = np.array(rows)
                var = float(((r[:, 1] - r[:, 1].mean()) ** 2 + (r[:, 2] - r[:, 2].mean()) ** 2).mean())
                press[key] = r[:, 0].mean() / PRESSURE_CELL_M ** 2 * var
        show_on = any(a <= t < b for a, b in shows) and not (evac_t is not None and t >= evac_t)
        zrows = []
        for z in org:
            zc = [cnt.get((x - gx0) * 100000 + (y - gy0), 0) for x, y in z["cells"]]
            n = int(sum(zc))
            dens = n / z["area"] if z["area"] else 0.0
            p90 = float(np.percentile(zc, 90)) if zc else 0.0
            zp = max([v for (a, b_), v in press.items()
                      if (int(a * PRESSURE_CELL_M), int(b_ * PRESSURE_CELL_M)) in z["cells"]] or [0.0])
            w = wb - SHADE_C * z["shade"] + min(CROWD_HEAT_C, 0.5 * p90)
            src_db = (SHOW_DB if show_on else BGM_DB) - 20 * np.log10(np.maximum(z["dstage"], 10.0) / 10.0)
            chat = CHAT_DB + 10 * math.log10(1 + 10 * dens)
            db = float(10 * np.log10(np.mean(10 ** (src_db / 10)) + 10 ** (chat / 10))) if stage_geom is not None else chat
            co2 = CO2_OUT + CO2_PER_DENSITY * p90
            pm = float(PM_BG + PM_FOOD * np.mean(np.exp(-z["dfood"] / PM_FOOD_M)))
            zrows.append([n, round(dens, 3), sum(1 for v in zc if v >= 5), round(zp, 4), round(w, 1), round(db, 1),
                          round(co2), round(pm, 1)])
        zone_frames.append(zrows)
        # sensors read the model at their zone (+ noise), every frame
        sensor_frames.append([[round(zrows[next(j for j, z in enumerate(org) if z["id"] == s["zone"])][4 + q]
                                     + rng.normal(0, SENSOR_NOISE[k]), 1) for q, k in enumerate(("wbgt", "db", "co2", "pm25"))]
                              for s in sensors])
        # booths: near, standing, wait
        brow = []
        if booths:
            a = assign[i]
            near = np.bincount(a[a >= 0].astype(np.int64), minlength=len(booths))
            stand = (a >= 0) & (SP[i] < STAND_MS)
            q = np.bincount(a[stand].astype(np.int64), minlength=len(booths))
            for b in range(len(booths)):
                wait = q[b] / max(rate[b], 0.5)
                brow.append([int(near[b]), int(q[b]), round(float(wait), 1)])
        booth_frames.append(brow)
        glob.append([int(p.sum()), crowded, round(max(press.values(), default=0.0), 4)])

    # sensor estimate per zone (inverse-distance mix) and its error vs the model
    sxy = np.array([[s["x"], s["y"]] for s in sensors]) if sensors else np.zeros((0, 2))
    wts = []
    for z in org:
        if not len(sxy):
            wts.append([]); continue
        dd = np.hypot(sxy[:, 0] - z["c"][0], sxy[:, 1] - z["c"][1])
        w = 1 / np.maximum(dd, 1.0) ** 2
        wts.append((w / w.sum()).round(4).tolist())
    err = {k: [] for k in ("wbgt", "db", "co2", "pm25")}
    est_frames = []
    for zf, sf in zip(zone_frames, sensor_frames):
        rows = []
        for j, z in enumerate(org):
            if not wts[j]:
                rows.append([None] * 4); continue
            e = [round(float(np.dot(wts[j], [s[q] for s in sf])), 1) for q in range(4)]
            rows.append(e)
            for q, k in enumerate(err):
                err[k].append(abs(e[q] - zf[j][4 + q]))
        est_frames.append(rows)
    sensor_err = {k: round(float(np.mean(v)), 2) if v else None for k, v in err.items()}
    sensor_err_at = {k: round(float(np.mean([abs(sf[i][q] - zone_frames[n][next(j for j, z in enumerate(org) if z["id"] == s["zone"])][4 + q])
                                             for n, sf in enumerate(sensor_frames) for i, s in enumerate(sensors)])), 2)
                     if sensors else None for q, k in enumerate(("wbgt", "db", "co2", "pm25"))}

    # sample visitors (spread over arrival times), every frame
    seen = ~np.isnan(X)
    present_n = seen.sum(0)
    cand = np.flatnonzero(present_n >= max(10, 0.2 * T))
    pick = np.sort(rng.choice(cand, min(SAMPLE_TRACKS, len(cand)), replace=False)) if len(cand) else []
    tracks = [{"id": f"V{j + 1:02d}", "tag": int(k),
               "xy": [None if np.isnan(X[i, k]) else [round(float(X[i, k]), 1), round(float(Y[i, k]), 1)] for i in fidx]}
              for j, k in enumerate(pick)]

    res = {
        "run": run_id, "title": meta.get("title"), "location": meta.get("location"), "behaviour": meta.get("behaviour"),
        "people": meta.get("people"), "duration_s": meta.get("duration_s"), "frame_s": FRAME_S, "times": ftimes.tolist(),
        "moments": moments,
        "assumptions": {"air_c": AIR_C, "rh": RH, "wbgt_sun": round(wb, 1), "shade_c": SHADE_C, "crowd_heat_c": CROWD_HEAT_C,
                        "show_db_at_10m": SHOW_DB, "bgm_db_at_10m": BGM_DB, "chatter_db": CHAT_DB, "co2_outdoor": CO2_OUT,
                        "pm_background": PM_BG, "pm_food": PM_FOOD, "stand_ms": STAND_MS, "ring_m": RING_M,
                        "pressure_cell_m": PRESSURE_CELL_M, "pressure_window_s": PRESSURE_WINDOW_S, "pressure_min_people": PRESSURE_MIN_N, "pressure_turbulence": 0.02, "forecast_s": FORECAST_S,
                        "fit_s": FIT_S, "wbgt_bands": WBGT_BANDS, "sound_limit_db": 100, "co2_limit": 1000,
                        "pm25_limit": 35, "sensor_noise": SENSOR_NOISE},
        "grid": {"x0": gx0, "y0": gy0, "w": gw, "h": gh, "walk": mask_b64},
        "geometry": {"bounds": mp["bounds"], "walkable": mp["walkable"], "buildings": mp.get("buildings"),
                     "layout": [{"id": e["id"], "type": e["type"], "part": e.get("part"), "rings": e["rings"]}
                                for e in layout if e.get("rings")]},
        "zones": [{"id": z["id"], "name": z["name"], "kind": z["kind"], "area_m2": round(z["area"], 1),
                   "c": [round(z["c"][0], 1), round(z["c"][1], 1)], "shade": z["shade"], "rings": z["rings"],
                   "sensor_weights": wts[j]} for j, z in enumerate(org)],
        "zone_cols": ["people", "density", "crowded_cells", "pressure", "wbgt", "db", "co2", "pm25"],
        "zone_frames": zone_frames, "zone_estimate_frames": est_frames,
        "sensors": sensors, "sensor_frames": sensor_frames,
        "sensor_check": {"zone_estimate_mae": sensor_err, "at_sensor_mae": sensor_err_at},
        "booths": [{"id": b["id"], "c": [round(b["c"][0], 1), round(b["c"][1], 1)], "ring": b["ring"],
                    "served_per_min": round(float(rate[k]), 2), **catalog.get(b["id"], {"name": b["id"]})}
                   for k, b in enumerate(booths)],
        "booth_cols": ["near", "queue", "wait_min"], "booth_frames": booth_frames,
        "cell_frames": cell_frames,
        "global_cols": ["on_site", "crowded_cells", "max_pressure"], "global_frames": glob,
        "forecast": None,
        "tracks": tracks,
    }
    (d / "live.json").write_text(json.dumps(res, separators=(",", ":")), encoding="utf-8")
    size = (d / "live.json").stat().st_size / 1e6
    print(f"{run_id}: {len(ftimes)} frames, {len(booths)} booths, {len(org)} zones, {len(sensors)} sensors, "
          f"{size:.1f} MB, {time.time() - t0:.1f} s", flush=True)


def horizon(duration):
    return FORECAST_S if duration >= 540 else 120.0


def add_forecast(run_id, all_runs):
    """Forecast crowded cells and zone counts H ahead (5 min; 2 min for runs under 9 min), three ways:
      persistence  the value now
      trend        now + the last FIT_S slope over 30 s (a longer extrapolation overshoots)
      plan         now x (planned value at t + H) / (planned value at t), the plan being the pre-event simulation of
                   the same layout and behaviour at another crowd size (a sibling run), when there is one
    Each scored by its mean absolute error over the run; the page shows the best available."""
    d = VENUES / run_id
    live = json.loads((d / "live.json").read_text(encoding="utf-8"))
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    sib = []
    for r in all_runs:
        if r == run_id or not (VENUES / r / "live.json").exists():
            continue
        m = json.loads((VENUES / r / "meta.json").read_text(encoding="utf-8"))
        if (m.get("location"), m.get("behaviour")) == (meta.get("location"), meta.get("behaviour"))                 and m.get("people") != meta.get("people"):
            sib.append((abs((m.get("people") or 0) - (meta.get("people") or 0)), r, m.get("people")))
    plan = None
    if sib:
        _, pr, pp = min(sib)
        pl = json.loads((VENUES / pr / "live.json").read_text(encoding="utf-8"))
        n_live = len(live["times"])
        if [z["id"] for z in pl["zones"]] == [z["id"] for z in live["zones"]] and pl["frame_s"] == live["frame_s"]:
            # a plan that ended earlier (everyone gone) is held at its last value
            pad = lambda a: (list(a) + [a[-1]] * n_live)[:n_live]
            plan = {"run": pr, "people": pp, "cells": pad([g[1] for g in pl["global_frames"]]),
                    "zones": [pad([zf[j][0] for zf in pl["zone_frames"]]) for j in range(len(pl["zones"]))]}
    H = horizon(live["duration_s"] or 0)
    k = int(round(H / FRAME_S))
    fit = int(round(FIT_S / FRAME_S))
    start = int(round(30 / FRAME_S))

    def methods(s, p):
        s = np.asarray(s, float)
        n = len(s)
        out = {"persistence": s.copy(), "trend": np.full(n, np.nan)}
        for j in range(start, n):                 # the trend uses up to FIT_S of history
            w = s[max(0, j - fit):j + 1]
            slope = np.polyfit(np.arange(len(w)), w, 1)[0]
            out["trend"][j] = max(0.0, s[j] + slope * 6)
        if p is not None:
            p = np.asarray(p, float)
            out["plan"] = np.array([s[j] * (p[j + k] + 1) / (p[j] + 1) if j + k < n else np.nan for j in range(n)])
        return out

    def score(s, preds):
        n = len(s)
        js = [j for j in range(start, n - k)]     # every method scored on the same forecasts, from 30 s on
        return {m: (round(float(np.mean([abs(v[j] - s[j + k]) for j in js])), 1) if js else None) for m, v in preds.items()}

    gc = [g[1] for g in live["global_frames"]]
    pc = methods(gc, plan["cells"] if plan else None)
    sc_cells = score(gc, pc)
    zone_scores, zone_preds = {m: [] for m in pc}, []
    for j in range(len(live["zones"])):
        zs = [zf[j][0] for zf in live["zone_frames"]]
        pz = methods(zs, plan["zones"][j] if plan else None)
        sz = score(zs, pz)
        for m in sz:
            if sz[m] is not None:
                zone_scores[m].append(sz[m])
        zone_preds.append(pz)
    zmae = {m: (round(float(np.mean(v)), 1) if v else None) for m, v in zone_scores.items()}
    best = min((m for m in sc_cells if sc_cells[m] is not None), key=lambda m: sc_cells[m], default="persistence")
    rnd = lambda arr: [None if not np.isfinite(v) else round(float(v), 1) for v in arr]
    live["forecast"] = {"horizon_s": H, "method": best, "plan": {"run": plan["run"], "people": plan["people"]} if plan else None,
                        "crowded_cells": rnd(pc[best]), "zone_people": [rnd(zp[best]) for zp in zone_preds],
                        "check": {"crowded_cells_mae": sc_cells, "zone_people_mae": zmae}}
    (d / "live.json").write_text(json.dumps(live, separators=(",", ":")), encoding="utf-8")
    print(f"  forecast {run_id}: {H:.0f} s ahead, best {best}, crowded-cell MAE {sc_cells}, zone MAE {zmae}"
          + (f", plan = {plan['run']}" if plan else ""), flush=True)


def main(argv):
    runs = sorted(p.name for p in VENUES.iterdir() if (p / "meta.json").exists() and (p / "truth.bin").exists()
                  and (p / "org_zones.json").exists())
    picked = [a for a in argv if not a.startswith("--")]
    if picked:
        runs = [r for r in runs if r in picked]
    elif "--all" not in argv:
        runs = [r for r in runs if not (VENUES / r / "live.json").exists()]
    for r in runs:
        try:
            run(r)
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"{r}: FAILED {type(e).__name__}: {e}", flush=True)
    every = sorted(p.name for p in VENUES.iterdir() if (p / "live.json").exists())
    for r in (runs if picked or "--all" not in argv else every):
        if (VENUES / r / "live.json").exists():
            add_forecast(r, every)


if __name__ == "__main__":
    main(sys.argv[1:])
