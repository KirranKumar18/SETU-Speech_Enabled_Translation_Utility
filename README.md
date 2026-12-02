# SETU — Speech-Enabled Translation Utility

**SETU** is a real-time, multilingual railway station announcement translation and Interactive Voice Response (IVR) system. It helps interstate travelers understand routine train announcements and urgent platform changes in their native regional language over any basic phone call or web dashboard—without needing a smartphone app or high-speed mobile internet.

---

## High-Level Workflow

1. **Announcement Capture**
   * Station operators publish a routine announcement or an emergency alert from the Station Announcer Console, or enter/record an announcement directly in the SETU Hub.
2. **Speech-to-Text (STT)**
   * When an announcement is provided as live microphone speech or an uploaded audio clip, **OpenAI Whisper** transcribes the audio into text and detects the spoken language (with a built-in safety fallback if the model is unavailable).
3. **Multilingual Translation**
   * The transcript is automatically translated into **9 Indian regional languages** (Hindi, Tamil, Telugu, Kannada, Marathi, Bengali, Gujarati, Malayalam, and Punjabi) using a multi-tier cascade (MyMemory API → Google Translator → offline Railway Phrase Dictionary).
4. **Digit-by-Digit Normalization**
   * Train and platform numbers are expanded into individual spoken digits in each target language so numbers are pronounced clearly in standard railway announcement style.
5. **Text-to-Speech (TTS) & Caching**
   * Each translated message is synthesized into speech using **Google Cloud Text-to-Speech** (Neural2/Standard Indian voices), with **gTTS (Google Translate TTS)** as an automatic zero-config fallback.
   * Generated audio is cached locally so identical announcements are served immediately without reprocessing.
6. **Passenger Delivery**
   * **Telephone IVR (Twilio):** Passengers dial the station hotline, press keypad digits `1`–`9` to choose their language, and hear the cached announcement directly on their phone.
   * **Web Dashboard:** Operators and commuters can preview all 9 regional audio streams and test the IVR experience in real time.

---

## Dual Dashboards

SETU runs as two connected web consoles:

### 1. SETU Multilingual Broadcast & IVR Hub (`Port 8000`)
The central processing and passenger-facing showcase dashboard.
* **Station Hub Selector:** Switch between station feeds (`NDLS`, `MAS`, `SBC`, `CSMT`) and monitor live synchronization with the Announcer Console.
* **1-Click Test Strip:** Instantly test common railway scenarios (Rajdhani Arrival, Shatabdi Departure, 30-Minute Delay, and Platform Shift Emergency) without manual typing.
* **Emergency Alert Banner & Hero Announcement Card:** Highlights active sudden alerts in crimson and displays the latest live station transcript with platform and train details.
* **Custom Composer Drawer:** Allows manual text entry or live microphone voice recording (transcribed automatically via Whisper STT).
* **9 Regional Languages Audio Grid:** Displays translated text and instant play controls for all 9 regional languages mapped to keypad digits `1`–`9`.
* **Interactive Passenger Phone Simulator:** An on-screen phone dialpad (`1`–`9`) with live call timer, audio visualizer, and voice prompts to simulate the real telephone IVR experience.

### 2. Station Announcer Dispatch Console (`Port 8001`)
The Station Master's operational broadcast panel that feeds announcements to SETU.
* **Station Hub & Live Clock:** Select the active railway station (`NDLS`, `MAS`, `SBC`, `CSMT`) with live dispatch status and station clock.
* **Standard Announcement Composer:** Enter train number, train name, platform number, and announcement text, or fill them quickly using one-click railway presets (Arrival, Departure, Delay, Vande Bharat).
* **Station Announcements Log:** Live history feed of published announcements for the selected station.
* **Sudden Alert Dispatcher:** High-priority emergency panel for urgent situations (Platform Change, Emergency Inspection, Critical Delay, Security Advisory) with severity levels (`CRITICAL`, `WARNING`, `INFO`) and emergency presets.
* **Active Sudden Alerts On-Air:** Displays currently active emergency broadcasts with the ability to dismiss resolved alerts.

---

## Keypad Language Mapping (`1`–`9`)

| Keypad Digit | Language |
| :---: | :--- |
| `1` | Hindi |
| `2` | Tamil |
| `3` | Telugu |
| `4` | Kannada |
| `5` | Marathi |
| `6` | Bengali |
| `7` | Gujarati |
| `8` | Malayalam |
| `9` | Punjabi |
