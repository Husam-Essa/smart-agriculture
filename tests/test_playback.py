import json
import pytest
from copy import deepcopy
from pathlib import Path
from fastapi.testclient import TestClient
from app import make_app
from agriculture.engine import ROOT

FILES=ROOT/"scenarios"/"irrigation"
def load(name):return json.loads((FILES/name).read_text(encoding="utf-8"))
def decision(view):return view["run"]["decision_payload"]

def test_files_differ_only_in_expiry():
    a,b=load("scenario_success.json"),load("scenario_unavailable.json")
    assert a["water"]["valid_until"]=="2026-12-05T11:00:00+02:00"
    assert b["water"]["valid_until"]=="2026-12-05T10:41:00+02:00"
    a["water"]["valid_until"]=b["water"]["valid_until"]
    assert a==b

def test_both_orders_and_manual_equivalence():
    with TestClient(make_app(":memory:",{})) as c:
        for order in [("scenario_success.json","scenario_unavailable.json"),("scenario_unavailable.json","scenario_success.json")]:
            for name in order:
                reset=c.post("/api/irrigation/reset",json={}).json()
                assert reset["field"]["run"] is None
                candidate=load(name)
                assert c.post("/api/irrigation/validate",json=candidate).status_code==200
                file_run=c.post("/api/irrigation/run",json=candidate).json()
                manual_run=c.post("/api/irrigation/run",json=deepcopy(candidate)).json()
                for view in (file_run,manual_run):
                    result=decision(view)
                    assert view["run"]["resource"]["need"]==12
                    assert view["run"]["resource"]["kw"]==4
                    assert len(view["run"]["steps"])==5
                    assert result["input_refs"]
                    assert view["run"]["time"]==candidate["simulation_time"]
                    assert view["field"]["plans"]["irrigation"]["status"]==("pending" if name=="scenario_success.json" else "blocked")
                    if name=="scenario_success.json":
                        assert (result["decision_state"],result["reason_code"],result["recommended_m3"])==("recommended","OK",8)
                    else:
                        assert (result["decision_state"],result["reason_code"])==("hold","STALE_DATA")
                        assert "recommended_m3" not in result
                assert {k:v for k,v in decision(file_run).items() if k!="input_refs"}=={k:v for k,v in decision(manual_run).items() if k!="input_refs"}

def test_invalid_import_never_mutates_state():
    with TestClient(make_app(":memory:",{})) as c:
        good=load("scenario_success.json")
        first=c.post("/api/irrigation/run",json=good).json()
        scope=first["field"]["scope"]
        for bad in ({**good,"scenario_id":"SCN-other"}, {**good,"water":{**good["water"],"available_m3":"8"}}, {**good,"simulation_time":"2026-12-05T10:42:00"}, {**good,"unexpected":1}):
            assert c.post("/api/irrigation/validate",json=bad).status_code==400
            assert c.get("/api/fields/"+scope).json()["field"]["run"]==first["field"]["run"]
        assert c.post("/api/irrigation/run",content="{",headers={"Content-Type":"application/json"}).status_code==400
        renamed=deepcopy(load("scenario_unavailable.json"))
        assert decision(c.post("/api/irrigation/run",json=renamed).json())["decision_state"]=="hold"

def test_review_and_expiry():
    with TestClient(make_app(":memory:",{})) as c:
        success=c.post("/api/irrigation/run",json=load("scenario_success.json")).json()
        scope=success["field"]["scope"];version=success["field"]["plans"]["irrigation"]["version"]
        response=c.post(f"/api/fields/{scope}/plans/irrigation",json={"version":version,"decision":"approved"})
        assert response.status_code==200,response.text
        expired=c.post("/api/irrigation/run",json=load("scenario_unavailable.json")).json()
        assert c.post(f"/api/fields/{expired['field']['scope']}/plans/irrigation",json={"version":1,"decision":"approved"}).status_code==409

@pytest.mark.parametrize("preset,adverse,check",[
    ("SCN-irrigation",{"water_expired":True},lambda d:d["run"]["resource"]["state"]=="hold"),
    ("SCN-water-road-01",{"road":"all"},lambda d:d["run"]["distribution"]["route"] is None),
    ("SCN-water-quality",{"quality":"unsafe"},lambda d:d["run"]["resource"]["state"]=="hold"),
    ("SCN-harvest-market",{"route_expired":True},lambda d:d["run"]["distribution"]["route"] is None),
    ("SCN-organic-intake",{"material":"medical"},lambda d:d["field"]["plans"]["pickup"]["status"]=="blocked"),
    ("SCN-city-learning",{"dataset":"source"},lambda d:d["run"]["forecast"]["kg"] is not None),
])
def test_six_scenarios_typical_and_adverse(preset,adverse,check):
    with TestClient(make_app(":memory:",{})) as c:
        typical=c.post("/api/fields/FARM-DEMO-01/scenarios",json={"preset":preset,"fixtures":{},"moisture":20})
        assert typical.status_code==200,typical.text
        actual=c.post("/api/fields/FARM-DEMO-01/scenarios",json={"preset":preset,"fixtures":adverse,"moisture":20})
        assert actual.status_code==200,actual.text
        assert check(actual.json())
        if preset=="SCN-city-learning":
            trace=c.get("/api/runs/"+actual.json()["run"]["id"]+"/trace").json()
            assert any(e["contract"]=="agriculture.harvest.summary" for e in trace["errors"])
