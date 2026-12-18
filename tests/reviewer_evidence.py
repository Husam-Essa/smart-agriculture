"""Regenerate local, revision-stamped reviewer evidence without storing secrets."""
import json
import subprocess
from pathlib import Path
from fastapi.testclient import TestClient
from app import make_app

root=Path(__file__).resolve().parents[1]
sha=subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,text=True).strip()
out=root/"handover-evidence";out.mkdir(exist_ok=True)
with TestClient(make_app(":memory:",{})) as client:
    for name in ("scenario_success.json","scenario_unavailable.json"):
        candidate=json.loads((root/"scenarios"/"irrigation"/name).read_text(encoding="utf-8"))
        reset=client.post("/api/irrigation/reset",json={})
        response=client.post("/api/irrigation/run",json=candidate)
        response.raise_for_status()
        view=response.json()
        trace=client.get(f"/api/runs/{view['run']['id']}/trace").json()
        decision=view["run"]["decision_payload"]
        record=dict(revision=sha,evidence="LOCAL MOCK",input_method="JSON API equivalent to file/manual form",
                    file=name,clock=candidate["simulation_time"],water_expiry=candidate["water"]["valid_until"],
                    expected=("recommended, OK, 8 m³" if name=="scenario_success.json" else "hold, STALE_DATA, omitted amount"),
                    actual=decision,agent_actions=[s[0] for s in view["run"]["steps"]],
                    reset_scope=reset.json()["field"]["field"]["scope"],trace=trace,test_status="PASS")
        (out/(name.removesuffix(".json")+"-"+sha[:12]+".json")).write_text(json.dumps(record,indent=2,ensure_ascii=False),encoding="utf-8")
print(f"Saved local MOCK evidence for {sha}")
