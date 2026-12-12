import json
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from app import make_app
from agriculture.engine import Engine
from agriculture.wire import *

@pytest.fixture
def client():
    with TestClient(make_app(":memory:",{})) as c:yield c

def test_pipeline_and_approval(client):
    url="/api/fields/FARM-DEMO-01"
    d=client.get(url).json()
    assert d["run"]["resource"]["recommended_m3"]==8
    assert d["run"]["resource"]["need"]==12
    r=d["field"]["reading"];r["moisture"]=15
    d=client.post(url+"/readings",json=r).json()
    assert d["run"]["resource"]["need"]==18
    assert d["run"]["forecast"]["kg"]<2535
    d=client.post(url+"/fixtures",json={"supply":10,"capacity":10}).json()
    v=d["field"]["plans"]["irrigation"]["version"]
    assert client.post(url+"/plans/irrigation",json={"version":v,"decision":"approved"}).status_code==200
    d=client.post(url+"/fixtures",json={"quality":"unsafe"}).json()
    assert d["run"]["resource"]["state"]=="hold"
    assert "recommended_m3" not in d["run"]["resource"]
    assert d["field"]["plans"]["irrigation"]["invalidated"]
    assert client.post(url+"/plans/irrigation",json={"version":v,"decision":"approved"}).status_code==409
    d=client.post(url+"/fixtures",json={"quality":"safe","road":"primary"}).json()
    assert d["run"]["distribution"]["route"]["route_id"].endswith("alternate")
    d=client.post(url+"/fixtures",json={"road":"all"}).json()
    assert d["run"]["distribution"]["route"] is None

@pytest.mark.parametrize("fixtures,state",[({"power_expired":True},"water_only"),({"water_expired":True},"hold"),({"allocation":None},"hold"),({"quality":"unknown"},"hold"),({"supply":1},"water_only"),({"capacity":None},"water_only")])
def test_constraints(client,fixtures,state):
    d=client.post("/api/fields/FARM-DEMO-01/fixtures",json=fixtures).json()
    assert d["run"]["resource"]["state"]==state

@pytest.mark.parametrize("name",["irrigation","water-road-01","water-quality","harvest-market","organic-intake","city-learning"])
def test_presets(client,name):
    d=client.post("/api/fields/FARM-DEMO-01/scenarios",json={"preset":"SCN-"+name,"fixtures":{},"moisture":20})
    assert d.status_code==200,d.text
    assert d.json()["field"]["scope"].startswith("demo-")
    assert client.get("/api/fields/FARM-DEMO-01").json()["run"]["resource"]["need"]==12

@pytest.mark.parametrize("weight,status",[(30,"completed"),(60,"rejected")])
def test_pickup_once(client,weight,status):
    url="/api/fields/FARM-DEMO-01"
    d=client.post(url+"/fixtures",json={"weight":weight}).json()
    v=d["field"]["plans"]["pickup"]["version"]
    d=client.post(url+"/plans/pickup",json={"version":v,"decision":"approved"}).json()
    trace=client.get("/api/runs/"+d["field"]["run"]+"/trace").json()
    assert [t for t in trace["tasks"] if t["name"]==PICKUP][0]["state"]==status
    assert client.post(url+"/plans/pickup",json={"version":v,"decision":"approved"}).status_code==409

def test_missing_and_csv(client):
    url="/api/fields/FARM-DEMO-01";d=client.get(url).json()
    r=d["field"]["reading"];r["moisture"]=None
    d=client.post(url+"/readings",json=r).json()
    assert d["run"]["forecast"]["kg"] is None
    assert d["run"]["resource"]["state"]=="hold"
    assert client.post(url+"/import",json={"text":"bad\nvalue"}).status_code==400
    assert client.get("/health").json()["version"]=="3.0"
    assert client.get("/api/contracts").status_code==200

def test_restart(tmp_path):
    path=tmp_path/"db.sqlite3"
    e=Engine(path,{})
    with e.atomic():
        s=e.field("FARM-DEMO-01");e.review(s,"irrigation",s["plans"]["irrigation"]["version"],"approved")
    e.db.close();e=Engine(path,{})
    assert e.field("FARM-DEMO-01")["plans"]["irrigation"]["status"]=="approved"

def test_wire_dedup_and_invalid():
    e=Engine(":memory:",{});s=e.field("FARM-DEMO-01")
    m=json.loads(e.db.execute("SELECT body FROM messages WHERE body LIKE '%water.irrigation.availability%' LIMIT 1").fetchone()[0])
    assert e.hub.record(m,s["scope"],True) is False
    m["payload"]["available_m3"]=99
    with pytest.raises(Problem) as ex:e.hub.record(m,s["scope"],True)
    assert ex.value.status==409
    m["schema_version"]="2.0"
    with pytest.raises(Problem):validate(m,e.now())
    m["schema_version"]="3.0";m["source_agent_id"]=E1
    with pytest.raises(Problem):validate(m,e.now())

def test_real_http_transport():
    import httpx
    calls=[]
    def handler(req):
        calls.append(req)
        assert req.headers["X-API-Key"]=="test-key"
        if req.url.path=="/v1/agents":
            return httpx.Response(200,json={"agent_id":json.loads(req.content)["agent_id"],"registered":True})
        if req.method=="GET":return httpx.Response(200,json={"items":[],"next_cursor":"opaque/next"})
        return httpx.Response(202,json={"message_id":json.loads(req.content)["message_id"],"accepted":True})
    e=Engine(":memory:",{"HUB_MODE":"real","HUB_URL":"http://localhost:9000","HUB_API_KEY":"test-key","HUB_ENABLED":"out:agent_activity"},transport=httpx.MockTransport(handler))
    assert e.field("FARM-DEMO-01")["run"] is None
    with e.atomic():e.hub.flush();e.hub.poll(e.receive)
    assert len([c for c in calls if c.url.path=="/v1/agents"])==5
    assert e.db.execute("SELECT value FROM meta WHERE key='cursor'").fetchone()[0]=="opaque/next"

