import asyncio
import csv
import io
import json
import logging
from contextlib import asynccontextmanager, suppress
from typing import Literal
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from agriculture.engine import Engine, ROOT, GIS, PRESETS, DEFAULTS, fallback_settings
from agriculture.agents import Reading
from agriculture.playback import IrrigationPlayback
from agriculture.wire import *

class Changes(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False)
    allocation: float|None=Field(default=8,ge=0,le=10000)
    supply: float|None=Field(default=5,ge=0,le=1000)
    capacity: float|None=Field(default=5,ge=0,le=1000)
    quality: Literal["safe","unsafe","unknown"]="safe"
    water_expired: bool=False
    power_expired: bool=False
    route_expired: bool=False
    road: Literal["open","primary","all"]="open"
    weight: float=Field(default=30,ge=0,le=10000)
    material: Literal["organic","mixed","medical"]="organic"
    dataset: Literal["valid","period","source","label"]="valid"

class ScenarioInput(BaseModel):
    preset:str
    fixtures:Changes
    moisture:float|None=Field(default=20,ge=0,le=100)
class ReviewInput(BaseModel):
    version:int
    decision:Literal["approved","rejected"]
class CSVInput(BaseModel):
    text:str=Field(max_length=32000)
class ResetInput(BaseModel):
    confirm:Literal["RESET"]

