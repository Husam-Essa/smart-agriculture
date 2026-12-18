"""Five deterministic agents. All measurements and coefficients are synthetic."""
from datetime import date, datetime, timedelta
from typing import TypedDict
from pydantic import BaseModel, ConfigDict, Field
from .wire import instant

class Reading(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False)
    moisture: float|None=Field(default=None,ge=0,le=100)
    temperature: float|None=Field(default=None,ge=-30,le=60)
    humidity: float|None=Field(default=None,ge=0,le=100)
    rain: float|None=Field(default=None,ge=0,le=500)
    observed_at: str

class Monitoring(TypedDict):
    valid: bool
    reasons: list[str]
    reading: dict

def monitor(farm:dict, reading:dict, now:datetime)->Monitoring:
    issues=[]
    try:
        data=Reading.model_validate(reading).model_dump()
        missing=[k for k in ("moisture","temperature","humidity","rain") if data[k] is None]
        if missing: issues.append("Missing "+", ".join(missing)+".")
        age=now-instant(data["observed_at"])
        if age>timedelta(hours=24): issues.append("Readings are over 24 hours old.")
        if age<timedelta(minutes=-5): issues.append("Observation is in the future.")
    except ValueError:
        issues.append("Invalid reading value or observation time.")
    if not farm.get("id") or farm.get("crop") not in ("Olives","Apples","Grapes") or farm.get("area",0)<=0: issues.append("Farm or crop profile is incomplete.")
    return dict(valid=not issues,reasons=issues,reading=reading)

def health(farm:dict, sample:Monitoring)->dict:
    if not sample["valid"]: return dict(severity="Unknown",score=None,reliability=0,reasons=sample["reasons"],disease=None,deficit=None)
    r=sample["reading"]; deficit=max(0,farm["target"]-r["moisture"])
    hot=max(0,r["temperature"]-30); wet=r["humidity"]>=82 and r["rain"]>=2
    score=round(min(100,3*deficit+3*hot+18*wet),1)
    reasons=[]
    if deficit: reasons.append(f"Soil moisture is {deficit:g} percentage points below the crop target.")
    if hot: reasons.append("Air temperature exceeds 30 °C.")
    if wet: reasons.append("Wet foliage conditions may increase disease risk. Inspect the crop.")
    return dict(severity="High" if score>=55 else "Moderate" if score>=22 else "Low",score=score,reliability=0.85,reasons=reasons,disease="Elevated" if wet else "Low",deficit=deficit)

def predict(farm:dict, plant:dict, now:datetime)->dict:
    if plant["score"] is None: return dict(kg=None,reason="Fresh, complete readings are needed for a forecast.")
    planted=date.fromisoformat(farm["planted"]); age=(now.date()-planted).days
    if age<0: return dict(kg=None,reason="Crop season has not started.")
    maturity=min(1,age/farm["days"]); baseline=round(farm["baseline"]*farm["area"])
    kg=round(baseline*(0.7+0.3*maturity)*(1-plant["score"]/250))
    start=max(now.replace(hour=7,minute=0,second=0,microsecond=0)+timedelta(days=1),now.replace(hour=7,minute=0,second=0,microsecond=0)+timedelta(days=farm["days"]-age+round(plant["score"]/20)))
    return dict(kg=kg,baseline=baseline,change_kg=kg-baseline,maturity=round(maturity,3),window_start=start.isoformat(),window_end=(start+timedelta(days=4)).isoformat())

def demand(farm:dict, plant:dict, forecast:dict, reading:dict)->dict:
    if plant["score"] is None or forecast["kg"] is None: return dict(need=None,kw=None)
    need=round(max(0,plant["deficit"]-reading["rain"]*0.5)*farm["area"],2)
    return dict(need=need,kw=round(need/3+max(0,reading["temperature"]-32)*0.1,2) if need else 0)

def resources(farm:dict, plant:dict, forecast:dict, reading:dict, water:dict, power:dict, assessment:dict, capacity:dict, now:datetime)->dict:
    req=demand(farm,plant,forecast,reading)
    out=dict(**req,water=None,power=None,state="hold",code="STALE_DATA",quality=water.get("quality_state","unknown"),expiry=None)
    if req["need"] is None: return dict(out,code="INVALID_INPUT",reason="Update the missing or invalid field readings.")
    def fresh(x): return bool(x.get("valid_until") and instant(x["valid_until"])>now)
    def covers(x): return x.get("window_start") and instant(x["window_start"])<=now and instant(x["window_end"])>=now+timedelta(hours=1)
    if not water or not assessment: return dict(out,reason="Water evidence is missing. Refresh the allocation and assessment.")
    for w in [water,assessment]:
        if w.get("quality_state")!="safe": return dict(out,code="QUALITY_HOLD",reason="Water quality is "+w.get("quality_state","unknown")+". Wait for fresh safe water evidence.")
        if w.get("valid_until") and not fresh(w):
            return dict(out,reason="Water allocation expired at "+instant(w["valid_until"]).strftime("%H:%M")+"; simulation time is "+now.strftime("%H:%M")+". Refresh water evidence.")
        if w.get("available_m3") is None or w.get("zone_id")!=farm["zone"] or not covers(w): return dict(out,reason="Water allocation is unknown or outside the requested window.")
    m3=min(w["available_m3"] for w in (water,assessment));out.update(water=m3,recommended_m3=min(m3,req["need"]))
    expires=[w[key] for w in (water,assessment) for key in ("valid_until","window_end")]
    out.update(state="water_only",code="INSUFFICIENT_CAPACITY",expiry=min(expires,key=instant))
    valid_power=(fresh(power) and fresh(capacity) and power.get("facility_id")==farm["facility"] and power.get("asset_id",farm["asset"])==farm["asset"] and power.get("supply_state") in ("limited","available") and power.get("available_kw") is not None and capacity.get("available_kw") is not None)
    if not valid_power: return dict(out,reason="Power evidence is missing or expired. Refresh capacity before approving.")
    kw=min(power["available_kw"],capacity["available_kw"]);out.update(power=kw,expiry=min(expires+[power["valid_until"],capacity["valid_until"]],key=instant))
    if capacity["capacity_state"]!="available" or kw<req["kw"]: return dict(out,reason="Available pump power is below the required capacity.")
    reason=f"The crop needs {req['need']:g} m³. The current water allocation covers {m3:g} m³." if req["need"] else "Moisture is adequate. Check the field again at the next reading."
    return dict(out,state="recommended",code="OK",reason=reason)

def distribute(farm:dict, forecast:dict, resource:dict, route:dict, road_version:int, now:datetime, residue:dict)->dict:
    good=bool(forecast.get("kg") is not None and route.get("geometry") and instant(route["valid_until"])>now and route["road_state_version"]>=road_version)
    return dict(route=route if good else None,route_reason="Market route ready for farmer review." if good else route.get("reason_code") or ("Route expired or superseded." if route.get("geometry") else "Awaiting a valid route and forecast."),
                collection_kg=forecast.get("kg"),window_start=forecast.get("window_start"),window_end=forecast.get("window_end"),
                irrigation_state=resource["state"],collection_note="Inspect moisture before collection." if resource["state"]!="recommended" or resource.get("recommended_m3",0)<(resource.get("need") or 0) else "Collect during the forecast window.",
                residue_kg=residue["weight"] if forecast.get("kg") is not None else None,material=residue["material"])

