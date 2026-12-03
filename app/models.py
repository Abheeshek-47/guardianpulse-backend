"""Database tables (SQLAlchemy ORM). SQLite for development; the same models work on PostgreSQL."""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.timeutil import utcnow


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    role: Mapped[str] = mapped_column(String(16))  # "wearer" | "caregiver"
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    telegram_chat_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    telegram_link_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Location consent (DPDP Act): when the wearer agreed, and whether sharing is paused right now.
    consent_location_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sharing_paused: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    devices: Mapped[list["Device"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Device(Base):
    """One row per phone. The token is bound to this device; only its SHA-256 hash is stored."""
    __tablename__ = "devices"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    device_name: Mapped[str] = mapped_column(String(80))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    fcm_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(back_populates="devices")


class PairingCode(Base):
    __tablename__ = "pairing_codes"
    id: Mapped[int] = mapped_column(primary_key=True)
    wearer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(8), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class Pairing(Base):
    __tablename__ = "pairings"
    __table_args__ = (UniqueConstraint("wearer_id", "caregiver_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    wearer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    caregiver_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WearerSettings(Base):
    __tablename__ = "wearer_settings"
    wearer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    checkin_seconds: Mapped[int] = mapped_column(Integer, default=30)
    # Motion confidence at or above this is "high": a fall is still reported even if the wearer says okay.
    high_confidence: Mapped[float] = mapped_column(Float, default=0.90)
    location_interval_seconds: Mapped[int] = mapped_column(Integer, default=10)
    sms_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    language: Mapped[str] = mapped_column(String(8), default="en")


class EmergencyContact(Base):
    """Extra contacts who receive an SMS from the wearer's own phone (not app users)."""
    __tablename__ = "emergency_contacts"
    id: Mapped[int] = mapped_column(primary_key=True)
    wearer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(80))
    phone: Mapped[str] = mapped_column(String(32))
    relation: Mapped[str | None] = mapped_column(String(40), nullable=True)


class LocationPoint(Base):
    __tablename__ = "location_points"
    id: Mapped[int] = mapped_column(primary_key=True)
    wearer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    accuracy_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    speed_mps: Mapped[float | None] = mapped_column(Float, nullable=True)
    motion_state: Mapped[str] = mapped_column(String(16), default="unknown")
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class FallEvent(Base):
    __tablename__ = "fall_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    wearer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    confidence: Mapped[float] = mapped_column(Float)
    board_time_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    trigger: Mapped[str] = mapped_column(String(16), default="board")  # board | help_button | test

    response_type: Mapped[str] = mapped_column(String(16))  # voice | tap_ok | tap_help | none
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)

    classification: Mapped[str] = mapped_column(String(16))  # reassuring | concerning | ambiguous | no_reply
    help_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    classifier_source: Mapped[str] = mapped_column(String(16))  # llm | rules | tap | none
    classifier_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    decision: Mapped[str] = mapped_column(String(24))  # STAND_DOWN | NOTIFY | ESCALATE_URGENT
    decision_reason: Mapped[str] = mapped_column(Text)

    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    location_age_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    motion_state: Mapped[str | None] = mapped_column(String(16), nullable=True)

    caregiver_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    message_source: Mapped[str | None] = mapped_column(String(16), nullable=True)  # llm | template
    sms_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    delivery_log: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON list

    acknowledged_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    feedback_label: Mapped[str | None] = mapped_column(String(16), nullable=True)  # real_fall | false_alarm
    feedback_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    feedback_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # wearer: "I'm fine now"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DeviceStatus(Base):
    """Latest health of the wearer's setup, posted by the wearer's phone about once a minute."""
    __tablename__ = "device_status"
    wearer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    band_connected: Mapped[bool] = mapped_column(Boolean, default=False)
    band_last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    phone_battery_pct: Mapped[int | None] = mapped_column(Integer, nullable=True)
    charging: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    app_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