def make_app(database=None,settings=None,clock=None,transport=None):
    settings=fallback_settings() if settings is None else settings
    @asynccontextmanager
    async def lifespan(app):
        path=database or settings.get("AGRI_DB") or ROOT/"data"/("fields-"+settings.get("HUB_MODE","mock")+".sqlite3")
        if str(path)!=":memory:":Path(path).parent.mkdir(parents=True,exist_ok=True)
        en=Engine(path,settings,clock,transport);app.state.engine=en
        def tick():
            with en.atomic():
                if not en.hub.ready:en.hub.register()
                en.hub.flush()
                en.hub.poll(en.receive);en.hub.timeouts()
                for row in en.db.execute("SELECT body FROM fields").fetchall():en.refresh(json.loads(row[0]))
        async def worker():
            while True:
                await asyncio.sleep(4)
                try:await asyncio.to_thread(tick)
                except Exception as e:en.hub.problem="Hub reconciliation pending. "+str(e)[:180]
        task=asyncio.create_task(worker())
        yield
        task.cancel()
        with suppress(asyncio.CancelledError):await task
        with en.lock:
            if en.hub.http:en.hub.http.close()
            en.db.close()
    api=FastAPI(title="Smart Agriculture · Hebron",version="3.0",lifespan=lifespan,docs_url=None,redoc_url=None)
    def engine():return api.state.engine
    @api.exception_handler(Problem)
    async def problem(req,e):
        d=dict(code=e.code,message=e.message,details={})
        if e.message_id:d["message_id"]=e.message_id
        return JSONResponse(dict(error=d),status_code=e.status)
    @api.exception_handler(RequestValidationError)
    async def invalid(req,e):
        issues=[dict(field=".".join(map(str,x["loc"][1:])),message=x["msg"]) for x in e.errors()]
        return JSONResponse(dict(error=dict(code="INVALID_MESSAGE",message="Check the highlighted input values.",details=dict(fields=issues))),status_code=400)
    @api.exception_handler(HTTPException)
    async def httperr(req,e):return await problem(req,Problem(str(e.detail),e.status_code,"NOT_FOUND" if e.status_code==404 else "INVALID_MESSAGE"))
    @api.exception_handler(Exception)
    async def unexpected(req,e):
        logging.exception("Agriculture application error")
        return await problem(req,Problem("Unexpected application error.",500,"INTERNAL_ERROR"))
    @api.get("/health")
    def health():
        en=engine()
        if not en.hub.ready:raise Problem(en.hub.problem,503,"SERVICE_UNAVAILABLE")
        return dict(status="ok",version="3.0",time=en.now().isoformat())
    @api.get("/api/farms.geojson")
    def points():
        return dict(type="FeatureCollection",features=[dict(type="Feature",geometry=dict(type="Point",coordinates=[f["lon"],f["lat"]]),properties=dict(id=f["id"],name=f["name"],source="Synthetic Hebron GIS")) for f in GIS["farms"]])
    @api.get("/api/fields/{scope}")
    def field(scope:str):
        en=engine()
        with en.atomic():
            s=en.field(scope)
            if s.get("playback"):en._playback_time=instant(s["playback"]["simulation_time"])
            try:return en.view(s)
            finally:en._playback_time=None
    @api.get("/api/fields/{scope}/alerts")
    def alerts(scope:str):
        v=field(scope);return (v["run"] or {}).get("alerts",[])
    @api.post("/api/fields/{scope}/readings")
    def update(scope:str,reading:Reading):
        en=engine()
        with en.atomic():
            s=en.field(scope);en.advance();s.pop("playback",None);en.reading(s,reading.model_dump());en.run(s,"Field readings changed");return en.view(s)
    @api.post("/api/fields/{scope}/import")
    def import_csv(scope:str,p:CSVInput):
        en=engine()
        with en.atomic():
            s=en.field(scope);rows=list(csv.DictReader(io.StringIO(p.text.lstrip("\ufeff"))))
            if not 1<=len(rows)<=100:raise Problem("Import between 1 and 100 readings.")
            for i,row in enumerate(rows,2):
                try:
                    if set(row)!=set(Reading.model_fields):raise ValueError("Use the five sample columns.")
                    en.reading(s,{k:(None if v=="" else v) for k,v in row.items()})
                except (ValueError,Problem) as e:raise Problem(f"Row {i}: {e}") from e
            en.run(s,f"Imported {len(rows)} readings");return en.view(s)
    @api.get("/api/fields/{scope}/sample.csv")
    def sample(scope:str):
        en=engine()
        with en.atomic():en.field(scope)
        return Response("observed_at,moisture,temperature,humidity,rain\r\n"+en.now().isoformat()+",22,25,62,0\r\n",media_type="text/csv",headers={"Content-Disposition":"attachment; filename=field-readings.csv"})
    @api.post("/api/fields/{scope}/plans/{action}")
    def review(scope:str,action:Literal["irrigation","delivery","pickup"],p:ReviewInput):
        en=engine()
        with en.atomic():
            s=en.field(scope)
            if s.get("playback"):en._playback_time=instant(s["playback"]["simulation_time"])
            try:
                en.refresh(s)
                en.review(s,action,p.version,p.decision)
                return en.view(s)
            finally:
                en._playback_time=None
    @api.get("/api/fields/{scope}/plans/{action}/history")
    def history(scope:str,action:str):
        en=engine()
        with en.atomic():return [json.loads(r[0]) for r in en.db.execute("SELECT body FROM reviews WHERE scope=? AND action=? ORDER BY version DESC",(scope,action))]
    @api.get("/api/fields/{scope}/runs")
    def runs(scope:str):
        en=engine()
        with en.atomic():return [dict(id=r["id"],time=b["time"],reason=b["reason"]) for r in en.db.execute("SELECT * FROM runs WHERE scope=? ORDER BY rowid DESC",(scope,)) for b in [json.loads(r["body"])]]
    @api.get("/api/runs/{corr}/trace")
    def trace(corr:str,relationship:str|None=None):
        en=engine()
        with en.atomic():
            row=en.db.execute("SELECT * FROM runs WHERE id=?",(corr,)).fetchone()
            if not row:raise Problem("Run not found.",404,"NOT_FOUND")
            run=json.loads(row["body"]);messages=en.hub.trace(corr)
            return dict(evidence="MOCK" if en.fixed else "Real Hub · simulated",joint_tests="PENDING",run=run,
                        messages=[m for m in messages if not relationship or m["envelope"].get("relationship_id")==relationship],
                        tasks=[dict(r) for r in en.db.execute("SELECT name,state,id,deadline FROM tasks WHERE corr=?",(corr,))],
                        errors=[dict(r) for r in en.db.execute("SELECT contract,reason FROM diagnostics WHERE corr=?",(corr,))])
    keep_mock=lambda en: None if en.fixed else (_ for _ in ()).throw(Problem("Scenario controls require Mock Hub mode.",403,"FORBIDDEN"))
    @api.post("/api/fields/{scope}/fixtures")
    def change(scope:str,p:Changes):
        en=engine()
        with en.atomic():
            keep_mock(en);s=en.field(scope);en.advance();updates=p.model_dump(exclude_unset=True)
            changed={k for k,v in updates.items() if s["fixtures"].get(k)!=v}
            keys=set(updates);s["fixtures"].update(updates)
            parts=[name for name,fields in (("water",{"allocation","quality","water_expired"}),("power",{"supply","capacity","power_expired"}),("road",{"road"})) if fields & keys]
            corr=en.inject(s,parts);en.run(s,"Updated "+", ".join(k.replace("_"," ") for k in sorted(changed or {"evidence refreshed"})),corr);return en.view(s)
    @api.post("/api/fields/{scope}/scenarios")
    def scenario(scope:str,p:ScenarioInput):
        en=engine()
        with en.atomic():
            keep_mock(en)
            if p.preset not in PRESETS:raise Problem("Unknown scenario.")
            parent=en.field(scope);en.advance();s=en.new_field("demo-"+uid(),parent["farm"],p.preset,False)
            s["fixtures"]=p.fixtures.model_dump();r=dict(parent.get("reading") or {},moisture=p.moisture,observed_at=en.now().isoformat())
            en.reading(s,r)
            if p.preset=="SCN-irrigation":
                allocation=s["fixtures"]["allocation"];s["fixtures"]["allocation"]=20
                corr=en.inject(s);en.run(s,"Starting allocation",corr);s["fixtures"]["allocation"]=allocation;en.advance()
            corr=en.inject(s);en.run(s,PRESETS[p.preset],corr);return en.view(s)
    @api.post("/api/fields/{scope}/reset")
    def reset(scope:str,p:ResetInput):
        en=engine()
        with en.atomic():
            keep_mock(en);s=en.field(scope)
            if not scope.startswith("demo-"):raise Problem("Only isolated scenario sessions can be reset.")
            s["fixtures"]=DEFAULTS.copy();en.advance();f=s["farm"]
            en.reading(s,dict(moisture=f["moisture"],humidity=58,rain=0,temperature=24,observed_at=en.now().isoformat()))
            corr=en.inject(s);en.run(s,"Demo fixtures reset",corr);return en.view(s)
    @api.get("/api/contracts")
    def schemas():return {"envelope":Envelope.model_json_schema(),"events":{n:m.model_json_schema() for n,m in EVENTS.items()},"requests":{n:m.model_json_schema() for n,m in REQUESTS.items()},"completed":{n:m.model_json_schema() for n,m in RESULTS.items()}}
    @api.get("/api/reviewer-files/{case}")
    def reviewer_file(case:Literal["scenario_success.json","scenario_unavailable.json"]):
        return FileResponse(ROOT/"scenarios"/"irrigation"/case,media_type="application/json",filename=case)
    @api.post("/api/irrigation/validate")
    def validate_playback(candidate:IrrigationPlayback):
        if engine().hub.mode!="mock":raise Problem("Reviewer playback requires Mock Hub mode.",403,"FORBIDDEN")
        return candidate.model_dump(mode="json")
    @api.post("/api/irrigation/run")
    def run_playback(candidate:IrrigationPlayback):
        en=engine()
        with en.atomic():
            return en.playback(candidate.model_dump(mode="json"))
    @api.post("/api/irrigation/reset")
    def reset_playback():
        en=engine()
        if en.hub.mode!="mock":raise Problem("Reviewer playback requires Mock Hub mode.",403,"FORBIDDEN")
        with en.atomic():
            baseline=json.loads((ROOT/"scenarios"/"irrigation"/"scenario_success.json").read_text(encoding="utf-8"))
            farm=next(f for f in GIS["farms"] if f["id"]==baseline["farm_id"])
            s=en.new_field("review-"+uid(),farm,"SCN-irrigation",False)
            return {"baseline":baseline,"field":en.view(s)}
    @api.get("/")
    def index():return FileResponse(ROOT/"web/index.html")
    api.mount("/assets",StaticFiles(directory=ROOT/"web",check_dir=False),name="assets")
    return api

app=make_app()
if __name__=="__main__":
    import uvicorn
    uvicorn.run(app,host="127.0.0.1",port=8000)

