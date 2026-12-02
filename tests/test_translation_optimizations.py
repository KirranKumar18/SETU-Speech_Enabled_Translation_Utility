import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.cache import audio_cache
from app.config import settings
from app.main import app
from app.pipeline import translate as translate_mod


class TestTranslationOptimizations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = Path(tempfile.mkdtemp(prefix="setu_opt_test_"))
        cls.orig_static_dir = settings.STATIC_DIR
        cls.orig_audio_dir = settings.AUDIO_DIR
        cls.orig_exotel_dir = settings.EXOTEL_AUDIO_DIR
        cls.orig_base_url = settings.BASE_URL
        cls.orig_engine = audio_cache.engine
        cls.orig_session = audio_cache.SessionLocal

        settings.STATIC_DIR = cls.tmp_dir / "static"
        settings.AUDIO_DIR = settings.STATIC_DIR / "audio"
        settings.EXOTEL_AUDIO_DIR = settings.AUDIO_DIR / "exotel"
        settings.AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        settings.EXOTEL_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        settings.BASE_URL = "http://localhost:8000"

        test_db = cls.tmp_dir / "test_opt.db"
        audio_cache.engine = create_engine(
            f"sqlite:///{test_db}", connect_args={"check_same_thread": False}
        )
        audio_cache.SessionLocal = sessionmaker(
            autocommit=False, autoflush=False, bind=audio_cache.engine
        )
        audio_cache.init_db()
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

    def setUp(self):
        with translate_mod._cooldown_lock:
            translate_mod._mymemory_cooldown_until = 0.0

    def test_parallel_translation_beats_sequential_sum(self):
        def slow_translate(text, target_lang, source_lang="en"):
            time.sleep(0.15)
            return f"[{target_lang}] {text}"

        with patch("app.pipeline.translate.translate_text", side_effect=slow_translate):
            start = time.monotonic()
            results = translate_mod.translate_to_all_supported_languages("Train arriving", "en")
            elapsed = time.monotonic() - start

        self.assertEqual(len(results), 9)
        # Sequential would take >= 1.35s; parallel should complete well under 0.6s
        self.assertLess(elapsed, 0.6)

    def test_mymemory_cooldown_skips_repeat_failures(self):
        with patch.object(
            translate_mod._http_session, "get", side_effect=TimeoutError("simulated timeout")
        ) as mock_get, patch(
            "app.pipeline.translate.translate_via_google_translator",
            return_value="गाड़ी आ रही है",
        ) as mock_google:
            first = translate_mod.translate_text("Train arriving", target_lang="hi", source_lang="en")
            second = translate_mod.translate_text("Train arriving", target_lang="ta", source_lang="en")

        self.assertEqual(first, "गाड़ी आ रही है")
        self.assertEqual(second, "गाड़ी आ रही है")
        # MyMemory should only be attempted once before cooldown kicks in
        self.assertEqual(mock_get.call_count, 1)
        self.assertEqual(mock_google.call_count, 2)

    def test_rta_sync_parallel_and_cross_station_cache_reuse(self):
        translate_calls = []
        synth_calls = []

        def fake_translate(text, target_lang, source_lang="en"):
            translate_calls.append(target_lang)
            time.sleep(0.05)
            return f"{target_lang}:{text}"

        def fake_synth(text, station_code, platform_number, language_code):
            synth_calls.append((station_code, language_code))
            rel = f"audio/test_{language_code}.mp3"
            abs_p = settings.STATIC_DIR / rel
            abs_p.parent.mkdir(parents=True, exist_ok=True)
            abs_p.write_bytes(b"ID3-test-audio")
            return rel, "test-engine"

        transcript = "Train 12951 Express is arriving on platform 1."
        with patch("app.routes.announcements.translate_text", side_effect=fake_translate), \
             patch("app.routes.announcements.synthesize_speech", side_effect=fake_synth):
            resp1 = self.client.post(
                "/api/announcements/rta-sync",
                json={"station_code": "NDLS", "platform_number": "1", "transcript": transcript},
            )
            self.assertEqual(resp1.status_code, 200)
            body1 = resp1.json()
            self.assertFalse(body1["from_cache"])
            self.assertEqual(len(body1["announcement"]["cached_translations"]), 10)
            self.assertEqual(len(translate_calls), 9)
            self.assertEqual(len(synth_calls), 10)

            # Second station with identical transcript should reuse cached translations with 0 API/TTS calls
            resp2 = self.client.post(
                "/api/announcements/rta-sync",
                json={"station_code": "MAS", "platform_number": "3", "transcript": transcript},
            )
            self.assertEqual(resp2.status_code, 200)
            body2 = resp2.json()
            self.assertTrue(body2["from_cache"])
            self.assertEqual(len(body2["announcement"]["cached_translations"]), 10)
            self.assertEqual(len(translate_calls), 9)
            self.assertEqual(len(synth_calls), 10)

        # Verify MAS also has cached audio indexed for IVR lookup
        mas_hi = audio_cache.get_cached_audio("MAS", "3", "hi")
        self.assertIsNotNone(mas_hi)
        self.assertEqual(mas_hi["translated_text"], f"hi:{transcript}")


if __name__ == "__main__":
    unittest.main()
