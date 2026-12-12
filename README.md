# Smart Agriculture · Hebron

A single-process FastAPI application with five explainable agents, SQLite history, farmer review, an offline SVG map and Integration Pack 3.0 envelopes. All inputs are synthetic.

## Run

On this Windows computer, double-click `start.cmd`, or run `.\start.cmd` from PowerShell. It selects the verified Python 3.12 installation and installs dependencies if they are missing.

For another Python installation, install the requirements with that same interpreter before starting the app.

```powershell
.\start.cmd
```

Open http://127.0.0.1:8000. The first mock launch creates three farms and a reproducible pending recommendation. Restart preserves data in data/fields-mock.sqlite3.

On the original development computer, `python` resolves to Python 3.15 without FastAPI. The launcher uses the Python 3.12 installation under `%LOCALAPPDATA%\Programs\Python\Python312`. Update `AGRI_PYTHON` in `start.cmd` if Python is installed elsewhere.

## Three-minute demonstration

1. Open Halhul terraces. Review the 12 m³ need, 8 m³ allocation and 5 kW power.
2. Update moisture to 21 and save. Check the changed stress score and forecast.
3. Review irrigation and approve.
4. Open Scenarios, select unsafe water and Apply evidence to current field. Return to the blocked decision and inspect the invalidated approval.
5. Restore safe quality and set Road access to primary. Apply evidence to see the alternate route.
6. Open Agents, expand a step and export its actual trace. Plans also supports delivery and organic pickup review.

Run scenario creates an isolated session. Apply evidence changes the current field. Reset is available only inside an isolated demo and retains recorded history. CSV imports are atomic and report the failing row.

## Verification

```powershell
python -m pytest -q
```

The browser check is tests/browser.cjs. It uses the locally installed Playwright and Chrome paths, which can be changed for another machine. Start the app, then run node tests/browser.cjs. It exercises edits, approval, unsafe water, recovery, road closure, refresh, four viewport sizes and console errors. Screenshots are in docs/screenshots.

OpenAPI is served at /openapi.json. Pydantic-generated wire schemas are at /api/contracts. Recorded traces can be downloaded at /api/runs/{correlation_id}/trace?relationship=R22, with equivalent R07, R18, R25 and R28 filters. All local evidence is MOCK. Joint partner tests are PENDING.

## Model assumptions

- Moisture deficit is target minus observed percent, bounded at zero.
- Stress is 3 × deficit + 3 × degrees above 30 °C + 18 for wet conditions, capped at 100.
- Forecast is area × crop baseline × (0.7 + 0.3 × maturity) × (1 − stress / 250).
- Water demand is area in hectares × max(0, deficit − 0.5 × rain in mm), in synthetic m³.
- Pump demand is water demand / 3, with 0.1 kW per degree above 32 °C for cooling.
- Water is bounded by allocation and assessment. Independent supply and capacity must both support powered approval.
- Readings expire after 24 hours. Plans recheck evidence and version before approval.
- Synthetic coordinates, two routes and crop profiles are replaceable in fixtures/hebron.json. The local organic pickup limit is 50 kg.
- Mock time begins at 2026-12-05T10:42:00+02:00 and advances with edits. Expiry controls inject expired evidence. Real mode uses current time.
- Each farm occupies a distinct synthetic zone, so its forecast is the zone aggregate.
- These heuristics support a classroom demonstration. Farmer review remains required.

## Management Hub setup

Copy .env.example to .env. Set HUB_MODE=real, HUB_URL, HUB_API_KEY and HUB_ENABLED. Hosted URLs require HTTPS. Loopback HTTP is allowed for test transports. Keys remain on the server.

HUB_ENABLED is a comma-separated list of approved direction:contract entries. For example out:water.irrigation.assess,in:water.irrigation.assess,in:water.irrigation.availability. Enable each permitted contract separately, including out:agent_activity and out:agriculture.irrigation.recommended. Use the catalog at /api/contracts for names.

The adapter registers five agents, posts to /v1/events and polls /v1/events?since= with the module-scoped key. Cursor updates follow successful batch processing. Transient posts retry after 2, 10 and 30 seconds with identical IDs. ACK timeout remains visible and polling reconciles it. Disabled services remain unavailable. Real mode seeds farm profiles only and uses its own database.

Management must provide approved directions, credentials, shared GIS fixtures and partner availability before joint verification. Event storage does not prove consumption.

## Fonts

Local Montserrat files carry the SIL Open Font License 1.1 and copyright of The Montserrat Project Authors. The interface loads all assets locally.

