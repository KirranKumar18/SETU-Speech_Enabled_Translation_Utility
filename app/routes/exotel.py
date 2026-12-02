import logging
from typing import Optional, Dict, Any, Tuple
from urllib.parse import parse_qs

import requests
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.cache.audio_cache import (
    get_cached_audio,
    get_latest_announcement,
    log_exotel_event,
    get_exotel_call_log,
    list_exotel_logs,
)
from app.config import settings
from app.pipeline.exotel_audio import ensure_exotel_wav
from app.pipeline.synthesize import synthesize_speech
from app.pipeline.translate import translate_text

logger = logging.getLogger("setu.routes.exotel")

router = APIRouter(prefix="/api/ivr/exotel", tags=["exotel-ivr"])

WELCOME_PROMPT = (
    "Welcome to SETU Railway Announcement Utility. Please select your language. "
    "For Hindi press 1. "
    "For Tamil press 2. "
    "For Telugu press 3. "
    "For Kannada press 4. "
    "For Marathi press 5. "
    "For Bengali press 6. "
    "For Gujarati press 7. "
    "For Malayalam press 8. "
    "For Punjabi press 9."
)


class ExotelOutboundCallRequest(BaseModel):
    to_number: str
    flow_id: Optional[str] = None
    account_sid: Optional[str] = None
    caller_id: Optional[str] = None
    station: str = "NDLS"
    platform: str = "1"
    custom_field: Optional[str] = None
    record: bool = False
    timeout_seconds: int = 30


def _sanitize_digits(raw_digits: Optional[str]) -> str:
    """Strip whitespace and surrounding quotes that Exotel often attaches to DTMF Digits."""
    if raw_digits is None:
        return ""
    return str(raw_digits).strip().strip('"').strip("'").strip()


