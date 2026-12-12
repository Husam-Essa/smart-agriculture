from datetime import timedelta
import json
import httpx
import pytest
from agriculture.engine import Engine
from agriculture.wire import *

def test_timeout_and_late_ack():
    e=Engine(":memory:",{});e.hub.mode="real";e.hub.ready=True;e.hub.allowed={"out:"+CAP,"in:"+CAP}
    s=e.field("FARM-DEMO-01")
    q=dict(facility_id=s["farm"]["facility"],asset_id=s["farm"]["asset"],required_kw=4,window_start=e.now().isoformat(),window_end=(e.now()+timedelta(hours=1)).isoformat())
    m=e.hub.envelope(s["scope"],uid(),s["scenario"],CAP,"task_request",dict(task_type=CAP,**q),task_id=uid())
    e.hub.send(s["scope"],m)
    e.demo_time+=timedelta(seconds=121);e.hub.timeouts()
    assert e.db.execute("SELECT state FROM tasks WHERE id=?",(m["task_id"],)).fetchone()[0]=="timeout"
    reply=e.hub.envelope(s["scope"],m["correlation_id"],s["scenario"],CAP,"task_ack",dict(task_type=CAP),task_id=m["task_id"],status="accepted")
    e.hub.record(reply,s["scope"],True)
    assert e.db.execute("SELECT state FROM tasks WHERE id=?",(m["task_id"],)).fetchone()[0]=="accepted"

def test_old_road_event_ignored():
    e=Engine(":memory:",{});s=e.field("FARM-DEMO-01");s["fixtures"]["road"]="primary"
    e.advance();e.inject(s,["road"])
    v=s["road_version"]
    m=e.hub.envelope(s["scope"],uid(),s["scenario"],OPEN,"event",dict(segment_id="SEG-DEMO-01",effective_from=e.now().isoformat(),approval_ref="MOCK",road_state_version=v),location=dict(lat=31.55,lon=35.05))
    assert not e.apply_event(s,m)
    assert "SEG-DEMO-01" in s["roads"]

@pytest.mark.parametrize("material",["mixed","medical"])
def test_unsupported_pickup(material):
    e=Engine(":memory:",{});s=e.field("FARM-DEMO-01")
    with pytest.raises(Problem):
        e.task(s,uid(),PICKUP,dict(pickup_id=uid(),material=material,weight_kg=30,pickup_point=dict(lat=31.55,lon=35.05),window_start=e.now().isoformat(),window_end=(e.now()+timedelta(hours=1)).isoformat()))

@pytest.mark.parametrize("change",[{"data_kind":"observed"},{"source_ref":""},{"window_end":"2026-12-04T00:00:00+02:00"}])
def test_forecast_validation(change):
    e=Engine(":memory:",{});s=e.field("FARM-DEMO-01")
    p=dict(dataset_id=uid(),zone_id=s["farm"]["zone"],harvest_kg=1000,window_start=e.now().isoformat(),window_end=(e.now()+timedelta(days=1)).isoformat(),source_ref="MOCK-reading",data_kind="forecast")
    p.update(change)
    with pytest.raises(Problem):e.send_event(s,e.current(s),FORECAST,p)

def test_http_retry_uses_same_envelope():
    seen=[]
    def handler(req):
        if req.url.path=="/v1/agents":return httpx.Response(200,json={"agent_id":json.loads(req.content)["agent_id"],"registered":True})
        seen.append(json.loads(req.content))
        return httpx.Response(503)
    e=Engine(":memory:",{"HUB_MODE":"real","HUB_URL":"http://localhost","HUB_API_KEY":"key","HUB_ENABLED":"out:agent_activity"},transport=httpx.MockTransport(handler))
    now=e.now();e.clock_override=lambda:now
    e.hub.flush();first=list(seen);seen.clear()
    now+=timedelta(seconds=2);e.hub.flush()
    assert first==seen
    assert all(r[0]==2 for r in e.db.execute("SELECT attempt FROM messages"))

def test_real_unconfigured():
    e=Engine(":memory:",{"HUB_MODE":"real"})
    assert not e.hub.ready
    assert e.field("FARM-DEMO-01")["run"] is None
    assert not e.hub.enabled(ROUTE,"out")

