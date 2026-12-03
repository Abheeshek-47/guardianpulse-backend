"""Request and response bodies (Pydantic). These are what the Flutter app sends and receives."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Role = Literal["wearer", "caregiver"]
ResponseType = Literal["voice", "tap_ok", "tap_help", "none"]
Trigger = Literal["board", "help_button", "test"]


# ---------- users ----------
class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    role: Role
    device_name: str = Field(default="phone", max_length=80)
    phone: str | None = Field(default=None, max_length=32)
    fcm_token: str | None = None


class UserOut(BaseModel):
    id: int
    name: str
    role: Role
    phone: str | None
    telegram_linked: bool
    consent_location_at: datetime | None = None
    sharing_paused: bool = False


class RegisterOut(BaseModel):
    token: str = Field(description="Shown once. Store in secure storage; send as 'Authorization: Bearer <token>'.")
    user: UserOut


class MeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    phone: str | None = Field(default=None, max_length=32)
    fcm_token: str | None = Field(default=None, description="FCM token of THIS device")
    telegram_chat_id: str | None = Field(default=None, max_length=64)
    consent_location: bool | None = Field(default=None, description="true = wearer agreed now; false = consent withdrawn")
    sharing_paused: bool | None = Field(default=None, description="Wearer paused or resumed location sharing")


# ---------- pairing ----------
class PairingCodeOut(BaseModel):
    code: str
    expires_at: datetime


class PairJoinIn(BaseModel):
    code: str = Field(min_length=4, max_length=8)


class PairedUser(BaseModel):
    id: int
    name: str
    role: Role
    phone: str | None


# ---------- location ----------
class LocationIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0)
    speed_mps: float | None = Field(default=None, ge=0, description="Phone GPS speed if available")
    recorded_at: datetime | None = Field(default=None, description="Defaults to server time")


class LocationOut(BaseModel):
    lat: float
    lng: float
    accuracy_m: float | None
    speed_mps: float | None
    speed_kmh: float | None
    motion_state: str
    recorded_at: datetime
    age_seconds: float
    maps_link: str


# ---------- fall events ----------
class FallLocation(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float | None = None
    recorded_at: datetime | None = None


class FallEventIn(BaseModel):
    confidence: float | None = Field(default=None, ge=0, le=1,
                                     description="From the board, e.g. 'FALL conf=0.830' -> 0.83. Required when trigger is 'board'.")
    trigger: Trigger = Field(default="board", description="board (band detected a fall) | help_button | test")
    detected_at: datetime | None = Field(default=None, description="When the phone got the BLE FALL message")
    board_time_s: float | None = Field(default=None, description="'t=12.34' from the board, optional")
    response_type: ResponseType = Field(description="voice | tap_ok | tap_help | none (no reply in 30 s)")
    transcript: str | None = Field(default=None, max_length=1000)
    location: FallLocation | None = Field(default=None, description="Omit to use the last posted location")

    @field_validator("transcript")
    @classmethod
    def strip(cls, v):
        return v.strip() if isinstance(v, str) else v

    @model_validator(mode="after")
    def board_needs_confidence(self):
        if self.trigger == "board" and self.confidence is None:
            raise ValueError("confidence is required when trigger is 'board'")
        return self


class SmsPlan(BaseModel):
    send: bool
    text: str | None
    recipients: list[dict]


class FallEventOut(BaseModel):
    event_id: int
    trigger: str = "board"
    decision: Literal["STAND_DOWN", "NOTIFY", "ESCALATE_URGENT"]
    decision_reason: str
    classification: str
    help_requested: bool
    classifier_source: str
    caregiver_message: str | None
    sms: SmsPlan
    links: dict
    location_age_seconds: float | None
    emergency_numbers: dict
    deliveries: list[dict]


class FeedbackIn(BaseModel):
    label: Literal["real_fall", "false_alarm"]
    note: str | None = Field(default=None, max_length=500)


class EventOut(BaseModel):
    id: int
    wearer_id: int
    detected_at: datetime
    confidence: float
    response_type: str
    transcript: str | None
    classification: str
    help_requested: bool
    classifier_source: str
    decision: str
    decision_reason: str
    lat: float | None
    lng: float | None
    location_age_s: float | None
    motion_state: str | None
    caregiver_message: str | None
    message_source: str | None
    acknowledged_at: datetime | None
    feedback_label: str | None
    feedback_note: str | None
    deliveries: list[dict]
    trigger: str = "board"
    resolved_at: datetime | None = None


# ---------- contacts & settings ----------
class ContactIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    phone: str = Field(pattern=r"^\+?[0-9 \-]{6,20}$", description="Include country code, e.g. +91 98xxxxxxxx")
    relation: str | None = Field(default=None, max_length=40)


class ContactOut(ContactIn):
    id: int


class SettingsIO(BaseModel):
    checkin_seconds: int = Field(default=30, ge=10, le=120)
    high_confidence: float = Field(default=0.90, ge=0.5, le=1.0)
    location_interval_seconds: int = Field(default=10, ge=5, le=300)
    sms_enabled: bool = True
    language: str = Field(default="en", max_length=8)


class SettingsPatch(BaseModel):
    checkin_seconds: int | None = Field(default=None, ge=10, le=120)
    high_confidence: float | None = Field(default=None, ge=0.5, le=1.0)
    location_interval_seconds: int | None = Field(default=None, ge=5, le=300)
    sms_enabled: bool | None = None
    language: str | None = Field(default=None, max_length=8)


# ---------- device status ----------
class DeviceStatusIn(BaseModel):
    band_connected: bool
    band_last_seen: datetime | None = Field(default=None, description="Last time the phone heard from the band")
    phone_battery_pct: int | None = Field(default=None, ge=0, le=100)
    charging: bool | None = None
    app_version: str | None = Field(default=None, max_length=32)


class DeviceStatusOut(DeviceStatusIn):
    updated_at: datetime
    age_seconds: float
