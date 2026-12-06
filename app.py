"""Streamlit AI Voice Interview Prep Bot with Cost Tracking & Supabase Answer Bank."""

import re
import streamlit as st
import streamlit.components.v1 as components

from src.cost_tracker import CostTracker
from src.interview_engine import (
    compress_history_if_needed,
    extract_resume_text,
    fetch_learning_resources,
    generate_tmay_pitch,
    generate_prep_brief,
    grade_interview,
    run_interview_turn,
    synthesize_speech_bytes,
)
from src.live_voice import build_live_voice_html
from src.prompts import LIVE_SYSTEM_PROMPT_TEMPLATE
from src.storage import (
    activate_role,
    archive_active_roles,
    fetch_qa_bank,
    find_similar_past_answers,
    get_role_sessions,
    get_supabase_client,
    list_roles,
    save_completed_session,
    upsert_active_role,
)

st.set_page_config(
    page_title="AI Voice Interview Prep Bot",
    page_icon="🎙️",
    layout="wide",
)


def _init_state():
    defaults = {
        "brief": None,
        "role_id": None,
        "grounding_sources": [],
        "jd": "",
        "additional_details": "",
        "resume_text": "",
        "turns": [],
        "compressed_summary": "",
        "interview_started": False,
        "interview_complete": False,
        "current_audio": None,
        "adaptive_state": {"topic": "Opening", "depth": "surface", "count": 0},
        "scorecard": None,
        "learning_resources": None,
        "tmay_pitch": "",
        "tmay_audio": None,
        "prior_weak_spots": [],
        "role_progression": [],
        "cost_tracker": CostTracker(),
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _reset_interview():
    for k in [
        "turns",
        "compressed_summary",
        "interview_started",
        "interview_complete",
        "current_audio",
        "scorecard",
        "learning_resources",
    ]:
        st.session_state[k] = (
            []
            if k == "turns"
            else ("" if k == "compressed_summary" else False if "interview" in k else None)
        )
    st.session_state["adaptive_state"] = {"topic": "Opening", "depth": "surface", "count": 0}


def _reset_role(sb_client):
    if sb_client:
        try:
            archive_active_roles(sb_client)
        except Exception as exc:
            st.warning(f"Could not archive role in Supabase: {exc}")
    st.session_state["brief"] = None
    st.session_state["role_id"] = None
    st.session_state["grounding_sources"] = []
    st.session_state["jd"] = ""
    st.session_state["additional_details"] = ""
    st.session_state["tmay_pitch"] = ""
    st.session_state["tmay_audio"] = None
    st.session_state["prior_weak_spots"] = []
    st.session_state["role_progression"] = []
    st.session_state["cost_tracker"] = CostTracker()
    _reset_interview()


def _scorecard_to_markdown(scorecard: dict, brief: dict, cost_summary: dict, is_free_tier: bool) -> str:
    total_usd = cost_summary.get("total_usd", 0.0)
    billed = 0.0 if is_free_tier else total_usd
    lines = [
        f"# Interview Scorecard — {brief.get('company_name', 'Target Company')}",
        f"**Overall Score:** {scorecard.get('overall_score', 'N/A')} / 10",
        f"**Hiring Signal:** {scorecard.get('hiring_signal', 'N/A')}",
        f"**Session Cost:** Actual Billed `${billed:.4f}` | Pay-as-you-go Equivalent `${total_usd:.4f}`",
        "",
        "## Executive Summary",
        scorecard.get("executive_summary", ""),
        "",
        "## Category-Wise Breakdown",
    ]
    for cat in scorecard.get("category_scores", []):
        lines.append(f"- **{cat.get('category')}**: {cat.get('score')} / 10 — {cat.get('feedback')}")
    lines.append("\n## Top Strengths")
    for s in scorecard.get("top_strengths", []):
        lines.append(f"- {s}")
    lines.append("\n## Areas for Improvement")
    for a in scorecard.get("areas_for_improvement", []):
        lines.append(f"- {a}")
    lines.append("\n## Q&A Breakdown & Stronger Answers")
    for qa in scorecard.get("qa_evaluations", []):
        lines.append(f"### [{qa.get('topic', 'Topic')}] {qa.get('question')} ({qa.get('score')}/10)")
        lines.append(f"- **Your answer:** {qa.get('candidate_answer')}")
        lines.append(f"- **What was missing:** {qa.get('what_was_missing')}")
        lines.append(f"- **Stronger version:** {qa.get('stronger_version')}\n")
    return "\n".join(lines)



def _load_saved_role(sb_client, role_id: str):
    role = activate_role(sb_client, role_id)
    if not role:
        return
    st.session_state["role_id"] = role["id"]
    st.session_state["jd"] = role.get("job_description") or ""
    st.session_state["brief"] = role.get("brief_json") or {}
    st.session_state["grounding_sources"] = []
    st.session_state["tmay_pitch"] = ""
    st.session_state["tmay_audio"] = None
    sessions = get_role_sessions(sb_client, role["id"])
    st.session_state["role_progression"] = [
        {
            "attempt": idx + 1,
            "score": s.get("overall_score"),
            "signal": s.get("hiring_signal"),
            "date": (s.get("created_at") or "")[:10],
        }
        for idx, s in enumerate(sessions)
    ]
    if sessions:
        last_sc = sessions[-1].get("scorecard_json") or {}
        st.session_state["prior_weak_spots"] = last_sc.get("areas_for_improvement", [])
    else:
        st.session_state["prior_weak_spots"] = []
    st.session_state["cost_tracker"] = CostTracker()
    _reset_interview()

def _finalize_and_save(sb_client, mode_label: str, transcript: str, grader_model: str):
    brief = st.session_state["brief"] or {"company_name": "Target Company", "company_context": "", "evaluation_categories": []}
    used_model = grader_model
    try:
        scorecard, usage = grade_interview(
            api_key=api_key,
            brief=brief,
            job_description=st.session_state["jd"],
            additional_details=(st.session_state["additional_details"] + ("\nPRIOR INTERVIEW WEAK SPOTS TO RE-TEST: " + "; ".join(st.session_state["prior_weak_spots"]) if st.session_state.get("prior_weak_spots") else "")),
            resume_text=st.session_state["resume_text"],
            transcript_text=transcript,
            grader_model=grader_model,
        )
    except Exception:
        used_model = "gemini-3.5-flash-lite"
        scorecard, usage = grade_interview(
            api_key=api_key,
            brief=brief,
            job_description=st.session_state["jd"],
            additional_details=(st.session_state["additional_details"] + ("\nPRIOR INTERVIEW WEAK SPOTS TO RE-TEST: " + "; ".join(st.session_state["prior_weak_spots"]) if st.session_state.get("prior_weak_spots") else "")),
            resume_text=st.session_state["resume_text"],
            transcript_text=transcript,
            grader_model=used_model,
        )
    st.session_state["cost_tracker"].add_event("Final Grader", used_model, usage)
    st.session_state["scorecard"] = scorecard
    st.session_state["interview_complete"] = True

    if sb_client and st.session_state.get("role_id"):
        try:
            save_completed_session(
                client=sb_client,
                role_id=st.session_state["role_id"],
                mode=mode_label,
                scorecard=scorecard,
                cost_summary=st.session_state["cost_tracker"].summary(),
            )
        except Exception as exc:
            st.warning(f"Scorecard generated, but Supabase save failed: {exc}")


_init_state()

# --- SIDEBAR ---
with st.sidebar:
    st.title("🎙️ Voice Interview Bot")
    api_key = st.text_input(
        "Google AI Studio API Key",
        type="password",
        help="Get a free API key at https://aistudio.google.com/apikey",
    )
    is_free_tier = st.toggle(
        "Using Google AI Studio Free Tier ($0 billed)",
        value=True,
        help="Shows $0.00 actual spend alongside the pay-as-you-go equivalent.",
    )

    st.subheader("Voice Mode & Estimated Cost")
    voice_mode = st.radio(
        "Choose interaction mode:",
        [
            "Turn-Based Push-to-Talk (Lowest Cost)",
            "Live Continuous Audio (Real-Time)",
        ],
    )

    if voice_mode.startswith("Turn-Based"):
        st.info(
            "**Estimated Cost:**\n"
            "- **Free Tier:** `$0` (rate-limited)\n"
            "- **Pay-as-you-go:** `~$0.01 – $0.02` per 20-min interview\n\n"
            "Uses native Gemini 3.5 Flash-Lite audio input + free `edge-tts` neural voice."
        )
        tts_voice = st.selectbox(
            "Interviewer Voice (edge-tts)",
            [
                "en-US-AndrewNeural",
                "en-US-AriaNeural",
                "en-IN-NeerjaNeural",
                "en-IN-PrabhatNeural",
                "en-GB-SoniaNeural",
            ],
        )
    else:
        st.warning(
            "**Estimated Cost:**\n"
            "- **Free Tier:** `$0` (rate-limited)\n"
            "- **Pay-as-you-go:** `~$0.60 – $1.40` per 20-min interview (`~$0.03–$0.07/min`)\n\n"
            "Streams continuous bidirectional audio to Gemini Live API with natural barge-in."
        )
        live_model = st.text_input(
            "Gemini Live Model ID",
            value="models/gemini-3.8-live",
            help="Use models/gemini-3.8-live or your enabled Live model ID.",
        )
        live_voice_name = st.selectbox(
            "Live Voice",
            ["Puck", "Charon", "Kore", "Fenrir", "Aoede"],
        )

    grader_model = st.selectbox(
        "Final Grader Model (runs once at end)",
        ["gemini-2.5-pro", "gemini-3.5-flash-lite"],
        help="Both are free-tier eligible on Google AI Studio. Pro gives deeper rubric grading.",
    )

    with st.expander("🗄️ Supabase Answer Bank (Persistent Storage)", expanded=False):
        default_sb_url = st.secrets.get("SUPABASE_URL", "") if hasattr(st, "secrets") else ""
        default_sb_key = st.secrets.get("SUPABASE_KEY", "") if hasattr(st, "secrets") else ""
        sb_url = st.text_input("Supabase URL", value=default_sb_url, placeholder="https://xxx.supabase.co")
        sb_key = st.text_input("Supabase Anon/Service Key", value=default_sb_key, type="password")
        sb_client = get_supabase_client(sb_url, sb_key)
        if sb_client:
            st.caption("Connected to Supabase.")
        else:
            st.caption("Optional: connect Supabase to archive roles & reuse best past answers.")

    col_r1, col_r2 = st.columns(2)
    with col_r1:
        if st.button("Retry Same Role", use_container_width=True):
            _reset_interview()
            st.rerun()
    with col_r2:
        if st.button("Reset Role (Archive)", use_container_width=True, help="Archives current role in Supabase and clears workspace for a new JD"):
            _reset_role(sb_client)
            st.rerun()

# --- MAIN TABS ---
st.title("AI Voice Interview Coach")
tab_setup, tab_interview, tab_score, tab_bank = st.tabs(
    ["1. Setup & Company Research", "2. Voice Interview", "3. /10 Scorecard & Cost", "4. 📚 Answer Bank"]
)

# --- TAB 1: SETUP ---
with tab_setup:
    if sb_client:
        try:
            saved_roles = list_roles(sb_client)
            if saved_roles:
                with st.expander("🔄 Resume an Earlier Role for Re-Prep (Zero Cost)", expanded=False):
                    role_map = {
                        f"{r.get('role_title')} @ {r.get('company_name')} [{'Active' if r.get('is_active') else 'Archived'} | {(r.get('created_at') or '')[:10]}]": r["id"]
                        for r in saved_roles
                    }
                    chosen_role_label = st.selectbox("Select saved role", list(role_map.keys()), key="resume_role_select")
                    if st.button("Load Saved Role & Weak-Spot Focus", use_container_width=True):
                        _load_saved_role(sb_client, role_map[chosen_role_label])
                        st.success("Loaded saved role, JD, and prior weak spots! Review below or jump straight to Tab 2.")
                        st.rerun()
        except Exception as exc:
            st.caption(f"Saved roles unavailable: {exc}")
    col1, col2 = st.columns(2)
    with col1:
        company_name = st.text_input(
            "Company / Organization Name (optional)",
            placeholder="Leave blank to auto-detect from JD",
        )
        job_description = st.text_area(
            "Job Description *",
            value=st.session_state["jd"],
            height=220,
            placeholder="Paste the full job description here...",
        )
        additional_details = st.text_area(
            "Additional Details / Focus Areas",
            value=st.session_state["additional_details"],
            height=110,
            placeholder="e.g., Hiring Manager round, focus on B2B growth & pricing, 12 years experience...",
        )

    with col2:
        resume_file = st.file_uploader("Upload Resume (PDF or TXT)", type=["pdf", "txt"])
        extracted_from_file = extract_resume_text(resume_file) if resume_file else ""
        resume_text = st.text_area(
            "Resume Text *",
            value=extracted_from_file or st.session_state["resume_text"],
            height=300,
            placeholder="Upload a PDF above or paste your resume text here...",
        )

    if st.button("🔍 Research Company & Prepare Interview", type="primary", use_container_width=True):
        if not api_key:
            st.error("Please enter your Google AI Studio API Key in the sidebar.")
        elif not job_description.strip():
            st.error("Please paste the Job Description.")
        else:
            with st.spinner("Looking up live company context & building adaptive interview plan..."):
                try:
                    st.session_state["cost_tracker"] = CostTracker()
                    brief, sources, usage = generate_prep_brief(
                        api_key=api_key,
                        company_name=company_name,
                        job_description=job_description,
                        additional_details=additional_details,
                        resume_text=resume_text,
                    )
                    st.session_state["cost_tracker"].add_event("Company Prep", "gemini-3.5-flash-lite", usage)
                    st.session_state["brief"] = brief
                    st.session_state["grounding_sources"] = sources
                    st.session_state["jd"] = job_description
                    st.session_state["additional_details"] = additional_details
                    st.session_state["resume_text"] = resume_text

                    if sb_client:
                        try:
                            st.session_state["role_id"] = upsert_active_role(
                                client=sb_client,
                                company_name=brief.get("company_name", company_name or "Target Company"),
                                role_title=brief.get("role_title", "Target Role"),
                                job_description=job_description,
                                brief_json=brief,
                            )
                        except Exception as sb_exc:
                            st.warning(f"Brief ready, but Supabase role save failed: {sb_exc}")

                    _reset_interview()
                    st.success("Company brief & interview plan ready! Switch to Tab 2 to start.")
                except Exception as exc:
                    st.error(f"Prep failed: {exc}")

    if st.session_state["brief"]:
        brief = st.session_state["brief"]
        st.divider()
        st.subheader(f"Prepared Brief: {brief.get('role_title', 'Role')} @ {brief.get('company_name', 'Company')}")
        st.markdown(f"**Interviewer Persona:** {brief.get('interviewer_persona')}")
        st.markdown(f"**Company Context (Web-Grounded):** {brief.get('company_context')}")
        if st.session_state["grounding_sources"]:
            st.markdown("**Sources:** " + " · ".join(st.session_state["grounding_sources"]))

        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**Evaluation Rubric Categories**")
            for cat in brief.get("evaluation_categories", []):
                st.markdown(f"- **{cat.get('name')}** ({cat.get('weight')}): {cat.get('what_to_look_for')}")
        with c2:
            st.markdown("**Interview Plan & Resume Probes**")
            for p in brief.get("interview_plan", []):
                st.markdown(f"- {p}")
            for pr in brief.get("resume_probes", []):
                st.markdown(f"- *Probe:* {pr}")

        if st.session_state.get("role_progression"):
            prog = " → ".join(
                f"Attempt {p['attempt']}: **{p['score']}/10** ({p['signal']})"
                for p in st.session_state["role_progression"]
            )
            st.info(f"📈 **Score Progression for this Role:** {prog}")
        if st.session_state.get("prior_weak_spots"):
            st.warning(
                "**Targeted Re-Prep Active:** The interviewer will probe your previous gaps:\n"
                + "\n".join(f"- {w}" for w in st.session_state["prior_weak_spots"])
            )

        st.divider()
        st.subheader("🎤 'Tell Me About Yourself' (90-Second Pitch Prep)")
        if st.button("✨ Generate Tailored 'Tell Me About Yourself' Pitch"):
            if not api_key:
                st.error("Enter your Google AI Studio API Key in the sidebar.")
            else:
                with st.spinner("Crafting your 90-second pitch..."):
                    pitch, p_usage = generate_tmay_pitch(
                        api_key=api_key,
                        brief=brief,
                        job_description=st.session_state["jd"],
                        resume_text=st.session_state["resume_text"],
                    )
                    st.session_state["cost_tracker"].add_event("TMAY Pitch", "gemini-3.5-flash-lite", p_usage)
                    st.session_state["tmay_pitch"] = pitch
                    if voice_mode.startswith("Turn-Based"):
                        st.session_state["tmay_audio"] = synthesize_speech_bytes(pitch, tts_voice)
                    st.rerun()
        if st.session_state.get("tmay_pitch"):
            st.text_area("Sample Spoken Pitch (edit or practice aloud):", value=st.session_state["tmay_pitch"], height=140)
            if st.session_state.get("tmay_audio"):
                st.audio(st.session_state["tmay_audio"], format="audio/mp3")

# --- TAB 2: VOICE INTERVIEW ---
with tab_interview:
    if not st.session_state["brief"]:
        st.info("Complete **Step 1: Setup & Company Research** first to initialize the interviewer.")
    elif voice_mode.startswith("Turn-Based"):
        brief = st.session_state["brief"]
        state = st.session_state["adaptive_state"]
        running_usd = st.session_state["cost_tracker"].summary()["total_usd"]
        st.caption(
            f"Mode: Push-to-Talk | Topic: **{state['topic']}** | "
            f"Depth: **{state['depth']}** | Questions: **{state['count']}** | "
            f"Est. Spend So Far: **${running_usd:.4f}**"
        )

        if not st.session_state["interview_started"]:
            if st.button("▶️ Start Voice Interview", type="primary"):
                with st.spinner("Starting interview..."):
                    res, usage = run_interview_turn(
                        api_key=api_key,
                        brief=brief,
                        job_description=st.session_state["jd"],
                        additional_details=(st.session_state["additional_details"] + ("\nPRIOR INTERVIEW WEAK SPOTS TO RE-TEST: " + "; ".join(st.session_state["prior_weak_spots"]) if st.session_state.get("prior_weak_spots") else "")),
                        resume_text=st.session_state["resume_text"],
                        recent_turns=[],
                        compressed_summary="",
                        is_opening=True,
                    )
                    st.session_state["cost_tracker"].add_event("Voice Turn", "gemini-3.5-flash-lite", usage)
                    reply = res.get("interviewer_reply", "")
                    st.session_state["turns"].append({"role": "interviewer", "text": reply})
                    st.session_state["adaptive_state"] = {
                        "topic": res.get("current_topic", "Opening"),
                        "depth": res.get("depth_level", "surface"),
                        "count": res.get("questions_asked_count", 1),
                    }
                    st.session_state["current_audio"] = synthesize_speech_bytes(reply, tts_voice)
                    st.session_state["interview_started"] = True
                    st.rerun()
        else:
            for t in st.session_state["turns"]:
                with st.chat_message("assistant" if t["role"] == "interviewer" else "user"):
                    st.write(t["text"])

            # Zero-cost Answer Bank hint for the latest interviewer question
            if sb_client and st.session_state["turns"] and st.session_state["turns"][-1]["role"] == "interviewer":
                latest_q = st.session_state["turns"][-1]["text"]
                matches = find_similar_past_answers(
                    sb_client, latest_q, role_id=st.session_state.get("role_id"), limit=2
                )
                if matches:
                    with st.expander("💡 Best Past Answer(s) for Similar Question (from Answer Bank)"):
                        for m in matches:
                            st.markdown(f"**Past Q:** {m.get('question')} *(Score: {m.get('answer_score')}/10)*")
                            st.markdown(f"- **Your past answer:** {m.get('candidate_answer')}")
                            if m.get("stronger_version"):
                                st.markdown(f"- **Stronger rewrite:** {m.get('stronger_version')}")

            if st.session_state["current_audio"]:
                st.audio(st.session_state["current_audio"], format="audio/mp3", autoplay=True)

            if not st.session_state["interview_complete"]:
                audio_val = st.audio_input("🎤 Record your spoken response", key=f"mic_{len(st.session_state['turns'])}")
                text_fallback = st.text_input("Or type a response (optional fallback)", key=f"txt_{len(st.session_state['turns'])}")

                col_send, col_end = st.columns([3, 1])
                with col_send:
                    if st.button("Submit Answer", type="primary", use_container_width=True):
                        if not audio_val and not text_fallback.strip():
                            st.warning("Please record your voice or type a response.")
                        else:
                            with st.spinner("Listening, modulating follow-up & generating voice..."):
                                audio_bytes = audio_val.getvalue() if audio_val else None
                                recent, summary, comp_usage = compress_history_if_needed(
                                    api_key=api_key,
                                    turns=st.session_state["turns"],
                                    existing_summary=st.session_state["compressed_summary"],
                                )
                                if comp_usage:
                                    st.session_state["cost_tracker"].add_event(
                                        "Context Compression", "gemini-3.5-flash-lite", comp_usage
                                    )
                                st.session_state["compressed_summary"] = summary

                                res, turn_usage = run_interview_turn(
                                    api_key=api_key,
                                    brief=brief,
                                    job_description=st.session_state["jd"],
                                    additional_details=(st.session_state["additional_details"] + ("\nPRIOR INTERVIEW WEAK SPOTS TO RE-TEST: " + "; ".join(st.session_state["prior_weak_spots"]) if st.session_state.get("prior_weak_spots") else "")),
                                    resume_text=st.session_state["resume_text"],
                                    recent_turns=recent,
                                    compressed_summary=summary,
                                    audio_bytes=audio_bytes,
                                    user_text=text_fallback.strip() or None,
                                )
                                st.session_state["cost_tracker"].add_event(
                                    "Voice Turn", "gemini-3.5-flash-lite", turn_usage, has_audio=bool(audio_bytes)
                                )
                                cand_text = res.get("candidate_transcript") or text_fallback.strip()
                                ai_reply = res.get("interviewer_reply", "")
                                st.session_state["turns"].append({"role": "candidate", "text": cand_text})
                                st.session_state["turns"].append({"role": "interviewer", "text": ai_reply})
                                st.session_state["adaptive_state"] = {
                                    "topic": res.get("current_topic", "Follow-up"),
                                    "depth": res.get("depth_level", "probing"),
                                    "count": res.get("questions_asked_count", state["count"] + 1),
                                }
                                st.session_state["interview_complete"] = bool(res.get("interview_complete", False))
                                st.session_state["current_audio"] = synthesize_speech_bytes(ai_reply, tts_voice)
                                st.rerun()

                with col_end:
                    if st.button("🏁 End & Grade", use_container_width=True):
                        transcript = "\n".join(
                            f"{t['role'].upper()}: {t['text']}" for t in st.session_state["turns"]
                        )
                        with st.spinner(f"Grading interview with {grader_model}..."):
                            _finalize_and_save(sb_client, "push_to_talk", transcript, grader_model)
                        st.success("Scorecard & cost summary ready! Open Tab 3.")
            else:
                if st.button("📊 Generate / Refresh /10 Scorecard", type="primary"):
                    transcript = "\n".join(
                        f"{t['role'].upper()}: {t['text']}" for t in st.session_state["turns"]
                    )
                    with st.spinner(f"Grading interview with {grader_model}..."):
                        _finalize_and_save(sb_client, "push_to_talk", transcript, grader_model)
                    st.success("Scorecard ready! Open Tab 3.")
    else:
        brief = st.session_state["brief"]
        live_prompt = LIVE_SYSTEM_PROMPT_TEMPLATE.format(
            interviewer_persona=brief.get("interviewer_persona", "Senior Hiring Manager"),
            company_context=brief.get("company_context", ""),
            job_description=st.session_state["jd"],
            additional_details=st.session_state["additional_details"] or "None",
            resume_text=st.session_state["resume_text"] or "Not provided",
            plan_text="\n".join(brief.get("interview_plan", [])),
            probes_text="\n".join(brief.get("resume_probes", [])),
        )
        html_widget = build_live_voice_html(
            api_key=api_key,
            system_prompt=live_prompt,
            model_name=live_model,
            voice_name=live_voice_name,
        )
        components.html(html_widget, height=430)

        st.divider()
        live_transcript = st.text_area(
            "After clicking 'Stop Call' & 'Copy Transcript' above, paste your transcript here to grade:",
            height=160,
            placeholder="CANDIDATE: ...\nINTERVIEWER: ...\n\nESTIMATED_LIVE_COST_USD: $0.0000",
        )
        if st.button("🏁 Grade Live Interview", type="primary"):
            if not live_transcript.strip():
                st.warning("Please paste the transcript from the live session above.")
            else:
                cost_match = re.search(r"ESTIMATED_LIVE_COST_USD:\s*\$?([0-9.]+)", live_transcript)
                if cost_match:
                    st.session_state["cost_tracker"].add_manual_event(
                        "Live Audio", live_model, float(cost_match.group(1))
                    )
                with st.spinner(f"Grading interview with {grader_model}..."):
                    _finalize_and_save(sb_client, "live_audio", live_transcript, grader_model)
                st.success("Scorecard & cost summary ready! Open Tab 3.")

# --- TAB 3: SCORECARD & COST ---
with tab_score:
    sc = st.session_state["scorecard"]
    cost_summary = st.session_state["cost_tracker"].summary()

    if not sc:
        st.info("Finish an interview and click **End & Grade** to see your `/10` scorecard and exact session cost.")
        with st.expander("📋 Have a saved transcript? Paste it here to grade"):
            pasted_tx = st.text_area("Paste interview transcript", height=180, key="pasted_tx_tab3")
            if st.button("Grade Pasted Transcript", type="primary"):
                if not api_key:
                    st.error("Enter your Google AI Studio API Key in the sidebar.")
                elif not pasted_tx.strip():
                    st.warning("Paste your transcript above first.")
                else:
                    with st.spinner(f"Grading transcript with {grader_model}..."):
                        try:
                            _finalize_and_save(sb_client, "pasted_transcript", pasted_tx, grader_model)
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Grading failed: {exc}")
    else:
        col_a, col_b = st.columns([1, 2])
        with col_a:
            st.metric("Overall Rating", f"{sc.get('overall_score', 0)} / 10")
            st.markdown(f"**Hiring Signal:** `{sc.get('hiring_signal', 'N/A')}`")
        with col_b:
            st.markdown("**Executive Summary**")
            st.write(sc.get("executive_summary", ""))

        st.divider()
        st.subheader("💰 Exact Session Cost Breakdown (USD)")
        total_usd = cost_summary["total_usd"]
        actual_billed = 0.0 if is_free_tier else total_usd
        m1, m2, m3 = st.columns(3)
        m1.metric("Actual Billed", f"${actual_billed:.4f}", "Free Tier" if is_free_tier else "Paid Tier")
        m2.metric("Pay-as-you-go Equivalent", f"${total_usd:.4f}")
        m3.metric(
            "Total Tokens",
            f"{cost_summary['total_input_tokens'] + cost_summary['total_audio_tokens'] + cost_summary['total_output_tokens']:,}",
        )
        if cost_summary["by_stage"]:
            stage_rows = [
                {"Stage": stage, "Pay-as-you-go Cost (USD)": f"${amt:.5f}"}
                for stage, amt in cost_summary["by_stage"].items()
            ]
            st.table(stage_rows)

        st.divider()
        st.subheader("Category-Wise Scores (/10)")
        for cat in sc.get("category_scores", []):
            score_val = float(cat.get("score", 0))
            st.markdown(f"**{cat.get('category')} — {score_val:.1f} / 10**")
            st.progress(min(max(score_val / 10.0, 0.0), 1.0))
            st.caption(cat.get("feedback", ""))

        st.divider()
        c_str, c_imp = st.columns(2)
        with c_str:
            st.subheader("Top Strengths")
            for s in sc.get("top_strengths", []):
                st.markdown(f"- {s}")
        with c_imp:
            st.subheader("Areas for Improvement")
            for imp in sc.get("areas_for_improvement", []):
                st.markdown(f"- {imp}")

        if sc.get("qa_evaluations"):
            st.divider()
            st.subheader("Per-Question Breakdown & Stronger Answers (Saved to Answer Bank)")
            for qa in sc["qa_evaluations"]:
                with st.expander(f"[{qa.get('topic', 'Topic')}] {qa.get('question')} — {qa.get('score', '-')}/10"):
                    st.markdown(f"**Your answer:** {qa.get('candidate_answer')}")
                    st.markdown(f"**What was missing:** {qa.get('what_was_missing')}")
                    st.markdown(f"**Stronger spoken version:** {qa.get('stronger_version')}")

        st.divider()
        st.subheader("📚 Free Learning Resources for Your Gaps")
        if st.button("🔍 Find Free Learning Resources", use_container_width=True):
            if not api_key:
                st.error("Enter your Google AI Studio API Key in the sidebar.")
            else:
                with st.spinner("Searching for free articles, guides & talks..."):
                    try:
                        b = st.session_state["brief"] or {}
                        res_md, res_sources, res_usage = fetch_learning_resources(
                            api_key=api_key,
                            role_title=b.get("role_title", "Target Role"),
                            company_name=b.get("company_name", "Target Company"),
                            areas_for_improvement=sc.get("areas_for_improvement", []),
                        )
                        st.session_state["cost_tracker"].add_event("Learning Resources", "gemini-3.5-flash-lite", res_usage)
                        st.session_state["learning_resources"] = {"markdown": res_md, "sources": res_sources}
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Could not fetch learning resources: {exc}")

        if st.session_state.get("learning_resources"):
            lr = st.session_state["learning_resources"]
            st.markdown(lr.get("markdown", ""))
            if lr.get("sources"):
                st.markdown("**Verified Free Links:** " + " · ".join(lr["sources"]))

        md_report = _scorecard_to_markdown(sc, st.session_state["brief"] or {}, cost_summary, is_free_tier)
        st.download_button(
            "⬇️ Download Scorecard (.md)",
            data=md_report,
            file_name="interview_scorecard.md",
            mime="text/markdown",
        )

# --- TAB 4: ANSWER BANK ---
with tab_bank:
    st.subheader("📚 Reusable Answer Bank (Active & Archived Roles)")
    if not sb_client:
        st.info("Connect your free **Supabase** project in the sidebar (and run `supabase_schema.sql` once) to store and reuse your best past answers.")
    else:
        try:
            roles = list_roles(sb_client)
            role_options = {"All Roles (Active + Archived)": None}
            for r in roles:
                status = "Active" if r.get("is_active") else "Archived"
                label = f"{r.get('role_title')} @ {r.get('company_name')} [{status}]"
                role_options[label] = r["id"]

            f1, f2 = st.columns([2, 2])
            with f1:
                selected_label = st.selectbox("Filter by Role", list(role_options.keys()))
            with f2:
                search_q = st.text_input("Search questions, topics, or keywords", placeholder="e.g., pricing, retention, conflict...")

            rows = fetch_qa_bank(sb_client, role_id=role_options[selected_label], search_query=search_q)
            if not rows:
                st.caption("No saved Q&A responses match this filter yet. Complete an interview to populate your Answer Bank!")
            else:
                for row in rows:
                    role_meta = row.get("interview_roles") or {}
                    role_tag = f"{role_meta.get('role_title', 'Role')} @ {role_meta.get('company_name', 'Company')}"
                    with st.expander(f"⭐ {row.get('answer_score', '-')}/10 | [{row.get('topic', 'General')}] {row.get('question')} ({role_tag})"):
                        st.markdown(f"**Your Answer:** {row.get('candidate_answer')}")
                        if row.get("what_was_missing"):
                            st.markdown(f"**Critique:** {row.get('what_was_missing')}")
                        if row.get("stronger_version"):
                            st.markdown(f"**Stronger Reusable Version:** {row.get('stronger_version')}")
        except Exception as exc:
            st.error(f"Could not load Answer Bank from Supabase: {exc}")
