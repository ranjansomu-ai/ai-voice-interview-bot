"""Streamlit AI Voice Interview Prep Bot."""

import streamlit as st
import streamlit.components.v1 as components

from src.interview_engine import (
    compress_history_if_needed,
    extract_resume_text,
    generate_prep_brief,
    grade_interview,
    run_interview_turn,
    synthesize_speech_bytes,
)
from src.live_voice import build_live_voice_html
from src.prompts import LIVE_SYSTEM_PROMPT_TEMPLATE

st.set_page_config(
    page_title="AI Voice Interview Prep Bot",
    page_icon="🎙️",
    layout="wide",
)


def _init_state():
    defaults = {
        "brief": None,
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
    ]:
        st.session_state[k] = [] if k == "turns" else ("" if k == "compressed_summary" else False if "interview" in k else None)
    st.session_state["adaptive_state"] = {"topic": "Opening", "depth": "surface", "count": 0}


def _scorecard_to_markdown(scorecard: dict, brief: dict) -> str:
    lines = [
        f"# Interview Scorecard — {brief.get('company_name', 'Target Company')}",
        f"**Overall Score:** {scorecard.get('overall_score', 'N/A')} / 10",
        f"**Hiring Signal:** {scorecard.get('hiring_signal', 'N/A')}",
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
    lines.append("\n## Rewritten Stronger Answers")
    for r in scorecard.get("rewritten_answers", []):
        lines.append(f"### Q: {r.get('question')}")
        lines.append(f"- **What was missing:** {r.get('what_was_missing')}")
        lines.append(f"- **Stronger version:** {r.get('stronger_version')}\n")
    return "\n".join(lines)


_init_state()

# --- SIDEBAR ---
with st.sidebar:
    st.title("🎙️ Voice Interview Bot")
    api_key = st.text_input(
        "Google AI Studio API Key",
        type="password",
        help="Get a free API key at https://aistudio.google.com/apikey",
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
            "Uses native Gemini 2.5 Flash audio input + free `edge-tts` neural voice."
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
        ["gemini-2.5-pro", "gemini-2.5-flash"],
        help="Both are free-tier eligible on Google AI Studio. Pro gives deeper rubric grading.",
    )

    if st.button("Reset Interview Session", use_container_width=True):
        _reset_interview()
        st.rerun()

# --- MAIN TABS ---
st.title("AI Voice Interview Coach")
tab_setup, tab_interview, tab_score = st.tabs(
    ["1. Setup & Company Research", "2. Voice Interview", "3. /10 Scorecard"]
)

# --- TAB 1: SETUP ---
with tab_setup:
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
                    brief, sources = generate_prep_brief(
                        api_key=api_key,
                        company_name=company_name,
                        job_description=job_description,
                        additional_details=additional_details,
                        resume_text=resume_text,
                    )
                    st.session_state["brief"] = brief
                    st.session_state["grounding_sources"] = sources
                    st.session_state["jd"] = job_description
                    st.session_state["additional_details"] = additional_details
                    st.session_state["resume_text"] = resume_text
                    _reset_interview()
                    st.success("Company brief & interview plan ready! Switch to Tab 2 to start.")
                except Exception as exc:
                    st.error(f"Prep failed: {exc}")

    if st.session_state["brief"]:
        brief = st.session_state["brief"]
        st.divider()
        st.subheader(f"Prepared Brief: {brief.get('company_name', 'Target Company')}")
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

# --- TAB 2: VOICE INTERVIEW ---
with tab_interview:
    if not st.session_state["brief"]:
        st.info("Complete **Step 1: Setup & Company Research** first to initialize the interviewer.")
    elif voice_mode.startswith("Turn-Based"):
        brief = st.session_state["brief"]
        state = st.session_state["adaptive_state"]
        st.caption(
            f"Mode: Push-to-Talk | Topic: **{state['topic']}** | "
            f"Depth: **{state['depth']}** | Questions Asked: **{state['count']}**"
        )

        if not st.session_state["interview_started"]:
            if st.button("▶️ Start Voice Interview", type="primary"):
                with st.spinner("Starting interview..."):
                    res = run_interview_turn(
                        api_key=api_key,
                        brief=brief,
                        job_description=st.session_state["jd"],
                        additional_details=st.session_state["additional_details"],
                        resume_text=st.session_state["resume_text"],
                        recent_turns=[],
                        compressed_summary="",
                        is_opening=True,
                    )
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
                                recent, summary = compress_history_if_needed(
                                    api_key=api_key,
                                    turns=st.session_state["turns"],
                                    existing_summary=st.session_state["compressed_summary"],
                                )
                                st.session_state["compressed_summary"] = summary

                                res = run_interview_turn(
                                    api_key=api_key,
                                    brief=brief,
                                    job_description=st.session_state["jd"],
                                    additional_details=st.session_state["additional_details"],
                                    resume_text=st.session_state["resume_text"],
                                    recent_turns=recent,
                                    compressed_summary=summary,
                                    audio_bytes=audio_bytes,
                                    user_text=text_fallback.strip() or None,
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
                            st.session_state["scorecard"] = grade_interview(
                                api_key=api_key,
                                brief=brief,
                                job_description=st.session_state["jd"],
                                additional_details=st.session_state["additional_details"],
                                resume_text=st.session_state["resume_text"],
                                transcript_text=transcript,
                                grader_model=grader_model,
                            )
                            st.session_state["interview_complete"] = True
                        st.success("Scorecard generated! Open Tab 3 to view your /10 rating.")
            else:
                if st.button("📊 Generate / Refresh /10 Scorecard", type="primary"):
                    transcript = "\n".join(
                        f"{t['role'].upper()}: {t['text']}" for t in st.session_state["turns"]
                    )
                    with st.spinner(f"Grading interview with {grader_model}..."):
                        st.session_state["scorecard"] = grade_interview(
                            api_key=api_key,
                            brief=brief,
                            job_description=st.session_state["jd"],
                            additional_details=st.session_state["additional_details"],
                            resume_text=st.session_state["resume_text"],
                            transcript_text=transcript,
                            grader_model=grader_model,
                        )
                    st.success("Scorecard ready! Open Tab 3.")
    else:
        # LIVE CONTINUOUS AUDIO MODE
        brief = st.session_state["brief"]
        categories_text = "\n".join(
            f"- {c.get('name')}: {c.get('what_to_look_for')}"
            for c in brief.get("evaluation_categories", [])
        )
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
            placeholder="CANDIDATE: ...\nINTERVIEWER: ...",
        )
        if st.button("🏁 Grade Live Interview", type="primary"):
            if not live_transcript.strip():
                st.warning("Please paste the transcript from the live session above.")
            else:
                with st.spinner(f"Grading interview with {grader_model}..."):
                    st.session_state["scorecard"] = grade_interview(
                        api_key=api_key,
                        brief=brief,
                        job_description=st.session_state["jd"],
                        additional_details=st.session_state["additional_details"],
                        resume_text=st.session_state["resume_text"],
                        transcript_text=live_transcript,
                        grader_model=grader_model,
                    )
                st.success("Scorecard generated! Open Tab 3 to view your /10 rating.")

# --- TAB 3: SCORECARD ---
with tab_score:
    sc = st.session_state["scorecard"]
    if not sc:
        st.info("Finish an interview and click **End & Grade** to see your `/10` scorecard.")
    else:
        col_a, col_b = st.columns([1, 2])
        with col_a:
            st.metric("Overall Rating", f"{sc.get('overall_score', 0)} / 10")
            st.markdown(f"**Hiring Signal:** `{sc.get('hiring_signal', 'N/A')}`")
        with col_b:
            st.markdown("**Executive Summary**")
            st.write(sc.get("executive_summary", ""))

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

        if sc.get("rewritten_answers"):
            st.divider()
            st.subheader("How to Upgrade Your Weakest Answers")
            for rw in sc["rewritten_answers"]:
                with st.expander(f"Question: {rw.get('question')}"):
                    st.markdown(f"**What was missing:** {rw.get('what_was_missing')}")
                    st.markdown(f"**Stronger spoken version:** {rw.get('stronger_version')}")

        md_report = _scorecard_to_markdown(sc, st.session_state["brief"] or {})
        st.download_button(
            "⬇️ Download Scorecard (.md)",
            data=md_report,
            file_name="interview_scorecard.md",
            mime="text/markdown",
        )
