# SETU - Project Documentation & Architecture Overview

> **Primary Report File:** Please refer to [`SETU_PROJECT_REPORT.md`](./SETU_PROJECT_REPORT.md) for the complete, exhaustive A-to-Z project report, system architecture, sequence diagrams, technical stack, and deployment guide.

---

## Quick Reference Summary

- **Project Name:** SETU (Speech-Enabled Translation Utility for Railway Station Announcements)
- **Core Goal:** Real-time, multilingual transit announcement translation and accessible IVR telephony broadcast for Indian Railways.
- **Key Architectures:**
  - **Station Announcer Console (`Port 8001`):** Station Master dispatch portal with routine announcement presets and sudden emergency alert overrides.
  - **SETU Core Hub (`Port 8000`):** Automated RTA long-poll ingestion, Whisper Speech-to-Text, 3-tier cascaded translation, digit-by-digit phonetic normalization, hybrid Google Neural2/gTTS speech synthesis, and SQLite persistent caching.
  - **Telephony & Simulator:** Twilio Voice IVR gateway for basic 2G feature phones with DTMF keypad selection (digits 1-9) and in-browser interactive phone simulator.

For complete in-depth reading, see:
- 📄 [SETU Complete Project Report (A to Z)](./SETU_PROJECT_REPORT.md)
