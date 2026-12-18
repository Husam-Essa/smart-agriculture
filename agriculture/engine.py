import json
import sqlite3
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import RLock
from . import agents
from .hub import Hub, dump
from .wire import *

ROOT=Path(__file__).resolve().parents[1]
GIS=json.loads((ROOT/"fixtures/hebron.json").read_text())
START=instant("2026-12-05T10:42:00+02:00")
NAMES=["Crop monitoring","Plant health","Yield prediction","Resource planning","Harvest and distribution"]
PRESETS={
 "SCN-irrigation":"Irrigation allocation","SCN-water-road-01":"Water and road access","SCN-water-quality":"Water quality",
 "SCN-harvest-market":"Harvest to market","SCN-organic-intake":"Organic residue pickup","SCN-city-learning":"City learning forecast"
}
DEFAULTS=dict(allocation=8,quality="safe",supply=5,capacity=5,water_expired=False,power_expired=False,route_expired=False,
              road="open",weight=30,material="organic",dataset="valid")
def fallback_settings():
    import os
    env={}
    if (ROOT/".env").exists():
        for line in (ROOT/".env").read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k,v=line.split("=",1);env[k.strip()]=v.strip().strip('"').strip("'")
    return {**env,**os.environ}

class Engine:
    def __init__(self,path,settings,clock=None,transport=None):
        self.db=sqlite3.connect(str(path),check_same_thread=False)
        self.db.row_factory=sqlite3.Row;self.db.execute("PRAGMA journal_mode=WAL")
        self.lock=RLock();self.settings=settings
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS fields(scope TEXT PRIMARY KEY,body TEXT);
        CREATE TABLE IF NOT EXISTS samples(id TEXT PRIMARY KEY,scope TEXT,body TEXT);
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,scope TEXT,body TEXT);
        CREATE TABLE IF NOT EXISTS reviews(scope TEXT,action TEXT,version INTEGER,body TEXT,PRIMARY KEY(scope,action,version));
        CREATE TABLE IF NOT EXISTS diagnostics(corr TEXT,contract TEXT,reason TEXT);
        """)
        self.fixed=settings.get("HUB_MODE","mock")=="mock"
        self.clock_override=clock
        self.demo_time=START
        self.hub=Hub(self.db,self.now,settings,transport)
        saved=self.db.execute("SELECT value FROM meta WHERE key='clock'").fetchone()
        if saved:self.demo_time=instant(saved[0])
        with self.atomic():
            self.hub.register()
            boot=uid()
            for agent in AGENTS:self.activity("startup",boot,"SCN-startup",agent,"idle","Ready for field data.")
            if not self.db.execute("SELECT 1 FROM fields LIMIT 1").fetchone():
                for f in GIS["farms"]:
                    self.new_field(f["id"],f,"SCN-field",self.fixed)
    def now(self):
        if self.clock_override:return self.clock_override()
        if getattr(self,"_playback_time",None):return self._playback_time
        return self.demo_time if self.fixed else datetime.now(timezone.utc)
    def advance(self):
        if self.fixed:
            self.demo_time+=timedelta(seconds=1)
            self.db.execute("INSERT OR REPLACE INTO meta VALUES('clock',?)",(self.demo_time.isoformat(),))
    @contextmanager
    def atomic(self):
        with self.lock,self.db:yield
    def field(self,scope):
        row=self.db.execute("SELECT body FROM fields WHERE scope=?",(scope,)).fetchone()
        if not row:raise Problem("Field session was not found.",404,"NOT_FOUND")
        return json.loads(row[0])
    def save(self,s):
        self.db.execute("INSERT OR REPLACE INTO fields VALUES(?,?)",(s["scope"],dump(s)))
    def activity(self,scope,corr,scenario,agent,status,summary,**payload):
        m=self.hub.envelope(scope,corr,scenario,"agent_activity","agent_activity",dict(action=status,summary=summary,**payload),agent=agent,status=status)
        self.hub.send(scope,m)
    def new_field(self,scope,f,scenario,seed):
        s=dict(scope=scope,farm=f,scenario=scenario,fixtures=DEFAULTS.copy(),water={},power={},road_version=0,roads={},plans={},run=None)
        self.save(s)
        if seed:
            for i,offset in enumerate([6,5,3,2,0]):
                self.reading(s,dict(moisture=f["moisture"]+offset,temperature=24+GIS["farms"].index(f),humidity=62-i,rain=0,observed_at=(self.now()-timedelta(hours=(4-i)*3)).isoformat()))
            if f["id"]=="FARM-DEMO-01":
                s["fixtures"]["allocation"]=20;self.inject(s);self.run(s,"Initial water allocation")
                self.advance();s["fixtures"]["allocation"]=8
            self.inject(s);self.run(s,"Field readings and allocation reviewed")
        return s
    def reading(self,s,r):
        try:
            r=agents.Reading.model_validate(r).model_dump()
            dt=instant(r["observed_at"])
            if dt>self.now()+timedelta(minutes=5):raise ValueError("Observation is in the future.")
            if s.get("reading") and dt<instant(s["reading"]["observed_at"]):raise ValueError("Observation predates the current reading.")
        except ValueError as e:raise Problem(str(e)) from e
        rid=uid();self.db.execute("INSERT INTO samples VALUES(?,?,?)",(rid,s["scope"],dump(r)))
        s.update(reading=r,reading_ref=rid);self.save(s)
    def inject(self,s,which=("water","power","road"),corr=None):
        if not self.fixed:raise Problem("Mock fixtures are unavailable in Real Hub mode.",403,"FORBIDDEN")
        corr=corr or uid(); f=s["farm"];fx=s["fixtures"];now=self.now()
        def at(hours):return (now+timedelta(hours=hours)).isoformat()
        def emit(name,p,**extra):
            m=self.hub.envelope(s["scope"],corr,s["scenario"],name,"event",p,location=dict(lat=f["lat"],lon=f["lon"]),**extra)
            self.hub.record(m,s["scope"],incoming=True);self.apply_event(s,m)
        if "water" in which:
            age=-1 if fx["water_expired"] else 4
            emit(WATER,dict(zone_id=f["zone"],available_m3=fx["allocation"],quality_state=fx["quality"],window_start=at(-3),window_end=at(4),observed_at=at(-2 if age<0 else 0),valid_until=at(age)))
        if "power" in which:
            age=-1 if fx["power_expired"] else 4
            emit(POWER,dict(facility_id=f["facility"],asset_id=f["asset"],available_kw=fx["supply"],supply_state="available" if fx["supply"] is not None else "unknown",backup_state="unknown",observed_at=at(-2 if age<0 else 0),valid_until=at(age),source_ref="FIX-POWER-04"))
        if "road" in which:
            closed={"open":set(),"primary":{"SEG-DEMO-01"},"all":set(GIS["segments"])}[fx["road"]]
            for seg,path in zip(GIS["segments"],("primary","alternate")):
                if (seg in s["roads"])==(seg in closed):continue
                p=dict(segment_id=seg,road_state_version=s["road_version"]+1,approval_ref="MOCK-"+uid(),effective_from=at(0),geometry=dict(type="LineString",coordinates=GIS[path][1:3]))
                if seg in closed:p["effective_until"]=at(4)
                emit(CLOSE if seg in closed else OPEN,p)
        self.save(s);return corr
    def apply_event(self,s,m):
        p=m["payload"];name=contract(m);f=s["farm"]
        if name in (WATER,POWER):
            key="water" if name==WATER else "power"
            if (name==WATER and p["zone_id"]!=f["zone"]) or (name==POWER and (p["facility_id"]!=f["facility"] or p.get("asset_id",f["asset"])!=f["asset"])):return False
            old=s[key]
            if old and (instant(m["timestamp"]),instant(p["observed_at"]))<(instant(old["_sent"]),instant(old["observed_at"])):return False
            # Equal-time disagreement is restrictive until an unambiguous newer record.
            if old and m["timestamp"]==old["_sent"] and p["observed_at"]==old["observed_at"]:
                qty="available_m3" if name==WATER else "available_kw";p=dict(p)
                p[qty]=None if None in (p[qty],old[qty]) else min(p[qty],old[qty])
                if name==WATER and old["quality_state"]!="safe":p["quality_state"]=old["quality_state"]
                if name==POWER and old["supply_state"] in ("unknown","unavailable"):p["supply_state"]=old["supply_state"]
            s[key]=dict(p,_id=m["message_id"],_sent=m["timestamp"]);return True
        if name in (CLOSE,OPEN):
            if p["road_state_version"]<=s["road_version"]:return False
            s["road_version"]=p["road_state_version"]
            if name==CLOSE:s["roads"][p["segment_id"]]=p
            else:s["roads"].pop(p["segment_id"],None)
            return True
        return False
    def mock_result(self,s,name,q):
        fx=s["fixtures"];now=self.now();until=(now+timedelta(hours=3)).isoformat()
        if name==ASSESS:
            w=s["water"]
            if not w:return None,"STALE_DATA"
            return {k:w[k] for k in ("zone_id","quality_state","available_m3","window_start","window_end","valid_until")}|dict(source_ref=w["_id"]),None
        if name==CAP:
            kw=fx["capacity"]
            valid_until=s["power"].get("valid_until",until) if s.get("playback") else until
            return dict(capacity_state="unknown" if kw is None else "available" if kw>=q["required_kw"] else "insufficient",available_kw=kw,source_ref="FIX-POWER-04:capacity",valid_until=valid_until),None
        if name==ROUTE:
            paths=[(k,seg) for k,seg in zip(("primary","alternate"),GIS["segments"]) if seg not in q["avoid_segment_ids"]]
            if not paths:return None,"NO_ROUTE"
            k,_=paths[0];pts=[[q["origin"]["lon"],q["origin"]["lat"]],*GIS[k],[q["destination"]["lon"],q["destination"]["lat"]]]
            km=sum(math.hypot((b[0]-a[0])*94.8,(b[1]-a[1])*111.2) for a,b in zip(pts,pts[1:]))
            return dict(route_id="FIX-MAP-01-"+k,geometry=dict(type="LineString",coordinates=pts),eta_s=round(km/(28 if k=="primary" else 20)*3600),road_state_version=s["road_version"],valid_until=(now-timedelta(seconds=1)).isoformat() if fx["route_expired"] else until),None
        if q["weight_kg"]>GIS["pickup_limit_kg"]:return None,"INSUFFICIENT_CAPACITY"
        return dict(pickup_id=q["pickup_id"],accepted_weight_kg=q["weight_kg"],pickup_window_start=q["window_start"],pickup_window_end=q["window_end"]),None
    def task(self,s,corr,name,p,incident=None):
        args=dict(task_id=uid());scope=s["scope"]
        if incident:args["incident_id"]=incident
        req=self.hub.envelope(scope,corr,s["scenario"],name,"task_request",dict(task_type=name,**p),**args)
        self.hub.send(scope,req)
        if self.fixed:
            result,reason=self.mock_result(s,name,p)
            reject=reason=="INSUFFICIENT_CAPACITY"
            for kind,status,data in [("task_ack","rejected" if reject else "accepted",dict(reason_code=reason) if reject else {})]+([] if reject else [("task_status","completed" if result else "failed",result or dict(reason_code=reason))]):
                m=self.hub.envelope(scope,corr,s["scenario"],name,kind,dict(task_type=name,**data),status=status,**args)
                self.hub.record(m,scope,incoming=True)
        return req["task_id"]
    def result(self,task_id):
        row=self.db.execute("SELECT state,result FROM tasks WHERE id=?",(task_id,)).fetchone()
        if not row:return {}
        if row[1]:
            m=json.loads(row[1])
            return dict(m["payload"],_id=m["message_id"]) if row[0]=="completed" else dict(reason_code=m["payload"].get("reason_code",row[0]))
        return dict(reason_code=row[0])
    def active_roads(self,s):
        return {k:v for k,v in s["roads"].items() if instant(v["effective_from"])<=self.now()<instant(v["effective_until"])}
    def run(self,s,reason,corr=None,incident=None):
        corr=corr or uid();f=s["farm"]; now=self.now()
        r=s.get("reading",dict(moisture=None,temperature=None,humidity=None,rain=None,observed_at=now.isoformat()))
        sample=agents.monitor(f,r,now);plant=agents.health(f,sample);forecast=agents.predict(f,plant,now)
        run=dict(id=corr,scope=s["scope"],reason=reason,time=now.isoformat(),incident=incident,monitor=sample,health=plant,forecast=forecast,tasks={},reading_ref=s.get("reading_ref"),alerts=plant["reasons"],steps=[])
        if s.get("playback"):run["submitted"]=s["playback"]
        def hand(src,dst,summary):
            self.activity(s["scope"],corr,s["scenario"],src,"sending",summary,counterpart_agent_id=dst)
            self.activity(s["scope"],corr,s["scenario"],dst,"processing",summary,counterpart_agent_id=src)
        self.activity(s["scope"],corr,s["scenario"],A1,"processing","Validating the field observation.")
        hand(A1,A2,"Validated observation" if sample["valid"] else "Reading quality warning")
        hand(A2,A3,"Stress score and reliability");hand(A2,A4,"Moisture deficit and stress")
        hand(A3,A4,"Maturity and harvest estimate");hand(A3,A5,"Forecast weight and harvest window")
        pos=dict(lat=f["lat"],lon=f["lon"]); market={k:GIS["market"][k] for k in ("lat","lon")}
        if forecast["kg"] is not None:
            p=dict(dataset_id="ZONE-"+corr,zone_id=f["zone"],harvest_kg=forecast["kg"],window_start=forecast["window_start"],window_end=forecast["window_end"],source_ref="reading:"+s["reading_ref"],data_kind="forecast")
            if self.fixed and s["fixtures"]["dataset"]!="valid":
                issue=s["fixtures"]["dataset"]
                if issue=="source":p.pop("source_ref")
                elif issue=="period":p["window_end"]=p["window_start"]
                else:p["data_kind"]="observed"
            try:self.send_event(s,run,FORECAST,p)
            except Problem as e:
                self.db.execute("INSERT INTO diagnostics VALUES(?,?,?)",(corr,FORECAST,e.message))
                self.activity(s["scope"],corr,s["scenario"],A3,"error","Zone forecast failed local contract validation.")
        need=agents.demand(f,plant,forecast,r);window=dict(window_start=now.isoformat(),window_end=(now+timedelta(hours=1)).isoformat())
        run["window"]=window
        if need["need"] is not None:
            for name,p in [(ASSESS,dict(zone_id=f["zone"],required_m3=need["need"],**window)),(CAP,dict(facility_id=f["facility"],asset_id=f["asset"],required_kw=need["kw"],**window))]:
                run["tasks"][name]=self.task(s,corr,name,p,incident)
        self.compute_resources(s,run);hand(A4,A5,"Irrigation decision and collection constraints")
        if forecast["kg"] is not None:
            run["tasks"][ROUTE]=self.task(s,corr,ROUTE,dict(origin=pos,destination=market,mode="delivery",purpose="Harvest collection for Hebron market",avoid_segment_ids=list(self.active_roads(s))),incident)
        self.finish(s,run,reason)
        return run
    def send_event(self,s,run,name,p):
        extra=dict(location={k:s["farm"][k] for k in ("lat","lon")})
        if run.get("incident"):extra["incident_id"]=run["incident"]
        m=self.hub.envelope(s["scope"],run["id"],s["scenario"],name,"event",p,**extra)
        return self.hub.send(s["scope"],m)
    def compute_resources(self,s,run):
        t=run["tasks"];assess=self.result(t.get(ASSESS));cap=self.result(t.get(CAP))
        resource=agents.resources(s["farm"],run["health"],run["forecast"],run["monitor"]["reading"],s["water"],s["power"],assess if "zone_id" in assess else {},cap,self.now())
        refs=[v for v in (s.get("reading_ref"),s["water"].get("_id"),s["power"].get("_id"),assess.get("_id"),cap.get("_id")) if v]
        p=dict(farm_id=s["farm"]["id"],zone_id=s["farm"]["zone"],decision_state=resource["state"],reason_code=resource["code"],input_refs=refs,**run["window"])
        if "recommended_m3" in resource:p["recommended_m3"]=resource["recommended_m3"]
        if run.get("decision_payload")!=p:self.send_event(s,run,DECISION,p)
        run.update(resource=resource,decision_payload=p)
    def finish(self,s,run,reason):
        t=run["tasks"];r=run["resource"];fc=run["forecast"]
        route=self.result(t.get(ROUTE))
        dist=agents.distribute(s["farm"],fc,r,route,s["road_version"],self.now(),s["fixtures"])
        run["distribution"]=dist
        history=s["plans"];common=dict(window_start=fc.get("window_start"),window_end=fc.get("window_end"))
        fresh_reading=(instant(run["monitor"]["reading"]["observed_at"])+timedelta(hours=24)).isoformat()
        limits=[v for v in (r["expiry"],run["window"]["window_end"],fresh_reading) if v]
        irrig=dict(eligible=r["state"]=="recommended" and bool(r.get("recommended_m3")),expiry=min(limits,key=instant),**run["window"],resource=r,evidence=[s["water"].get("_id"),s["power"].get("_id"),s.get("reading_ref")])
        delivery=dict(eligible=bool(dist["route"]),expiry=dist["route"]["valid_until"] if dist["route"] else None,route=dist["route"],kg=fc["kg"],reason=dist["route_reason"],note=dist["collection_note"],**common)
        pickup=dict(eligible=bool(fc.get("kg")) and dist["material"]=="organic" and bool(dist["residue_kg"]),expiry=fc.get("window_end"),weight=dist["residue_kg"],material=dist["material"],**common)
        for action,proposal in [("irrigation",irrig),("delivery",delivery),("pickup",pickup)]:
            old=history.get(action)
            if old and old["proposal"]==proposal:continue
            invalidated=None
            if old and old["status"]=="approved":
                old.update(status="invalidated",invalidated_by=reason);self.store_plan(s,action,old)
                invalidated=f"Previous approval invalidated. {reason}."
            if old and old.get("invalidated") and not invalidated:invalidated=old["invalidated"]
            plan=dict(version=(old["version"]+1 if old else 1),proposal=proposal,status="pending" if proposal["eligible"] else "blocked",invalidated=invalidated,run=run["id"],action=action,approval_ref=None)
            history[action]=plan;self.store_plan(s,action,plan)
        run["steps"]=[
            ["Reading validated." if run["monitor"]["valid"] else "Reading requires attention.",run["monitor"]],
            [run["health"]["severity"]+" plant stress.",run["health"]],
            [f"Forecast {fc['kg']:,} kg." if fc["kg"] is not None else fc["reason"],fc],
            [r["reason"],r],[dist["route_reason"],dist]]
        for agent,(summary,_) in zip(AGENTS,run["steps"]):
            self.activity(s["scope"],run["id"],s["scenario"],agent,"completed",summary)
        s["run"]=run["id"];self.save(s)
        self.db.execute("INSERT OR REPLACE INTO runs VALUES(?,?,?)",(run["id"],s["scope"],dump(run)))
    def store_plan(self,s,action,plan):
        self.db.execute("INSERT OR REPLACE INTO reviews VALUES(?,?,?,?)",(s["scope"],action,plan["version"],dump(plan)))
    def current(self,s):
        row=self.db.execute("SELECT body FROM runs WHERE id=?",(s["run"],)).fetchone()
        return json.loads(row[0]) if row else None
    def review(self,s,action,version,decision):
        p=s["plans"].get(action)
        if not p:raise Problem("Plan not found.",404,"NOT_FOUND")
        if version!=p["version"] or p["status"]!="pending":raise Problem("Plan changed or already reviewed. Open the current version.",409,"CONFLICT")
        if not p["proposal"]["eligible"] or (p["proposal"]["expiry"] and instant(p["proposal"]["expiry"])<=self.now()):raise Problem("Evidence expired. Analyze fresh inputs.",409,"STALE_DATA")
        p["status"]=decision;p["reviewed_at"]=self.now().isoformat()
        if decision=="approved":
            p["approval_ref"]=uid()
            if action=="pickup":
                q=p["proposal"];tid=self.task(s,s["run"],PICKUP,dict(pickup_id=p["approval_ref"],material=q["material"],weight_kg=q["weight"],pickup_point={k:s["farm"][k] for k in ("lat","lon")},window_start=q["window_start"],window_end=q["window_end"]),self.current(s).get("incident"))
                p.update(task_id=tid,pickup_result=self.result(tid))
        self.store_plan(s,action,p);self.save(s)
    def receive(self,m):
        validate(m,self.now());corr=m["correlation_id"]
        row=self.db.execute("SELECT scope FROM tasks WHERE id=?",(m.get("task_id"),)).fetchone()
        scope=row[0] if row else "shared"
        if not self.hub.record(m,scope,True):return
        if row:
            s=self.field(scope)
            if contract(m)==PICKUP:
                p=s["plans"].get("pickup",{})
                if p.get("task_id")==m["task_id"]:p["pickup_result"]=self.result(p["task_id"]);self.store_plan(s,"pickup",p);self.save(s)
            elif s["run"]==corr:
                run=self.current(s);self.compute_resources(s,run);self.finish(s,run,"Partner task updated")
            return
        for row in self.db.execute("SELECT body FROM fields").fetchall():
            s=json.loads(row[0])
            if self.apply_event(s,m):
                # A city event may affect several distinct field workflows.
                workflow=corr if not self.db.execute("SELECT 1 FROM runs WHERE id=?",(corr,)).fetchone() else uid()
                self.run(s,"New "+contract(m),workflow,m.get("incident_id"))
    def refresh(self,s):
        run=self.current(s)
        if not run:return
        now=self.now()
        expired=any(p["status"] in ("approved","pending") and p["proposal"].get("expiry") and instant(p["proposal"]["expiry"])<=now for p in s["plans"].values())
        stale=run["monitor"]["valid"] and now-instant(run["monitor"]["reading"]["observed_at"])>timedelta(hours=24)
        if expired or stale:self.run(s,"Plan or reading validity expired")
    def view(self,s):
        self.refresh(s);run=self.current(s)
        readings=[json.loads(r[0]) for r in self.db.execute("SELECT body FROM samples WHERE scope=? ORDER BY rowid DESC LIMIT 12",(s["scope"],))]
        return dict(field=s,run=run,history=readings[::-1],mode=self.hub.mode,now=self.now().isoformat(),hub_error=self.hub.problem,farms=GIS["farms"],market=GIS["market"],roads=self.active_roads(s),presets=PRESETS)

    def playback(self,model):
        """One normalized runner for browser file and manual inputs."""
        from .playback import IrrigationPlayback
        candidate=IrrigationPlayback.model_validate(model)
        if not self.fixed:raise Problem("Reviewer playback requires Mock Hub mode.",403,"FORBIDDEN")
        self._playback_time=instant(candidate.simulation_time)
        try:
            f=next(f for f in GIS["farms"] if f["id"]==candidate.farm_id)
            s=self.new_field("review-"+uid(),f,candidate.scenario_id,False)
            s["playback"]=candidate.model_dump(mode="json")
            s["fixtures"]["capacity"]=candidate.power.capacity_kw
            self.reading(s,candidate.reading.model_dump())
            corr=uid()
            water=candidate.water.model_dump(exclude={"fixture_id"})
            power=candidate.power.model_dump(exclude={"fixture_id","capacity_kw"})
            power["source_ref"]=candidate.power.fixture_id
            for name,p in ((WATER,water),(POWER,power)):
                m=self.hub.envelope(s["scope"],corr,s["scenario"],name,"event",p,location=dict(lat=f["lat"],lon=f["lon"]))
                self.hub.record(m,s["scope"],incoming=True)
                self.apply_event(s,m)
            self.run(s,"Reviewer irrigation playback",corr)
            return self.view(s)
        finally:
            self._playback_time=None

