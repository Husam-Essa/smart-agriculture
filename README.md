# Smart Agriculture · Hebron

A single-process FastAPI application with five explainable agents, SQLite history, farmer review, an offline SVG map and Integration Pack 3.0 envelopes. All inputs are synthetic.

## Reviewer quick start

On Windows with Python 3.12 and Git, run these commands in PowerShell from a clean checkout.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:8000. SQLite creates `data/fields-mock.sqlite3` and seeds three synthetic farms on first start. Open **Scenarios → Irrigation allocation**. Select **Load JSON** and choose [scenario_success.json](scenarios/irrigation/scenario_success.json) or [scenario_unavailable.json](scenarios/irrigation/scenario_unavailable.json). Both can be downloaded from the interface. Inspect the populated form and click **Run irrigation scenario**. **Reset** creates a fresh isolated session while retaining earlier audit runs.

Both files are UTF-8. Their sole input difference is `water.valid_until`. The scenario runner freezes time at 2026-12-05T10:42:00+02:00. The first file recommends 8 m³ from a 12 m³ need. The second holds the plan because water expired at 10:41. The hold decision omits `recommended_m3`.

For manual reproduction, press Reset and enter these values in the same form:

| Input | Both cases |
| --- | --- |
| Simulation time | 2026-12-05T10:42:00+02:00 |
| Soil moisture, temperature, humidity, rain | 20%, 24 °C, 58%, 0 mm |
| Reading and water observed | 2026-12-05T10:30:00+02:00 |
| Water quality, allocation | safe, 8 m³ |
| Irrigation window | 2026-12-05T10:40:00+02:00 through 11:50 |
| E1 supply, E5 capacity, power observation | 5 kW, 5 kW, 2026-12-05T10:30:00+02:00 |
| Power expiry | 2026-12-05T11:00:00+02:00 |
| Water expiry for success | 2026-12-05T11:00:00+02:00 |
| Water expiry for unavailable | 2026-12-05T10:41:00+02:00 |

The five-agent flow uses the existing calculations. A1 validates the reading, A2 computes 30/100 stress, A3 forecasts the harvest, A4 requests W3/E5 assessments and decides irrigation, and A5 consumes the forecast and A4 output to plan delivery. Both files exercise all five steps. A4 emits the irrigation recommendation, including holds. The exact messages are visible under **Agents**.

Malformed or schema-invalid uploads leave the current draft and last result intact. Correct the file and select it again. A well-formed expired record is accepted as input and produces a hold. File mode and manual mode call the same server endpoint.

Run the full suite with `.\.venv\Scripts\python.exe -m pytest -q`. The focused reviewer checks are `.\.venv\Scripts\python.exe -m pytest -q tests/test_playback.py`. With the server on port 8011, `node tests/reviewer_browser.cjs` exercises the actual file picker, both orderings, manual cases, recovery and mobile reflow. Run `.\.venv\Scripts\python.exe -m tests.reviewer_evidence` after the submission commit to generate revision-stamped local logs in `handover-evidence/`.

For a **separate Windows computer**, run `.\verify-windows.ps1` from a fresh checkout. It creates a virtual environment, installs pinned dependencies, runs tests, starts the server on port 8012, checks health and runs both JSON cases. It writes `windows-verification.json`. **Separate Windows machine verification — PENDING** until this actually runs on another Windows environment.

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

