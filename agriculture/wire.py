"""Integration Pack 3.0. Payload schemas also drive the downloadable contract catalog."""
import math
from datetime import datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, AfterValidator, StringConstraints, ValidationError, create_model

AGENTS = ["agriculture." + s for s in ("crop-monitoring", "plant-health", "yield-prediction", "resource-planning", "harvest-distribution")]
A1, A2, A3, A4, A5 = AGENTS
W3, E1, E5 = "water.distribution-load", "energy.energy-monitoring", "energy.energy-optimization"
T2, T5 = "transportation.road-status", "transportation.transportation-coordination"
ED1, B5 = "education.city-data", "waste.coordination"
WATER, POWER, CAP, ASSESS = "water.irrigation.availability", "energy.supply.status", "energy.capacity.assess", "water.irrigation.assess"
ROUTE, CLOSE, OPEN = "transportation.route.plan", "transportation.road.closed", "transportation.road.reopened"
FORECAST, PICKUP, DECISION = "agriculture.harvest.summary", "waste.residue.pickup", "agriculture.irrigation.recommended"
LINKS = {
    ROUTE: ("R07", A5, T5), CLOSE: ("R07", T2, A5), OPEN: ("R07", T2, A5),
    WATER: ("R22", W3, A4), ASSESS: ("R22", A4, W3), POWER: ("R18", E1, A4),
    CAP: ("R18", A4, E5), FORECAST: ("R25", A3, ED1), PICKUP: ("R28", A5, B5),
    DECISION: (None, A4, "platform")
}
class Problem(Exception):
    def __init__(self, message, status=400, code="INVALID_MESSAGE", message_id=None):
        self.message, self.status, self.code, self.message_id = message, status, code, message_id
        super().__init__(message)

def uid(): return str(uuid4())

def instant(value: str) -> datetime:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.utcoffset() is None: raise ValueError
        return dt
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Time requires an ISO date, time and explicit offset.")

def valid_time(s):
    instant(s)
    return s

def uuid4_string(s):
    if UUID(s).version != 4 or str(UUID(s)) != s.lower(): raise ValueError("Expected a UUID v4.")
    return s

S = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Time = Annotated[str, AfterValidator(valid_time)]
Id = Annotated[str, AfterValidator(uuid4_string)]
Num = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Int = Annotated[int, Field(ge=0)]
Quality = Literal["safe","unknown","unsafe"]
Reason = Literal["INVALID_INPUT","NO_ROUTE","STALE_DATA","SERVICE_UNAVAILABLE","CONFLICT","APPROVAL_REQUIRED","REJECTED","TIMEOUT","INSUFFICIENT_CAPACITY"]
class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

class Point(Strict):
    lat: Annotated[float, Field(ge=-90, le=90)]
    lon: Annotated[float, Field(ge=-180, le=180)]

class Stop(Point):
    stop_id: S

def check_coords(coords):
    for pair in coords:
        if len(pair)!=2 or abs(pair[0])>180 or abs(pair[1])>90: raise ValueError("Invalid WGS84 coordinates.")
    return coords

class LineString(Strict):
    type: Literal["LineString"]
    coordinates: Annotated[list[list[float]], Field(min_length=2), AfterValidator(check_coords)]

class Envelope(Strict):
    schema_version: Literal["3.0"]
    message_id: Id
    correlation_id: Id
    message_type: Literal["agent_activity","event","task_request","task_ack","task_status"]
    source_agent_id: S
    source_module: S
    target_module: S
    timestamp: Time
    simulated: Literal[True]
    scenario_id: Annotated[str, StringConstraints(pattern=r"^SCN-[a-zA-Z0-9-]+$")]
    payload: dict
    relationship_id: S | None = None
    event_type: S | None = None
    task_id: Id | None = None
    status: S | None = None
    priority: Literal["P1","P2","P3","P4"] | None = None
    location: Point | None = None
    incident_id: Annotated[str, StringConstraints(pattern=r"^INC-\d{8}-\d{4}$")] | None = None

def schema(name, required, optional=None):
    fields={k:(v,...) for k,v in required.items()}
    fields.update({k:(v,None) for k,v in (optional or {}).items()})
    return create_model(name,__base__=Strict,**fields)

window = dict(window_start=Time,window_end=Time)
allocation = dict(zone_id=S,available_m3=Num|None,quality_state=Quality,valid_until=Time,**window)
road = dict(segment_id=S,effective_from=Time,road_state_version=Int,approval_ref=S)
road_opt=dict(geometry=LineString,evidence_ref=S)
EVENTS = {
    WATER: schema("WaterAllocation",dict(**allocation,observed_at=Time)),
    POWER: schema("EnergySupply",dict(facility_id=S,supply_state=Literal["available","limited","unavailable","unknown"],backup_state=Literal["available","unavailable","unknown"],available_kw=Num|None,observed_at=Time,valid_until=Time,source_ref=S),dict(asset_id=S)),
    CLOSE: schema("RoadClosure",dict(**road,effective_until=Time),road_opt),
    OPEN: schema("RoadReopening",road,road_opt),
    FORECAST: schema("ZoneForecast",dict(dataset_id=S,zone_id=S,harvest_kg=Num,source_ref=S,data_kind=Literal["forecast"],**window)),
    DECISION: schema("IrrigationRecommendation",dict(farm_id=S,zone_id=S,decision_state=Literal["recommended","hold","water_only"],reason_code=S,input_refs=list[S],**window),dict(recommended_m3=Num))
}
def task_schema(name, contract, fields, optional=None):
    return schema(name,dict(task_type=Literal[contract],**fields),optional)

