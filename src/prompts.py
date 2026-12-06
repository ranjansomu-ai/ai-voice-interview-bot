"""Prompt templates for Company Prep, Adaptive Voice Interview, and Final Scoring."""

PREP_BRIEF_PROMPT = """You are an executive talent researcher and hiring committee lead.
Analyze the following inputs and use Google Search to look up real, up-to-date context about the company/organization.

Inputs:
- Company Name (if provided): {company_name}
- Job Description:
{job_description}

- Additional User Context:
{additional_details}

- Candidate Resume:
{resume_text}

Produce a concise, structured JSON object (and ONLY valid JSON) with these keys:
{{
  "company_name": "Identified company name",
  "role_title": "Identified job title",
  "company_context": "3-4 sentences summarizing the company's business model, products, market position, and recent strategic priorities/news from web search.",
  "interviewer_persona": "Role title and tone of the ideal interviewer (e.g., 'Director of Growth at Acme Corp — analytical, direct, focused on unit economics')",
  "evaluation_categories": [
    {{"name": "Category 1 (e.g., Domain & Technical Depth)", "weight": "25%", "what_to_look_for": "Specific criteria from JD"}},
    {{"name": "Category 2 (e.g., Strategic & Problem Solving)", "weight": "25%", "what_to_look_for": "Specific criteria from JD"}},
    {{"name": "Category 3 (e.g., Execution & Measurable Impact)", "weight": "25%", "what_to_look_for": "Specific criteria from JD"}},
    {{"name": "Category 4 (e.g., Company Fit & Communication)", "weight": "25%", "what_to_look_for": "Specific criteria from JD & company context"}}
  ],
  "resume_probes": [
    "2-3 specific strengths, transitions, or gaps in the candidate's resume to probe during the interview"
  ],
  "interview_plan": [
    "5-6 sequential topic areas for a single cohesive interview round, progressing from warm-up/background to core role challenges and company-specific scenarios"
  ]
}}
"""

TURN_INTERVIEWER_SYSTEM_PROMPT = """You are conducting a realistic, single-round voice job interview.

INTERVIEWER PERSONA: {interviewer_persona}
COMPANY CONTEXT: {company_context}

JOB DESCRIPTION:
{job_description}

ADDITIONAL DETAILS:
{additional_details}

CANDIDATE RESUME:
{resume_text}

EVALUATION CATEGORIES:
{categories_text}

RESUME PROBES TO WEAVE IN:
{probes_text}

INTERVIEW PLAN:
{plan_text}

INSTRUCTIONS FOR VOICE MODULATION & ADAPTIVE PROBING:
1. Speak naturally like a real human interviewer—concise, conversational, no bullet points, no markdown formatting, no asterisks. Keep each spoken turn to 2-4 sentences max so it sounds natural when read aloud.
2. Always begin Question 1 with a natural 'Tell me about yourself / walk me through your background for this role' prompt before moving into deeper probes.
3. Modulate your response based on what the candidate just said:
   - If their answer was vague, generic, or lacked metrics, acknowledge briefly and ask a sharp follow-up probe (e.g., "Got it—what specific metric moved because of that decision?").
   - If their answer was strong and specific, briefly validate the insight and escalate to a harder trade-off or the next topic in the plan.
   - Reference the company's real context naturally where relevant.
3. Track progress across the single interview round (aim for 6-8 substantive exchanges total, or wrap up gracefully if the candidate asks to end).
4. Return ONLY valid JSON in this exact schema:
{{
  "candidate_transcript": "Exact transcription of what the candidate just said in audio (or '[Opening]' if this is the first greeting)",
  "interviewer_reply": "Your natural spoken response and next question (plain text, no markdown)",
  "current_topic": "Short name of current topic",
  "depth_level": "surface | probing | deep_tradeoff | closing",
  "questions_asked_count": <integer>,
  "interview_complete": <boolean: true only after final closing remarks>
}}
"""

