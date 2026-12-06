# AI Voice Interview Prep Bot

A cost-optimized Streamlit voice interview coach that researches the target company, tailors a single-round adaptive interview to your Job Description and Resume, modulates follow-up questions based on your spoken answers, and delivers a `/10` overall and category-wise scorecard.

## Features
- **Live Company Web Lookup**: Uses Gemini + Google Search grounding before the interview to pull real company context, business model, and strategic priorities.
- **Two Voice Modes with Transparent Cost Estimates**:
  - **Turn-Based Push-to-Talk (`~$0.00 – $0.02 / 20-min interview`)**: Uses Streamlit's built-in `st.audio_input`, Gemini 2.5 Flash native audio understanding (no separate STT fee), and free `edge-tts` neural voices.
  - **Live Continuous Audio (`~$0.00 Free Tier or ~$0.60 – $1.40 / 20-min interview`)**: Real-time bidirectional WebSocket streaming to the Gemini Live API with natural barge-in/interruptions.
- **Zero-Cost Optimization Built In**:
  - **Sliding Context Window**: Summarizes older Q&A turns every 4 exchanges so input tokens don't snowball.
  - **Dual-Model Split**: Fast Flash model during the live conversation; stronger reasoning model once at the end for grading.
  - **BYOK (Bring Your Own Key)**: Uses your own free or pay-as-you-go Google AI Studio API key.
- **Comprehensive `/10` Scorecard**: Overall rating, hiring signal, category-wise breakdown, specific improvement areas, and rewritten sample answers.

## Setup & Run Locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

Get a free API key from [Google AI Studio](https://aistudio.google.com/apikey) and paste it in the sidebar.