REQUESTS={
    ROUTE:task_schema("DeliveryRequest",ROUTE,dict(origin=Point,destination=Point,mode=Literal["delivery"],purpose=S),dict(stops=list[Stop],avoid_segment_ids=list[S],vehicle_capacity_kg=Num)),
    ASSESS:task_schema("WaterRequest",ASSESS,dict(zone_id=S,required_m3=Num,**window)),
    CAP:task_schema("CapacityRequest",CAP,dict(facility_id=S,asset_id=S,required_kw=Num,**window)),
    PICKUP:task_schema("PickupRequest",PICKUP,dict(pickup_id=S,material=Literal["organic"],weight_kg=Num,pickup_point=Point,**window))
}
RESULTS={
    ROUTE:task_schema("DeliveryResult",ROUTE,dict(route_id=S,geometry=LineString,eta_s=Int,road_state_version=Int,valid_until=Time),dict(ordered_stop_ids=list[S])),
    ASSESS:task_schema("WaterResult",ASSESS,dict(**allocation,source_ref=S)),
    CAP:task_schema("CapacityResult",CAP,dict(capacity_state=Literal["available","insufficient","unknown"],available_kw=Num|None,valid_until=Time,source_ref=S)),
    PICKUP:task_schema("PickupResult",PICKUP,dict(pickup_id=S,accepted_weight_kg=Num,pickup_window_start=Time,pickup_window_end=Time))
}
Activity=schema("Activity",dict(action=S,summary=S),dict(counterpart_agent_id=S,related_message_id=Id,task_id=Id))
Progress=schema("TaskProgress",dict(task_type=S))
Failure=schema("TaskFailure",dict(task_type=S,reason_code=Reason))

def contract(m): return m.get("event_type") or m["payload"].get("task_type") or "agent_activity"

def validate(m:dict, now:datetime):
    try:
        Envelope.model_validate(m)
        if any(v is None for v in m.values()) or m["simulated"] is not True: raise ValueError("Omit unused envelope fields.")
        kind=m["message_type"]; name=contract(m); p=m["payload"]; status=m.get("status")
        if (kind=="event") != ("event_type" in m) or kind.startswith("task_") != ("task_id" in m): raise ValueError("Unexpected or missing type discriminator.")
        if (kind in ("task_ack","task_status","agent_activity")) != ("status" in m): raise ValueError("Invalid status field.")
        if "priority" in m and not kind.startswith("task_") and "incident_id" not in m: raise ValueError("Unexpected priority.")
        if kind=="agent_activity":
            if m["source_agent_id"] not in AGENTS or m["target_module"]!="platform" or "relationship_id" in m: raise ValueError("Invalid activity endpoints.")
            if status not in ("idle","active","processing","waiting","sending","completed","error","offline"): raise ValueError("Invalid activity status.")
            model=Activity
        else:
            if name not in LINKS: raise ValueError("Unknown contract.")
            rid,src,dst=LINKS[name]
            if kind in ("task_ack","task_status"): src,dst=dst,src
            if (src,dst.split(".")[0],rid)!=(m["source_agent_id"],m["target_module"],m.get("relationship_id")): raise Problem("Contract direction is forbidden.",403,"FORBIDDEN")
            if kind=="event": model=EVENTS[name]
            elif name not in REQUESTS: raise ValueError("Expected an event.")
            elif kind=="task_request": model=REQUESTS[name]
            else:
                allowed=("accepted","rejected") if kind=="task_ack" else ("in_progress","waiting","completed","failed","cancelled")
                if status not in allowed: raise ValueError("Invalid task transition.")
                model=RESULTS[name] if status=="completed" else Failure if status in ("failed","rejected","cancelled") else Progress
        if m["source_module"]!=m["source_agent_id"].split(".")[0]: raise Problem("Invalid source module.",403,"FORBIDDEN")
        model.model_validate(p)
        if ("incident_id" in m or name in (CLOSE,OPEN)) and kind=="event" and "location" not in m: raise ValueError("Geographic events require location.")
        for a,b in [("window_start","window_end"),("pickup_window_start","pickup_window_end"),("effective_from","effective_until")]:
            if a in p and b in p and instant(p[a])>=instant(p[b]): raise ValueError("Window must end after it starts.")
        if "observed_at" in p and instant(p["observed_at"])>instant(p["valid_until"]): raise ValueError("Observation after expiry.")
        for t in [m["timestamp"],p.get("observed_at")]:
            if t and instant(t)>now+timedelta(minutes=5): raise ValueError("Timestamp is too far in the future.")
        if name==DECISION and (("recommended_m3" in p)!=(p["decision_state"]!="hold") or (p["decision_state"]=="recommended" and p["reason_code"]!="OK")): raise ValueError("Invalid irrigation decision.")
    except (ValueError,KeyError,TypeError) as exc:
        raise Problem(str(exc),message_id=m.get("message_id")) from exc
    return m

