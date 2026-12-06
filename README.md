# AI Voice Interview Prep Bot

A cost-optimized Streamlit voice interview coach that researches the target company, tailors a single-round adaptive interview to your Job Description and Resume, modulates follow-up questions based on your spoken answers, tracks exact USD session spend, and saves your best answers in a persistent Supabase Answer Bank.

## Features
- **Live Company Web Lookup**: Uses Gemini + Google Search grounding before the interview to pull real company context, business model, and strategic priorities.
- **Two Voice Modes with Exact Session Cost Tracking**:
  - **Turn-Based Push-to-Talk (`~$0.00 – $0.02 / 20-min interview`)**: Uses `st.audio_input`, Gemini 2.5 Flash native audio, and free `edge-tts` neural voices.
  - **Live Continuous Audio (`~$0.00 Free Tier or ~$0.60 – $1.40 / 20-min interview`)**: Real-time bidirectional WebSocket streaming to Gemini Live API with natural barge-in and live token cost tracking.
- **Persistent Supabase Answer Bank + Archive & Switch**:
  - Click **Reset Role (Archive)** to move to a new JD while keeping past roles and Q&A pairs searchable in the **Answer Bank** tab.
  - Automatically surfaces your highest-scoring past answer whenever a similar question comes up during practice.
- **Comprehensive `/10` Scorecard**: Overall rating, hiring signal, category-wise breakdown, per-Q&A critiques, rewritten sample answers, and exact USD cost breakdown.

## Setup
1. **Supabase (for persistent Answer Bank):** Run `supabase_schema.sql` once in your Supabase SQL Editor, then add `SUPABASE_URL` and `SUPABASE_KEY` to Streamlit Cloud Secrets (or paste them in the sidebar).
2. **Gemini API Key:** Get a free key from [Google AI Studio](https://aistudio.google.com/apikey) and paste it in the sidebar.
3. **Run locally:** `pip install -r requirements.txt && streamlit run app.py`