def _text_response(content: str, request: Request, status_code: int = 200) -> Response:
    """Return a plain-text response with matching headers for both HEAD and GET/POST."""
    body = "" if request.method == "HEAD" else content
    return Response(
        content=body,
        status_code=status_code,
        media_type="text/plain; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


async def _extract_exotel_params(request: Request) -> Dict[str, str]:
    """Extract Exotel call parameters uniformly from query params, form data, or JSON body."""
    params: Dict[str, Any] = dict(request.query_params)

    if request.method in ("POST", "PUT"):
        content_type = request.headers.get("content-type", "").lower()
        if "application/json" in content_type:
            try:
                body_json = await request.json()
                if isinstance(body_json, dict):
                    params.update(body_json)
            except Exception:
                pass
        else:
            try:
                form_data = await request.form()
                params.update(dict(form_data))
            except Exception:
                pass

    custom_field = str(params.get("CustomField") or params.get("custom_field") or "")
    station = params.get("station")
    platform = params.get("platform")
    if custom_field and (not station or not platform):
        parsed_cf = parse_qs(custom_field)
        station = station or parsed_cf.get("station", [None])[0]
        platform = platform or parsed_cf.get("platform", [None])[0]

    return {
        "call_sid": str(params.get("CallSid") or params.get("call_sid") or "unknown").strip(),
        "caller": str(params.get("CallFrom") or params.get("From") or params.get("from_number") or "").strip(),
        "exophone": str(params.get("CallTo") or params.get("To") or settings.EXOTEL_PHONE_NUMBER or "").strip(),
        "digits": _sanitize_digits(params.get("Digits") or params.get("digits")),
        "station": (str(station or "NDLS")).strip().upper(),
        "platform": (str(platform or "1")).strip().upper(),
        "mode": (str(params.get("mode") or "greeting")).strip().lower(),
        "feedback": str(params.get("feedback") or "").strip(),
    }


def _resolve_announcement_wav(station_code: str, platform_number: str, lang_code: str) -> Tuple[str, str, Optional[int]]:
    """
    Fetch or synthesize the announcement in `lang_code`, convert it to an Exotel-compliant
    8000 Hz 16-bit mono WAV file, and return (public_wav_url, translated_text, announcement_id).
    """
    st_code = station_code.strip().upper()
    p_num = platform_number.strip().upper()
    cached = get_cached_audio(st_code, p_num, lang_code)

    announcement_id: Optional[int] = None
    if cached:
        mp3_rel_path = cached["audio_file_path"]
        translated_text = cached["translated_text"]
        announcement_id = cached.get("announcement_id")
    else:
        announcement = get_latest_announcement(st_code, p_num) or get_latest_announcement()
        if announcement:
            transcript = announcement["original_transcript"]
            announcement_id = announcement.get("id")
        else:
            transcript = f"Attention passengers: Train 12951 Express to Mumbai Central is arriving on platform {p_num}."

        translated_text = translate_text(transcript, target_lang=lang_code)
        mp3_rel_path, _ = synthesize_speech(translated_text, st_code, p_num, lang_code)

    wav_rel_path = ensure_exotel_wav(mp3_rel_path)
    audio_url = f"{settings.BASE_URL}/static/{wav_rel_path}"
    return audio_url, translated_text, announcement_id


@router.post("/call")
async def trigger_exotel_call(req: ExotelOutboundCallRequest):
    """
    Initiate an outbound call via Exotel's Calls/connect.json API using credentials
    from .env, dialing `to_number` from the ExoPhone and connecting them to the
    'QRM to landing flow' ExoML workflow.
    """
    api_key = settings.EXOTEL_API_KEY
    api_token = settings.EXOTEL_API_TOKEN
    caller_id = (req.caller_id or settings.EXOTEL_PHONE_NUMBER).strip()
    account_sid = (req.account_sid or settings.EXOTEL_ACCOUNT_SID).strip()
    flow_id = (req.flow_id or settings.EXOTEL_FLOW_ID).strip()

    missing = []
    if not api_key:
        missing.append("exotel_username")
    if not api_token:
        missing.append("exotel_password")
    if not caller_id:
        missing.append("exotel_no")
    if not account_sid:
        missing.append("EXOTEL_ACCOUNT_SID (or account_sid in request)")
    if not flow_id:
        missing.append("EXOTEL_FLOW_ID (or flow_id in request)")

    if missing:
        return JSONResponse(
            status_code=400,
            content={
                "status": "error",
                "message": f"Missing required Exotel configuration: {', '.join(missing)}",
            },
        )

    st_code = req.station.strip().upper() or "NDLS"
    p_num = req.platform.strip().upper() or "1"
    custom_field = req.custom_field or f"station={st_code}&platform={p_num}"

    connect_url = f"https://{settings.EXOTEL_SUBDOMAIN}/v1/Accounts/{account_sid}/Calls/connect.json"
    flow_url = f"http://my.exotel.com/{account_sid}/exoml/start_voice/{flow_id}"

    payload = {
        "From": req.to_number.strip(),
        "CallerId": caller_id,
        "Url": flow_url,
        "TimeOut": str(req.timeout_seconds),
        "Record": "true" if req.record else "false",
        "CustomField": custom_field,
    }

    try:
        resp = requests.post(connect_url, data=payload, auth=(api_key, api_token), timeout=15)
        try:
            exotel_data = resp.json()
        except ValueError:
            exotel_data = {"raw": resp.text}

        if resp.status_code != 200:
            logger.error(f"Exotel outbound call failed ({resp.status_code}): {exotel_data}")
            return JSONResponse(
                status_code=resp.status_code,
                content={
                    "status": "error",
                    "message": "Exotel API rejected the call request.",
                    "exotel_response": exotel_data,
                },
            )

        call_sid = ""
        if isinstance(exotel_data, dict):
            call_sid = str((exotel_data.get("Call") or {}).get("Sid") or "")

        log_exotel_event(
            call_sid=call_sid or "outbound-pending",
            caller_number=req.to_number.strip(),
            exophone=caller_id,
            station_code=st_code,
            platform_number=p_num,
            feedback="outbound_call_initiated",
        )

        return {
            "status": "success",
            "message": f"Exotel call initiated to {req.to_number} via ExoPhone {caller_id}.",
            "flow_url": flow_url,
            "exotel_response": exotel_data,
        }
    except requests.RequestException as exc:
        logger.error(f"Exotel API connection error: {exc}")
        return JSONResponse(
            status_code=502,
            content={"status": "error", "message": f"Failed to reach Exotel API: {exc}"},
        )


@router.api_route("/welcome", methods=["GET", "POST", "HEAD"])
async def exotel_welcome(
    request: Request,
    station: str = "NDLS",
    platform: str = "1",
    format: str = "text",
    short: bool = False,
):
    """
    Dynamic Greeting / Gather prompt endpoint for Exotel's 'QRM to landing flow'.
    Supports HEAD, GET, and POST, returning text/plain TTS text or an 8kHz mono WAV URL.
    """
    prompt_text = (
        "Welcome to SETU Railway Announcement Utility."
        if short
        else WELCOME_PROMPT
    )
    if format.strip().lower() == "audio":
        mp3_rel_path, _ = synthesize_speech(
            prompt_text,
            station.strip().upper() or "NDLS",
            platform.strip().upper() or "1",
            "en",
        )
        wav_rel_path = ensure_exotel_wav(mp3_rel_path)
        return _text_response(f"{settings.BASE_URL}/static/{wav_rel_path}", request)

    return _text_response(prompt_text, request)


@router.api_route("/handle-keypad", methods=["GET", "POST", "HEAD"])
async def exotel_handle_keypad(request: Request):
    """
    Exotel Gather / Passthru callback endpoint.
    When the user presses a key (e.g. '1' for Hindi), resolves the announcement audio
    as an 8kHz mono WAV, logs the selection in SQLite, and returns the WAV URL (text/plain)
    or HTTP 200/302 for Passthru branching.
    """
    params = await _extract_exotel_params(request)
    digits = params["digits"]
    mode = params["mode"]

    # Exotel sends a HEAD preflight check before executing dynamic Greeting URLs
    if request.method == "HEAD" and not digits:
        return _text_response("", request, status_code=200)

    lang_info = settings.LANGUAGE_KEYPAD_MAP.get(digits)
    if not lang_info:
        log_exotel_event(
            call_sid=params["call_sid"],
            caller_number=params["caller"],
            exophone=params["exophone"],
            digits_pressed=digits,
            station_code=params["station"],
            platform_number=params["platform"],
            feedback="invalid_digit",
        )
        status_code = 302 if mode == "passthru" else 200
        return _text_response(
            "Invalid choice. Please press 1 for Hindi, 2 for Tamil, 3 for Telugu, or 4 for Kannada.",
            request,
            status_code=status_code,
        )

    lang_code = lang_info["code"]
    audio_url, _, announcement_id = _resolve_announcement_wav(
        params["station"], params["platform"], lang_code
    )

    log_exotel_event(
        call_sid=params["call_sid"],
        caller_number=params["caller"],
        exophone=params["exophone"],
        digits_pressed=digits,
        language_code=lang_code,
        station_code=params["station"],
        platform_number=params["platform"],
        announcement_id=announcement_id,
        audio_url=audio_url,
        feedback=f"selected_{lang_info['name'].lower()}",
    )

    logger.info(
        f"Exotel IVR CallSid={params['call_sid']} Digit={digits} -> {lang_info['name']} ({audio_url})"
    )
    return _text_response(audio_url, request, status_code=200)


@router.api_route("/play", methods=["GET", "POST", "HEAD"])
async def exotel_play_announcement(request: Request):
    """
    Dynamic Greeting audio URL endpoint for Exotel flows where Passthru invokes
    /handle-keypad first and a downstream Greeting applet fetches the WAV URL by CallSid.
    """
    params = await _extract_exotel_params(request)
    digits = params["digits"]

    if digits and digits in settings.LANGUAGE_KEYPAD_MAP:
        lang_code = settings.LANGUAGE_KEYPAD_MAP[digits]["code"]
        audio_url, _, _ = _resolve_announcement_wav(params["station"], params["platform"], lang_code)
        return _text_response(audio_url, request)

    existing = get_exotel_call_log(params["call_sid"])
    if existing and existing.get("audio_url"):
        return _text_response(existing["audio_url"], request)

    # Default fallback to key '1' (Hindi) if no CallSid record or Digits were provided
    default_lang = settings.LANGUAGE_KEYPAD_MAP["1"]["code"]
    audio_url, _, _ = _resolve_announcement_wav(params["station"], params["platform"], default_lang)
    return _text_response(audio_url, request)


@router.api_route("/feedback", methods=["GET", "POST", "HEAD"])
async def exotel_feedback(request: Request):
    """Capture caller feedback (DTMF rating or message) from Exotel Gather / Passthru."""
    params = await _extract_exotel_params(request)
    if request.method == "HEAD":
        return _text_response("", request, status_code=200)

    feedback_val = params["feedback"] or params["digits"] or "acknowledged"
    log_exotel_event(
        call_sid=params["call_sid"],
        caller_number=params["caller"],
        exophone=params["exophone"],
        digits_pressed=params["digits"],
        station_code=params["station"],
        platform_number=params["platform"],
        feedback=feedback_val,
    )
    return _text_response("Thank you for your feedback. Have a safe journey!", request)


@router.get("/logs")
async def exotel_logs(limit: int = 50):
    """Return recent Exotel call & feedback logs along with non-secret config status."""
    return {
        "status": "success",
        "config": {
            "exophone": settings.EXOTEL_PHONE_NUMBER,
            "subdomain": settings.EXOTEL_SUBDOMAIN,
            "has_api_credentials": bool(settings.EXOTEL_API_KEY and settings.EXOTEL_API_TOKEN),
            "has_account_sid": bool(settings.EXOTEL_ACCOUNT_SID),
            "has_flow_id": bool(settings.EXOTEL_FLOW_ID),
        },
        "logs": list_exotel_logs(limit=limit),
    }
