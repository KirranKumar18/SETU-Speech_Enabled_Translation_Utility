import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.cache import audio_cache
from app.config import settings
from app.main import app
from app.pipeline import exotel_audio


class TestExotelIVR(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = Path(tempfile.mkdtemp(prefix="setu_exotel_test_"))
        cls.orig_static_dir = settings.STATIC_DIR
        cls.orig_audio_dir = settings.AUDIO_DIR
        cls.orig_exotel_dir = settings.EXOTEL_AUDIO_DIR
        cls.orig_base_url = settings.BASE_URL
        cls.orig_engine = audio_cache.engine
        cls.orig_session = audio_cache.SessionLocal

        # Redirect static dirs and SQLite DB to temporary test directory
        settings.STATIC_DIR = cls.tmp_dir / "static"
        settings.AUDIO_DIR = settings.STATIC_DIR / "audio"
        settings.EXOTEL_AUDIO_DIR = settings.AUDIO_DIR / "exotel"
        settings.AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        settings.EXOTEL_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        settings.BASE_URL = "https://example-setu.ngrok-free.app"

        test_db = cls.tmp_dir / "test_setu.db"
        audio_cache.engine = create_engine(
            f"sqlite:///{test_db}", connect_args={"check_same_thread": False}
        )
        audio_cache.SessionLocal = sessionmaker(
            autocommit=False, autoflush=False, bind=audio_cache.engine
        )
        audio_cache.init_db()

        # Create a real sample MP3 using ffmpeg so WAV conversion is verified end-to-end
        cls.sample_mp3_rel = "audio/NDLS_P1_hi_test1234.mp3"
        sample_mp3_abs = settings.STATIC_DIR / cls.sample_mp3_rel
        ffmpeg_bin = shutil.which("ffmpeg")
        assert ffmpeg_bin is not None, "ffmpeg must be installed for Exotel audio conversion"
        subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-f", "lavfi",
                "-i", "sine=frequency=440:duration=0.3",
                "-ar", "24000",
                "-ac", "2",
                str(sample_mp3_abs),
            ],
            check=True,
            capture_output=True,
        )

        # Seed cached Hindi announcements for numeric station codes 101 and 102
        ann = audio_cache.save_announcement(
            station_code="101",
            platform_number="1",
            original_transcript="Train 12951 Express is arriving on platform 1.",
            source_language="en",
        )
        audio_cache.save_cached_audio(
            announcement_id=ann.id,
            station_code="101",
            platform_number="1",
            language_code="hi",
            translated_text="गाड़ी संख्या 12951 एक्सप्रेस प्लेटफॉर्म 1 पर आ रही है।",
            audio_file_path=cls.sample_mp3_rel,
            synthesis_engine="test-fixture",
        )

        sample_102_mp3_rel = "audio/102_P1_hi_test5678.mp3"
        shutil.copyfile(sample_mp3_abs, settings.STATIC_DIR / sample_102_mp3_rel)
        ann_102 = audio_cache.save_announcement(
            station_code="102",
            platform_number="1",
            original_transcript="Train 12615 Grand Trunk Express is arriving at Chennai.",
            source_language="en",
        )
        audio_cache.save_cached_audio(
            announcement_id=ann_102.id,
            station_code="102",
            platform_number="1",
            language_code="hi",
            translated_text="गाड़ी संख्या 12615 ग्रैंड ट्रंक एक्सप्रेस चेन्नई आ रही है।",
            audio_file_path=sample_102_mp3_rel,
            synthesis_engine="test-fixture",
        )

        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        audio_cache.engine.dispose()
        audio_cache.engine = cls.orig_engine
        audio_cache.SessionLocal = cls.orig_session
        settings.STATIC_DIR = cls.orig_static_dir
        settings.AUDIO_DIR = cls.orig_audio_dir
        settings.EXOTEL_AUDIO_DIR = cls.orig_exotel_dir
        settings.BASE_URL = cls.orig_base_url
        shutil.rmtree(cls.tmp_dir, ignore_errors=True)

    def test_ensure_exotel_wav_produces_8khz_mono_16bit(self):
        wav_rel = exotel_audio.ensure_exotel_wav(self.sample_mp3_rel)
        self.assertEqual(wav_rel, "audio/exotel/NDLS_P1_hi_test1234.wav")
        wav_abs = settings.STATIC_DIR / wav_rel
        self.assertTrue(wav_abs.exists())

        with wave.open(str(wav_abs), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertEqual(wf.getframerate(), 8000)

    def test_welcome_head_and_get(self):
        head_resp = self.client.head("/api/ivr/exotel/welcome")
        self.assertEqual(head_resp.status_code, 200)
        self.assertTrue(head_resp.headers["content-type"].startswith("text/plain"))
        self.assertEqual(head_resp.text, "")

        get_resp = self.client.get("/api/ivr/exotel/welcome")
        self.assertEqual(get_resp.status_code, 200)
        self.assertTrue(get_resp.headers["content-type"].startswith("text/plain"))
        self.assertIn("Please enter your 3 digit station code.", get_resp.text)
        self.assertNotIn("1 0 1 for New Delhi", get_resp.text)

        lang_resp = self.client.get("/api/ivr/exotel/welcome", params={"step": "language"})
        self.assertEqual(lang_resp.status_code, 200)
        self.assertIn("Please select your language.", lang_resp.text)
        self.assertIn("For Hindi press 1", lang_resp.text)
        self.assertNotIn("Welcome to SETU", lang_resp.text)

    def test_set_station_then_handle_keypad_uses_selected_station(self):
        # Step 1: Caller enters station code 102 at Gather 1 -> Passthru /set-station
        st_resp = self.client.get(
            "/api/ivr/exotel/set-station",
            params={"CallSid": "exo-call-102", "Digits": '"102"', "mode": "passthru"},
        )
        self.assertEqual(st_resp.status_code, 200)
        self.assertIn("102", st_resp.text)

        # Invalid station code returns 302 in passthru mode
        bad_st = self.client.get(
            "/api/ivr/exotel/set-station",
            params={"CallSid": "exo-call-badst", "Digits": '"999"', "mode": "passthru"},
        )
        self.assertEqual(bad_st.status_code, 302)

        # Step 2: Caller presses 1 at Gather 2 -> Greeting /handle-keypad (no station query param)
        kp_resp = self.client.get(
            "/api/ivr/exotel/handle-keypad",
            params={"CallSid": "exo-call-102", "Digits": '"1"'},
        )
        self.assertEqual(kp_resp.status_code, 200)
        self.assertEqual(
            kp_resp.text,
            "https://example-setu.ngrok-free.app/static/audio/exotel/102_P1_hi_test5678.wav",
        )

    def test_exotel_config_returns_env_number_and_numeric_stations(self):
        with patch.object(settings, "EXOTEL_PHONE_NUMBER", "08040270135"):
            resp = self.client.get("/api/ivr/exotel/config")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["exotel_number"], "08040270135")
        self.assertIn("101", body["station_codes"])
        self.assertIn("104", body["station_codes"])

    def test_handle_keypad_digit_1_quoted_and_play_lookup(self):
        # Exotel frequently sends quoted Digits like '"1"'
        head_resp = self.client.head("/api/ivr/exotel/handle-keypad")
        self.assertEqual(head_resp.status_code, 200)

        resp = self.client.get(
            "/api/ivr/exotel/handle-keypad",
            params={
                "CallSid": "exo-call-1001",
                "CallFrom": "09876543210",
                "CallTo": "08040270135",
                "Digits": '"1"',
                "station": "NDLS",
                "platform": "1",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.headers["content-type"].startswith("text/plain"))
        expected_url = "https://example-setu.ngrok-free.app/static/audio/exotel/NDLS_P1_hi_test1234.wav"
        self.assertEqual(resp.text, expected_url)

        # Companion /play endpoint resolves the same WAV URL by CallSid
        play_resp = self.client.get("/api/ivr/exotel/play", params={"CallSid": "exo-call-1001"})
        self.assertEqual(play_resp.status_code, 200)
        self.assertEqual(play_resp.text, expected_url)

    def test_handle_keypad_invalid_digit_passthru_and_greeting(self):
        greeting_resp = self.client.post(
            "/api/ivr/exotel/handle-keypad",
            data={"CallSid": "exo-call-bad", "Digits": '"0"'},
        )
        self.assertEqual(greeting_resp.status_code, 200)
        self.assertIn("Invalid choice", greeting_resp.text)

        passthru_resp = self.client.post(
            "/api/ivr/exotel/handle-keypad?mode=passthru",
            data={"CallSid": "exo-call-bad2", "Digits": "0"},
        )
        self.assertEqual(passthru_resp.status_code, 302)

    def test_feedback_and_logs(self):
        fb_resp = self.client.post(
            "/api/ivr/exotel/feedback",
            data={"CallSid": "exo-call-1001", "Digits": '"5"', "feedback": "clear audio"},
        )
        self.assertEqual(fb_resp.status_code, 200)
        self.assertIn("Thank you for your feedback", fb_resp.text)

        logs_resp = self.client.get("/api/ivr/exotel/logs")
        self.assertEqual(logs_resp.status_code, 200)
        payload = logs_resp.json()
        self.assertEqual(payload["status"], "success")
        self.assertGreaterEqual(len(payload["logs"]), 1)

    def test_outbound_call_connects_to_flow_with_env_credentials(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"Call": {"Sid": "exo-out-999", "Status": "in-progress"}}

        with patch.object(settings, "EXOTEL_API_KEY", "test_key"), \
             patch.object(settings, "EXOTEL_API_TOKEN", "test_tok"), \
             patch.object(settings, "EXOTEL_PHONE_NUMBER", "08040270135"), \
             patch.object(settings, "EXOTEL_ACCOUNT_SID", "setu_sid"), \
             patch.object(settings, "EXOTEL_FLOW_ID", "554433"), \
             patch("app.routes.exotel.requests.post", return_value=mock_resp) as mock_post:
            resp = self.client.post(
                "/api/ivr/exotel/call",
                json={"to_number": "+919876543210", "station": "NDLS", "platform": "1"},
            )

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "success")
        self.assertEqual(body["flow_url"], "http://my.exotel.com/setu_sid/exoml/start_voice/554433")

        mock_post.assert_called_once()
        called_url = mock_post.call_args.args[0]
        called_kwargs = mock_post.call_args.kwargs
        self.assertEqual(called_url, "https://api.in.exotel.com/v1/Accounts/setu_sid/Calls/connect.json")
        self.assertEqual(called_kwargs["auth"], ("test_key", "test_tok"))
        self.assertEqual(called_kwargs["data"]["From"], "+919876543210")
        self.assertEqual(called_kwargs["data"]["CallerId"], "08040270135")
        self.assertEqual(called_kwargs["data"]["Url"], "http://my.exotel.com/setu_sid/exoml/start_voice/554433")


if __name__ == "__main__":
    unittest.main()
