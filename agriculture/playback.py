"""Local reviewer inputs. These records are never sent as V3 envelopes."""
from datetime import timedelta
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .agents import Reading
from .wire import Time, Num, instant

class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

class PlaybackReading(Reading):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

class Water(Strict):
    fixture_id: Literal["FIX-WATER-01"]
    zone_id: Literal["ZONE-DEMO-01"]
    quality_state: Literal["safe", "unsafe", "unknown"]
    available_m3: Num | None
    observed_at: Time
    window_start: Time
    window_end: Time
    valid_until: Time

class Power(Strict):
    fixture_id: Literal["FIX-POWER-04"]
    facility_id: Literal["FAC-DEMO-04"]
    asset_id: Literal["FARM-PUMP-01"]
    supply_state: Literal["available", "limited", "unavailable", "unknown"]
    backup_state: Literal["available", "unavailable", "unknown"]
    available_kw: Num | None
    observed_at: Time
    valid_until: Time
    capacity_kw: Num | None

class IrrigationPlayback(Strict):
    schema_version: Literal["1"]
    scenario_id: Literal["SCN-irrigation"]
    simulation_time: Time
    farm_id: Literal["FARM-DEMO-01"]
    reading: PlaybackReading
    water: Water
    power: Power

    @model_validator(mode="after")
    def chronology(self):
        now = instant(self.simulation_time)
        w, p = self.water, self.power
        if instant(w.window_start) >= instant(w.window_end):
            raise ValueError("Water window must end after it starts.")
        if not (instant(w.window_start) <= now and instant(w.window_end) >= now + timedelta(hours=1)):
            raise ValueError("Water window must cover the one-hour irrigation assessment.")
        for label, observed, expires in [
            ("reading", self.reading.observed_at, None),
            ("water", w.observed_at, w.valid_until),
            ("power", p.observed_at, p.valid_until),
        ]:
            if instant(observed) > now + timedelta(minutes=5):
                raise ValueError(f"{label} observation is after simulation time.")
            if expires and instant(observed) > instant(expires):
                raise ValueError(f"{label} observation is after its expiry.")
        return self
