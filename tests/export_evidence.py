"""Generate portable contract artifacts and actual mock trace evidence."""
import json
from pathlib import Path
from fastapi.testclient import TestClient
from app import make_app

out=Path("docs/evidence");out.mkdir(parents=True,exist_ok=True)
with TestClient(make_app(":memory:",{})) as c:
    Path("docs/openapi.json").write_text(json.dumps(c.get("/openapi.json").json(),indent=2))
    Path("docs/contracts.json").write_text(json.dumps(c.get("/api/contracts").json(),indent=2))
    url="/api/fields/FARM-DEMO-01"
    for suffix,fixtures in [("success",{}),("failure",{"quality":"unsafe","road":"all","weight":60,"dataset":"source"})]:
        d=c.post(url+"/fixtures",json=fixtures).json()
        plan=d["field"]["plans"]["pickup"]
        c.post(url+"/plans/pickup",json={"version":plan["version"],"decision":"approved"})
        for rid in ["R07","R18","R22","R25","R28"]:
            trace=c.get("/api/runs/"+d["field"]["run"]+"/trace",params={"relationship":rid}).json()
            (out/(rid+"-"+suffix+"-MOCK.json")).write_text(json.dumps(trace,indent=2))
print("Generated OpenAPI, schemas and ten actual MOCK trace exports.")

