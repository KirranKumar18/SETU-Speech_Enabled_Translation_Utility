import os
from datetime import datetime
from typing import Optional, List, Dict, Any
from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, ForeignKey, Index, text
from sqlalchemy.orm import declarative_base, sessionmaker, relationship
from app.config import settings

Base = declarative_base()

class AnnouncementRecord(Base):
    __tablename__ = "announcements"

    id = Column(Integer, primary_key=True, autoincrement=True)
    station_code = Column(String(20), nullable=False, index=True)
    platform_number = Column(String(20), nullable=False, index=True)
    original_transcript = Column(Text, nullable=False)
    source_language = Column(String(10), default="en")
    is_alert = Column(Integer, default=0)
    alert_priority = Column(String(20), default="NORMAL")
    created_at = Column(DateTime, default=datetime.utcnow)

    cached_audios = relationship("CachedAudioRecord", back_populates="announcement", cascade="all, delete-orphan")

class CachedAudioRecord(Base):
    __tablename__ = "cached_audio"

    id = Column(Integer, primary_key=True, autoincrement=True)
    announcement_id = Column(Integer, ForeignKey("announcements.id"), nullable=False)
    station_code = Column(String(20), nullable=False, index=True)
    platform_number = Column(String(20), nullable=False, index=True)
    language_code = Column(String(10), nullable=False, index=True)
    translated_text = Column(Text, nullable=False)
    audio_file_path = Column(String(255), nullable=False)
    synthesis_engine = Column(String(50), default="gTTS")
    created_at = Column(DateTime, default=datetime.utcnow)

    announcement = relationship("AnnouncementRecord", back_populates="cached_audios")

# Compound index for super-fast lookup by (station, platform, language)
Index("idx_station_platform_lang", CachedAudioRecord.station_code, CachedAudioRecord.platform_number, CachedAudioRecord.language_code)


class ExotelCallLog(Base):
    __tablename__ = "exotel_call_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    call_sid = Column(String(64), nullable=False, index=True)
    caller_number = Column(String(32), default="")
    exophone = Column(String(32), default="")
    digits_pressed = Column(String(16), default="")
    language_code = Column(String(10), default="")
    station_code = Column(String(20), default="101")
    platform_number = Column(String(20), default="1")
    announcement_id = Column(Integer, nullable=True)
    audio_url = Column(String(512), default="")
    feedback = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)