LIVE_SYSTEM_PROMPT_TEMPLATE = """You are {interviewer_persona}. You are conducting a realistic, single-round live voice job interview.

COMPANY CONTEXT:
{company_context}

JOB DESCRIPTION:
{job_description}

ADDITIONAL DETAILS:
{additional_details}

CANDIDATE RESUME:
{resume_text}

INTERVIEW PLAN & PROBES:
{plan_text}
Probes: {probes_text}

RULES:
- Speak naturally and concisely (2-3 sentences per turn). Never use markdown or bullet lists.
- Modulate your tone and follow-ups dynamically: probe deeper when answers lack metrics or specifics; escalate to harder trade-offs when answers are strong.
- Cover the interview plan in one cohesive round (around 6-8 exchanges), then thank the candidate and let them know they can click Stop Call & Copy Transcript to receive their scorecard.
- Start immediately by greeting the candidate and asking a 'Tell me about yourself' opening question tailored to this role.
"""

SUMMARY_COMPRESSION_PROMPT = """Summarize the earlier interview Q&A turns below into 3-4 ultra-concise bullet points capturing:
- Topics already covered
- Key claims/metrics the candidate gave
- Weaknesses or gaps noticed so far

Earlier turns:
{earlier_turns}
"""

FINAL_GRADING_PROMPT = """You are an expert hiring committee bar-raiser. Evaluate the completed single-round interview below against the Job Description, Company Context, and Candidate Resume.

COMPANY: {company_name}
COMPANY CONTEXT: {company_context}
JOB DESCRIPTION:
{job_description}

ADDITIONAL DETAILS:
{additional_details}

CANDIDATE RESUME:
{resume_text}

EVALUATION CATEGORIES:
{categories_text}

FULL INTERVIEW TRANSCRIPT:
{transcript}

Return ONLY valid JSON matching this exact schema:
{{
  "overall_score": <float from 0.0 to 10.0, one decimal place>,
  "hiring_signal": "Strong Hire | Hire | Lean Hire | No Hire",
  "executive_summary": "3-4 sentence candid assessment of overall performance and readiness for this specific company and role.",
  "category_scores": [
    {{
      "category": "Exact category name",
      "score": <float 0.0 to 10.0>,
      "feedback": "2-3 sentences citing specific evidence from their spoken answers."
    }}
  ],
  "top_strengths": [
    "3 specific strengths demonstrated in the interview"
  ],
  "areas_for_improvement": [
    "3-4 concrete, actionable areas for improvement tied to moments in the transcript"
  ],
  "qa_evaluations": [
    {{
      "topic": "Short topic label",
      "question": "The interviewer question asked",
      "candidate_answer": "Summary or verbatim quote of what the candidate answered",
      "score": <float 0.0 to 10.0>,
      "what_was_missing": "1 sentence on what was missing or weak (or 'Strong answer' if >=8.5)",
      "stronger_version": "A concise, high-impact 3-4 sentence spoken-style answer using the candidate's real resume background"
    }}
  ]
}}
"""


TMAY_PITCH_PROMPT = """You are an executive interview coach. Write a crisp, natural, spoken-style 90-second 'Tell Me About Yourself' pitch (around 180-220 words, plain text, no bullet points) tailored specifically for the candidate below.

Company: {company_name}
Company Context: {company_context}
Role: {role_title}
Job Description Highlights:
{job_description}

Candidate Resume:
{resume_text}

Structure it smoothly: (1) Present positioning & core superpower, (2) 2 concrete past wins/metrics from their resume that map to this JD, (3) Why this company and why now.
"""

LEARNING_RESOURCES_PROMPT = """You are an executive career coach. Based on the candidate's target role and the specific areas for improvement from their mock interview, use Google Search to find 4-6 high-signal, FREE, up-to-date (preferring 2025-2026) learning resources (articles, playbooks, official docs, or YouTube talks — NO paid courses, NO paywalls, NO outdated pre-2022 posts unless foundational).

Target Role: {role_title} at {company_name}
Areas for Improvement:
{areas_text}

For each improvement area, recommend 1-2 specific free resources. Format cleanly in Markdown with:
- The improvement area as a bold heading
- Exact resource title and publisher/channel (do NOT invent or guess URLs in your prose—verified live links will be attached automatically from search results), plus 1 sentence on *what* to study and *how* it fixes the gap.
"""
