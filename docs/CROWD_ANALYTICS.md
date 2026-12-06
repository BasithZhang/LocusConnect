# Crowd analytics: Insights, Live Operations, Crowd Companion, Exhibitor Portal

Everything here runs on the simulated venue runs in `data/venues/<run>/`. No hardware is needed. The business plan and roadmap are in the team's plan document.

## Pages

| Page | For | What it shows |
| --- | --- | --- |
| Crowd Insights (`#insights`) | Organizer, booths, sponsors | Booth footfall, visitors, engagement and visit length; spot tiers; visitor journeys; show effect; gate flow; post-event zone report; UWB vs exact check |
| Live Operations (`#operations`) | Organizer control room | Risk per zone (density, crowd pressure, heat, sound); sensors and their error; 2–5 min forecast; reports from the app |
| Crowd Companion (`#companion`) | Attendees (phone) | You-are-here map, calm and shortest routes, nearby booths with menus and waits, interest tour, alerts and comfort finder, friends and meeting point, help, ratings and issue reports; the app-tips study |
| Exhibitor Portal (`#portal?run=…&booth=…`) | One exhibitor | That booth's numbers against the venue median, its timeline, journeys, ratings and suggestions |

## Data pipeline

Run these with the venue-sim Python, which has numpy, pandas and shapely. `export_to_dashboard.bat` and custom crowd sizes run them automatically.

| Script | Writes | Notes |
| --- | --- | --- |
| `scripts/venue_insights.py [--all] [runs]` | `insights.json` | Booth sessions from exact positions and from UWB fixes |
| `scripts/venue_live.py [--all] [runs]` | `live.json`, `booths.json` (once) | Every 5 s: zones, booths, crowded cells, environment, sensors, pressure. Also the forecast, sample tracks and walkable grid |
| `scripts/app_tips_study.py` | `evaluation/app_tips_study.json` | Needs venue-sim runs `nycu__tips_00/30/60/60_space` (`simulate.py` with the scenario `advice` option) |

`booths.json` holds sample booth content: name, category, description, menu in NT$, and offer. Organizers can edit it, and it is kept on recompute.

## Definitions and assumptions

These are starting values, to be tuned in a pilot.

- **Near a booth:** within 3 m of its footprint, and the nearest booth wins. A visitor stays 10 s or more; an engaged visitor stays 60 s or more.
- **Spot tier:** prime is the top 20% of booths by passers-by; low traffic is the bottom 30%.
- **Wait:** people standing near the booth (speed under 0.25 m/s) ÷ visitors served per minute (Little's law).
- **Crowd pressure:** density × the variance over 10 s of the local mean velocity, on 2 m cells with 12 or more people (Helbing, Johansson & Al-Abideen 2007). Turbulence is likely above about 0.02 /s².
- **Heat (WBGT in sun):** 0.567 Ta + 0.393 e + 3.94 (Bureau of Meteorology approximation). Assumes Ta = 26 °C and RH = 65%, −1.5 °C in building shade, and up to +2 °C in dense crowds. Bands follow the Japan Ministry of the Environment (28 = severe warning, 31 = danger).
- **Sound:** 102 dB at 10 m from the stage during a show (85 dB otherwise), −6 dB per doubling of distance, plus crowd chatter. The WHO limit is 100 dB LAeq over 15 min.
- **CO₂ / PM2.5:** outdoor CO₂ is 420 ppm plus a small plume in dense crowds. PM2.5 background is 18 µg/m³, plus food stalls falling off over 6 m. Taiwan's indoor limits are 1000 ppm and 35 µg/m³.
- **Sensors:** one unit per stage, stall row and gate zone. Each reads the model plus noise, and each zone is estimated as an inverse-distance mix of the units.
- **Forecast:** persistence, the recent trend, or the plan (the live level × the change expected by a pre-event simulation of the same layout at another crowd size). The most accurate method over the run is used, and all three errors are shown.
- **App tips (simulation):** app users swap a planned stall holding more than 1 person/m² for the best quiet stall, and choose show spots with fewer people nearby. The `front_pull_power` option trades view for space.

All environmental values are modelled, not measured.