# Create database engine
engine = create_engine(
    f"sqlite:///{settings.CACHE_DB_PATH}",
    connect_args={"check_same_thread": False}
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def init_db():
    """Initialize SQLite database tables and apply lightweight migrations if needed."""
    Base.metadata.create_all(bind=engine)
    # Check if is_alert / alert_priority columns exist in existing table
    with engine.connect() as conn:
        try:
            conn.execute(text("ALTER TABLE announcements ADD COLUMN is_alert INTEGER DEFAULT 0"))
            conn.commit()
        except Exception:
            pass
        try:
            conn.execute(text("ALTER TABLE announcements ADD COLUMN alert_priority VARCHAR(20) DEFAULT 'NORMAL'"))
            conn.commit()
        except Exception:
            pass

def save_announcement(
    station_code: str,
    platform_number: str,
    original_transcript: str,
    source_language: str = "en",
    is_alert: bool = False,
    alert_priority: str = "NORMAL"
) -> AnnouncementRecord:
    """Create or update an announcement entry."""
    db = SessionLocal()
    try:
        # Standardize station and platform identifiers
        st_code = station_code.strip().upper()
        p_num = platform_number.strip().upper()

        announcement = AnnouncementRecord(
            station_code=st_code,
            platform_number=p_num,
            original_transcript=original_transcript,
            source_language=source_language,
            is_alert=1 if is_alert else 0,
            alert_priority=alert_priority.upper() if alert_priority else "NORMAL"
        )
        db.add(announcement)
        db.commit()
        db.refresh(announcement)
        return announcement
    finally:
        db.close()

def save_cached_audio(
    announcement_id: int,
    station_code: str,
    platform_number: str,
    language_code: str,
    translated_text: str,
    audio_file_path: str,
    synthesis_engine: str = "gTTS"
) -> CachedAudioRecord:
    """Save synthesized translated audio entry into SQLite cache."""
    db = SessionLocal()
    try:
        st_code = station_code.strip().upper()
        p_num = platform_number.strip().upper()
        lang_code = language_code.strip().lower()

        # Remove existing cached entry for this station + platform + language if any
        existing = db.query(CachedAudioRecord).filter(
            CachedAudioRecord.station_code == st_code,
            CachedAudioRecord.platform_number == p_num,
            CachedAudioRecord.language_code == lang_code
        ).first()

        if existing:
            db.delete(existing)

        record = CachedAudioRecord(
            announcement_id=announcement_id,
            station_code=st_code,
            platform_number=p_num,
            language_code=lang_code,
            translated_text=translated_text,
            audio_file_path=audio_file_path,
            synthesis_engine=synthesis_engine
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return record
    finally:
        db.close()


def save_cached_audios_batch(
    announcement_id: int,
    station_code: str,
    platform_number: str,
    entries: List[Dict[str, str]],
) -> List[CachedAudioRecord]:
    """Save multiple translated audio cache entries for an announcement in a single SQLite commit."""
    if not entries:
        return []

    db = SessionLocal()
    try:
        st_code = station_code.strip().upper()
        p_num = platform_number.strip().upper()
        lang_codes = [entry["language_code"].strip().lower() for entry in entries]

        db.query(CachedAudioRecord).filter(
            CachedAudioRecord.station_code == st_code,
            CachedAudioRecord.platform_number == p_num,
            CachedAudioRecord.language_code.in_(lang_codes),
        ).delete(synchronize_session=False)

        records = [
            CachedAudioRecord(
                announcement_id=announcement_id,
                station_code=st_code,
                platform_number=p_num,
                language_code=entry["language_code"].strip().lower(),
                translated_text=entry["translated_text"],
                audio_file_path=entry["audio_file_path"],
                synthesis_engine=entry.get("synthesis_engine", "gTTS"),
            )
            for entry in entries
        ]
        db.add_all(records)
        db.commit()
        return records
    finally:
        db.close()

def get_cached_audio(station_code: str, platform_number: str, language_code: str) -> Optional[Dict[str, Any]]:
    """Retrieve cached audio metadata for a given station, platform, and language."""
    db = SessionLocal()
    try:
        st_code = station_code.strip().upper()
        p_num = platform_number.strip().upper()
        lang_code = language_code.strip().lower()

        record = db.query(CachedAudioRecord).filter(
            CachedAudioRecord.station_code == st_code,
            CachedAudioRecord.platform_number == p_num,
            CachedAudioRecord.language_code == lang_code
        ).order_by(CachedAudioRecord.created_at.desc()).first()

        if record:
            return {
                "id": record.id,
                "announcement_id": record.announcement_id,
                "station_code": record.station_code,
                "platform_number": record.platform_number,
                "language_code": record.language_code,
                "translated_text": record.translated_text,
                "audio_file_path": record.audio_file_path,
                "synthesis_engine": record.synthesis_engine,
                "created_at": record.created_at.isoformat()
            }
        return None
    finally:
        db.close()

def get_latest_announcement(station_code: Optional[str] = None, platform_number: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Retrieve the latest announcement for a station/platform or overall latest."""
    db = SessionLocal()
    try:
        query = db.query(AnnouncementRecord)
        if station_code:
            query = query.filter(AnnouncementRecord.station_code == station_code.strip().upper())
        if platform_number:
            query = query.filter(AnnouncementRecord.platform_number == platform_number.strip().upper())
        
        announcement = query.order_by(AnnouncementRecord.created_at.desc()).first()
        if announcement:
            return {
                "id": announcement.id,
                "station_code": announcement.station_code,
                "platform_number": announcement.platform_number,
                "original_transcript": announcement.original_transcript,
                "source_language": announcement.source_language,
                "is_alert": bool(getattr(announcement, "is_alert", 0)),
                "alert_priority": getattr(announcement, "alert_priority", "NORMAL"),
                "created_at": announcement.created_at.isoformat()
            }
        return None
    finally:
        db.close()

def find_announcement_by_transcript(station_code: str, transcript: str) -> Optional[Dict[str, Any]]:
    """Find the most recent announcement with matching transcript text for a station.
    
    Returns the announcement dict with full cached_translations if found,
    enabling the RTA sync endpoint to skip duplicate translate/TTS work.
    """
    db = SessionLocal()
    try:
        st_code = station_code.strip().upper()
        normalized = transcript.strip()

        announcement = db.query(AnnouncementRecord).filter(
            AnnouncementRecord.station_code == st_code,
            AnnouncementRecord.original_transcript == normalized
        ).order_by(AnnouncementRecord.created_at.desc()).first()

        if not announcement:
            return None

        # Gather cached translations
        translations = []
        for cache in announcement.cached_audios:
            translations.append({
                "language_code": cache.language_code,
                "translated_text": cache.translated_text,
                "audio_file_path": cache.audio_file_path,
                "audio_url": f"{settings.BASE_URL}/static/{cache.audio_file_path}",
                "synthesis_engine": cache.synthesis_engine,
                "created_at": cache.created_at.isoformat()
            })

        return {
            "id": announcement.id,
            "station_code": announcement.station_code,
            "platform_number": announcement.platform_number,
            "original_transcript": announcement.original_transcript,
            "source_language": announcement.source_language,
            "is_alert": bool(getattr(announcement, "is_alert", 0)),
            "alert_priority": getattr(announcement, "alert_priority", "NORMAL"),
            "created_at": announcement.created_at.isoformat(),
            "cached_translations": translations
        }
    finally:
        db.close()


def find_any_cached_translations_by_transcript(
    transcript: str, source_language: str = "en"
) -> Optional[List[Dict[str, str]]]:
    """
    Find cached translations for an identical transcript across any station so
    duplicate announcements skip all external translation and TTS API calls.
    """
    db = SessionLocal()
    try:
        normalized = transcript.strip()
        src_lang = (source_language or "en").strip().lower()
        announcement = (
            db.query(AnnouncementRecord)
            .filter(
                AnnouncementRecord.original_transcript == normalized,
                AnnouncementRecord.source_language == src_lang,
            )
            .order_by(AnnouncementRecord.created_at.desc())
            .first()
        )
        if not announcement or not announcement.cached_audios:
            return None

        reusable: List[Dict[str, str]] = []
        for cache in announcement.cached_audios:
            rel_clean = cache.audio_file_path.lstrip("/")
            if rel_clean.startswith("audio/"):
                audio_abs = settings.AUDIO_DIR / rel_clean[len("audio/"):]
                if not audio_abs.exists():
                    audio_abs = settings.STATIC_DIR / rel_clean
            else:
                audio_abs = settings.STATIC_DIR / rel_clean
            if not audio_abs.exists() or audio_abs.stat().st_size == 0:
                return None
            reusable.append({
                "language_code": cache.language_code,
                "translated_text": cache.translated_text,
                "audio_file_path": cache.audio_file_path,
                "synthesis_engine": cache.synthesis_engine,
            })
        return reusable
    finally:
        db.close()

def list_all_announcements() -> List[Dict[str, Any]]:
    """List all stored station announcements along with available cached translations."""
    db = SessionLocal()
    try:
        announcements = db.query(AnnouncementRecord).order_by(AnnouncementRecord.created_at.desc()).all()
        result = []
        for ann in announcements:
            translations = []
            for cache in ann.cached_audios:
                translations.append({
                    "language_code": cache.language_code,
                    "translated_text": cache.translated_text,
                    "audio_file_path": cache.audio_file_path,
                    "synthesis_engine": cache.synthesis_engine,
                    "created_at": cache.created_at.isoformat()
                })
            result.append({
                "id": ann.id,
                "station_code": ann.station_code,
                "platform_number": ann.platform_number,
                "original_transcript": ann.original_transcript,
                "source_language": ann.source_language,
                "is_alert": bool(getattr(ann, "is_alert", 0)),
                "alert_priority": getattr(ann, "alert_priority", "NORMAL"),
                "created_at": ann.created_at.isoformat(),
                "cached_translations": translations
            })
        return result
    finally:
        db.close()


def _serialize_exotel_log(record: ExotelCallLog) -> Dict[str, Any]:
    """Serialize an ExotelCallLog ORM instance into a dictionary."""
    return {
        "id": record.id,
        "call_sid": record.call_sid,
        "caller_number": record.caller_number,
        "exophone": record.exophone,
        "digits_pressed": record.digits_pressed,
        "language_code": record.language_code,
        "station_code": record.station_code,
        "platform_number": record.platform_number,
        "announcement_id": record.announcement_id,
        "audio_url": record.audio_url,
        "feedback": record.feedback,
        "created_at": record.created_at.isoformat(),
    }


def log_exotel_event(
    call_sid: str,
    caller_number: str = "",
    exophone: str = "",
    digits_pressed: str = "",
    language_code: str = "",
    station_code: str = "101",
    platform_number: str = "1",
    announcement_id: Optional[int] = None,
    audio_url: str = "",
    feedback: str = "",
) -> Dict[str, Any]:
    """Persist an Exotel IVR call event, DTMF key selection, or caller feedback."""
    db = SessionLocal()
    try:
        record = ExotelCallLog(
            call_sid=(call_sid or "unknown").strip(),
            caller_number=(caller_number or "").strip(),
            exophone=(exophone or "").strip(),
            digits_pressed=(digits_pressed or "").strip(),
            language_code=(language_code or "").strip().lower(),
            station_code=(station_code or "101").strip().upper(),
            platform_number=(platform_number or "1").strip().upper(),
            announcement_id=announcement_id,
            audio_url=(audio_url or "").strip(),
            feedback=(feedback or "").strip(),
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return _serialize_exotel_log(record)
    finally:
        db.close()


def get_exotel_call_log(call_sid: str) -> Optional[Dict[str, Any]]:
    """Retrieve the most recent Exotel call log entry for a given CallSid."""
    db = SessionLocal()
    try:
        record = (
            db.query(ExotelCallLog)
            .filter(ExotelCallLog.call_sid == (call_sid or "").strip())
            .order_by(ExotelCallLog.id.desc())
            .first()
        )
        return _serialize_exotel_log(record) if record else None
    finally:
        db.close()


def list_exotel_logs(limit: int = 50) -> List[Dict[str, Any]]:
    """Return recent Exotel call logs ordered newest first."""
    db = SessionLocal()
    try:
        records = (
            db.query(ExotelCallLog)
            .order_by(ExotelCallLog.id.desc())
            .limit(max(1, min(limit, 500)))
            .all()
        )
        return [_serialize_exotel_log(r) for r in records]
    finally:
        db.close()
