"""Durable adapter. Both transports enter the same validation and task state machine."""
import json
import sqlite3
from datetime import timedelta
from urllib.parse import quote, urlparse
import httpx
from .wire import *

def dump(value): return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False)

class Hub:
    def __init__(self,db,clock,settings,transport=None):
        self.db,self.clock,self.settings=db,clock,settings
        self.mode=settings.get("HUB_MODE","mock")
        if self.mode not in ("mock","real"): raise ValueError("HUB_MODE must be mock or real")
        url=settings.get("HUB_URL","").rstrip("/")
        self.allowed=set(settings.get("HUB_ENABLED","").split(","))
        self.ready=self.mode=="mock"
        self.problem="" if self.ready else "Management Hub configuration required."
        self.http=None
        if self.mode=="real" and url and settings.get("HUB_API_KEY") and (urlparse(url).scheme=="https" or (urlparse(url).scheme=="http" and urlparse(url).hostname in ("localhost","127.0.0.1","::1"))):
            self.http=httpx.Client(base_url=url,headers={"X-API-Key":settings["HUB_API_KEY"]},transport=transport,timeout=3,trust_env=False)
        db.executescript("""
        CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY,corr TEXT,scope TEXT,body TEXT,delivery TEXT,attempt INTEGER DEFAULT 0,due TEXT);
        CREATE INDEX IF NOT EXISTS msg_corr ON messages(corr);
        CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,corr TEXT,name TEXT,scope TEXT,request TEXT,state TEXT,result TEXT,deadline TEXT);
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT);
        """)
        self.registered=set()

    def register(self):
        if self.mode=="mock" or not self.http:return
        try:
            for agent in AGENTS:
                if agent in self.registered:continue
                label=agent.split(".")[1].replace("-"," ").title()
                r=self.http.post("/v1/agents",json=dict(agent_id=agent,module_id="agriculture",display_name=label,role=label))
                if r.status_code!=200 or r.json().get("registered") is not True or r.json().get("agent_id")!=agent: raise ValueError(f"Registration returned HTTP {r.status_code}.")
                self.registered.add(agent)
            self.ready=True;self.problem=""
        except (httpx.HTTPError,ValueError) as e:self.ready=False;self.problem=str(e)

    def enabled(self,name,direction):
        return self.mode=="mock" or (self.ready and f"{direction}:{name}" in self.allowed)

    def envelope(self,scope,corr,scenario,name,kind,payload,**extras):
        if kind=="agent_activity":src=extras.pop("agent");dst="platform";rid=None
        else:
            rid,src,dst=LINKS[name]
            if kind in ("task_ack","task_status"):src,dst=dst,src
        m=dict(schema_version="3.0",message_id=uid(),correlation_id=corr,message_type=kind,source_module=src.split(".")[0],source_agent_id=src,target_module=dst.split(".")[0],timestamp=self.clock().isoformat(),simulated=True,scenario_id=scenario,payload=payload,**extras)
        if kind=="event":m["event_type"]=name
        if rid:m["relationship_id"]=rid
        return m

    def record(self,m,scope,incoming=False):
        validate(m,self.clock())
        body=dump(m);old=self.db.execute("SELECT body FROM messages WHERE id=?",(m["message_id"],)).fetchone()
        if old:
            if body!=old[0]:raise Problem("Message ID already has different content.",409,"CONFLICT",m["message_id"])
            return False
        name=contract(m);kind=m["message_type"]
        if incoming and m["target_module"]!="agriculture": raise Problem("Message outside agriculture scope.",403,"FORBIDDEN")
        if not incoming and m["source_module"]!="agriculture":raise Problem("Unauthorized sender.",403,"FORBIDDEN")
        enabled=self.enabled(name,"in" if incoming else "out")
        if incoming and not enabled:raise Problem("Incoming contract is disabled.",403,"FORBIDDEN")
        delivery=("received" if incoming else "stored" if self.mode=="mock" else "queued") if enabled else "SERVICE_UNAVAILABLE"
        if kind=="task_request":
            if self.db.execute("SELECT 1 FROM tasks WHERE id=?",(m["task_id"],)).fetchone():raise Problem("Task ID already used.",409,"CONFLICT")
            deadline=self.clock()+timedelta(seconds=30 if m.get("priority") in ("P1","P2") else 120)
            self.db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?)",(m["task_id"],m["correlation_id"],name,scope,body,"requested" if enabled else "unavailable",None,deadline.isoformat()))
        elif kind in ("task_ack","task_status"):
            row=self.db.execute("SELECT * FROM tasks WHERE id=?",(m["task_id"],)).fetchone()
            if not row:raise Problem("Unsolicited task response.",409,"CONFLICT")
            req=json.loads(row["request"]); state=row["state"]; new=m["status"]
            if any(m.get(k)!=req.get(k) for k in ("correlation_id","incident_id","relationship_id","scenario_id")) or row["name"]!=name:raise Problem("Reply does not match request.",409,"CONFLICT")
            if (kind=="task_ack" and state not in ("requested","timeout")) or (kind=="task_status" and state not in ("accepted","in_progress","waiting")):raise Problem("Conflicting or terminal task transition.",409,"CONFLICT")
            if new=="completed":
                p=m["payload"];q=req["payload"]
                if any(p[k]!=q[k] for k in ("zone_id","pickup_id") if k in p and k in q):raise Problem("Result asset mismatch.",409,"CONFLICT")
                if name==PICKUP and (p["accepted_weight_kg"]>q["weight_kg"] or instant(p["pickup_window_start"])<instant(q["window_start"]) or instant(p["pickup_window_end"])>instant(q["window_end"])):raise Problem("Pickup exceeds approved request.",409,"CONFLICT")
                if name==ROUTE:
                    coords=p["geometry"]["coordinates"]
                    for point,xy in ((q["origin"],coords[0]),(q["destination"],coords[-1])):
                        if max(abs(xy[0]-point["lon"]),abs(xy[1]-point["lat"]))>0.001:raise Problem("Route endpoints differ from request.",409,"CONFLICT")
            self.db.execute("UPDATE tasks SET state=?,result=? WHERE id=?",(new,body,m["task_id"]))
        self.db.execute("INSERT INTO messages(id,corr,scope,body,delivery) VALUES(?,?,?,?,?)",(m["message_id"],m["correlation_id"],scope,body,delivery))
        return True

    def send(self,scope,m):
        self.record(m,scope);return m

    def flush(self):
        if not self.http or not self.ready:return
        now=self.clock()
        for row in self.db.execute("SELECT * FROM messages WHERE delivery='queued' ORDER BY rowid").fetchall():
            if row["due"] and instant(row["due"])>now:continue
            count=row["attempt"];state="stored";due=None
            try:
                r=self.http.post("/v1/events",content=row["body"].encode(),headers={"Content-Type":"application/json"})
                if r.status_code!=202 or r.json().get("accepted") is not True or r.json().get("message_id")!=row["id"]:
                    if r.status_code in (408,429,500,502,503,504):raise httpx.TransportError(str(r.status_code))
                    state=f"Hub error {r.status_code}"
            except (httpx.TransportError,ValueError):
                state="queued" if count<3 else "delivery failed"
                if count<3:due=(now+timedelta(seconds=(2,10,30)[count])).isoformat()
            self.db.execute("UPDATE messages SET delivery=?,attempt=?,due=? WHERE id=?",(state,count+1,due,row["id"]))
            if state.startswith("Hub error") or state=="delivery failed":self.problem=state

    def poll(self,consume):
        if not self.http or not self.ready:return
        row=self.db.execute("SELECT value FROM meta WHERE key='cursor'").fetchone()
        r=self.http.get("/v1/events?since="+quote(row[0] if row else "0",safe=""))
        if r.status_code!=200:raise Problem(f"Hub poll returned HTTP {r.status_code}.",503,"SERVICE_UNAVAILABLE")
        body=r.json()
        if not isinstance(body.get("items"),list) or not isinstance(body.get("next_cursor"),str):raise Problem("Invalid Hub cursor response.")
        for m in body["items"]:consume(m)
        self.db.execute("INSERT OR REPLACE INTO meta VALUES('cursor',?)",(body["next_cursor"],))

    def timeouts(self):
        for row in self.db.execute("SELECT id,deadline FROM tasks WHERE state='requested'").fetchall():
            if instant(row["deadline"])<=self.clock():self.db.execute("UPDATE tasks SET state='timeout' WHERE id=?",(row["id"],))

    def trace(self,corr):
        return [dict(envelope=json.loads(r["body"]),delivery=r["delivery"]) for r in self.db.execute("SELECT * FROM messages WHERE corr=? ORDER BY rowid",(corr,))]

