"""Core engine for Company Prep, Turn-Based Adaptive Voice Interview, TTS, and Final Grading."""

import asyncio
import io
import json
import re
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

import edge_tts
from google import genai
from google.genai import types
from pypdf import PdfReader

from src.prompts import (
    FINAL_GRADING_PROMPT,
    LEARNING_RESOURCES_PROMPT,
    PREP_BRIEF_PROMPT,
    TMAY_PITCH_PROMPT,
    SUMMARY_COMPRESSION_PROMPT,
    TURN_INTERVIEWER_SYSTEM_PROMPT,
)


def extract_resume_text(uploaded_file) -> str:
    """Extract plain text from an uploaded PDF or TXT resume."""
    if uploaded_file is None:
        return ""
    name = (uploaded_file.name or "").lower()
    raw = uploaded_file.read()
    if name.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(raw))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n".join(pages).strip()
    return raw.decode("utf-8", errors="ignore").strip()


def _parse_json_response(text: str) -> Dict[str, Any]:
    """Extract and parse JSON from a model response, stripping markdown code fences."""
    cleaned = (text or "").strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    else:
        brace_match = re.search(r"\{[\s\S]*\}", cleaned)
        if brace_match:
            cleaned = brace_match.group(0)
    return json.loads(cleaned)


def _format_brief_fields(brief: Dict[str, Any]) -> Tuple[str, str, str]:
    categories_text = "\n".join(
        f"- {c.get('name')} ({c.get('weight', '')}): {c.get('what_to_look_for', '')}"
        for c in brief.get("evaluation_categories", [])
    )
    probes_text = "\n".join(f"- {p}" for p in brief.get("resume_probes", []))
    plan_text = "\n".join(f"- {step}" for step in brief.get("interview_plan", []))
    return categories_text, probes_text, plan_text


def generate_prep_brief(
    api_key: str,
    company_name: str,
    job_description: str,
    additional_details: str,
    resume_text: str,
    model: str = "gemini-3.5-flash-lite",
) -> Tuple[Dict[str, Any], List[str], Any]:
    """Run Pass 1: Web-grounded company research + interviewer persona & rubric."""
    client = genai.Client(api_key=api_key)
    prompt = PREP_BRIEF_PROMPT.format(
        company_name=company_name.strip() or "Infer from Job Description",
        job_description=job_description.strip(),
        additional_details=additional_details.strip() or "None provided",
        resume_text=resume_text.strip() or "Not provided",
    )

    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.3,
        ),
    )

    sources: List[str] = []
    try:
        candidates = response.candidates or []
        if candidates and candidates[0].grounding_metadata:
            chunks = candidates[0].grounding_metadata.grounding_chunks or []
            for ch in chunks:
                if ch.web and ch.web.uri:
                    title = ch.web.title or ch.web.uri
                    sources.append(f"[{title}]({ch.web.uri})")
    except Exception:
        pass

    brief = _parse_json_response(response.text)
    return brief, list(dict.fromkeys(sources))[:6], getattr(response, "usage_metadata", None)


def compress_history_if_needed(
    api_key: str,
    turns: List[Dict[str, str]],
    existing_summary: str,
    model: str = "gemini-3.5-flash-lite",
) -> Tuple[List[Dict[str, str]], str, Any]:
    """Sliding context window: summarize turns older than the most recent 4 exchanges."""
    if len(turns) <= 8:
        return turns, existing_summary, None

    to_compress = turns[:-6]
    recent = turns[-6:]
    formatted = "\n".join(
        f"{t['role'].upper()}: {t['text']}" for t in to_compress
    )
    if existing_summary:
        formatted = f"Previous summary:\n{existing_summary}\n\nNewer turns:\n{formatted}"

    client = genai.Client(api_key=api_key)
    resp = client.models.generate_content(
        model=model,
        contents=SUMMARY_COMPRESSION_PROMPT.format(earlier_turns=formatted),
        config=types.GenerateContentConfig(temperature=0.2),
    )
    return recent, (resp.text or "").strip(), getattr(resp, "usage_metadata", None)


def run_interview_turn(
    api_key: str,
    brief: Dict[str, Any],
    job_description: str,
    additional_details: str,
    resume_text: str,
    recent_turns: List[Dict[str, str]],
    compressed_summary: str,
    audio_bytes: Optional[bytes] = None,
    audio_mime: str = "audio/wav",
    user_text: Optional[str] = None,
    is_opening: bool = False,
    model: str = "gemini-3.5-flash-lite",
) -> Tuple[Dict[str, Any], Any]:
    """Run one adaptive interviewer turn (accepts native audio bytes or text)."""
    client = genai.Client(api_key=api_key)
    categories_text, probes_text, plan_text = _format_brief_fields(brief)

    system_prompt = TURN_INTERVIEWER_SYSTEM_PROMPT.format(
        interviewer_persona=brief.get("interviewer_persona", "Senior Hiring Manager"),
        company_context=brief.get("company_context", ""),
        job_description=job_description.strip(),
        additional_details=additional_details.strip() or "None",
        resume_text=resume_text.strip() or "Not provided",
        categories_text=categories_text,
        probes_text=probes_text,
        plan_text=plan_text,
    )

    history_block = ""
    if compressed_summary:
        history_block += f"EARLIER CONVERSATION SUMMARY:\n{compressed_summary}\n\n"
    if recent_turns:
        history_block += "RECENT EXCHANGES:\n" + "\n".join(
            f"{t['role'].upper()}: {t['text']}" for t in recent_turns
        )

    parts: List[Any] = []
    if is_opening:
        parts.append(
            "Start the interview now. Greet the candidate warmly as the interviewer, briefly mention the role/company, and ask your opening question."
        )
    else:
        if history_block:
            parts.append(history_block)
        if audio_bytes:
            parts.append(
                "Listen to the candidate's spoken answer below, transcribe it accurately into `candidate_transcript`, and deliver your adaptive follow-up or next question."
            )
            parts.append(types.Part.from_bytes(data=audio_bytes, mime_type=audio_mime))
        elif user_text:
            parts.append(f"Candidate's latest response:\n{user_text}")

    response = client.models.generate_content(
        model=model,
        contents=parts,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            response_mime_type="application/json",
            temperature=0.5,
        ),
    )
    return _parse_json_response(response.text), getattr(response, "usage_metadata", None)


async def _edge_tts_async(text: str, voice: str) -> bytes:
    communicate = edge_tts.Communicate(text, voice)
    buffer = io.BytesIO()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            buffer.write(chunk["data"])
    return buffer.getvalue()


def synthesize_speech_bytes(text: str, voice: str = "en-US-AndrewNeural") -> bytes:
    """Convert interviewer reply to MP3 bytes using free Microsoft Edge neural TTS."""
    if not text.strip():
        return b""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor() as pool:
            return pool.submit(asyncio.run, _edge_tts_async(text, voice)).result()
    return asyncio.run(_edge_tts_async(text, voice))


def grade_interview(
    api_key: str,
    brief: Dict[str, Any],
    job_description: str,
    additional_details: str,
    resume_text: str,
    transcript_text: str,
    grader_model: str = "gemini-3.5-flash-lite",
) -> Tuple[Dict[str, Any], Any]:
    """Run Pass 2: Final /10 overall, category-wise, and per-Q&A evaluation."""
    client = genai.Client(api_key=api_key)
    categories_text, _, _ = _format_brief_fields(brief)

    prompt = FINAL_GRADING_PROMPT.format(
        company_name=brief.get("company_name", "Target Company"),
        company_context=brief.get("company_context", ""),
        job_description=job_description.strip(),
        additional_details=additional_details.strip() or "None",
        resume_text=resume_text.strip() or "Not provided",
        categories_text=categories_text,
        transcript=transcript_text.strip(),
    )

    response = client.models.generate_content(
        model=grader_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.2,
        ),
    )
    return _parse_json_response(response.text), getattr(response, "usage_metadata", None)


def _verify_and_resolve_url(url: str) -> Optional[str]:
    """Verify URL returns HTTP < 400 and resolve redirects."""
    if not url or not url.startswith("http"):
        return None
    headers = {"User-Agent": "Mozilla/5.0 (compatible; InterviewPrepBot/1.0)"}
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(url, headers=headers, method=method)
            with urllib.request.urlopen(req, timeout=4) as resp:
                if resp.status < 400:
                    return resp.geturl()
        except Exception:
            continue
    return None


def generate_tmay_pitch(
    api_key: str,
    brief: Dict[str, Any],
    job_description: str,
    resume_text: str,
    model: str = "gemini-3.5-flash-lite",
) -> Tuple[str, Any]:
    """Generate a tailored 90-second 'Tell Me About Yourself' spoken pitch."""
    client = genai.Client(api_key=api_key)
    prompt = TMAY_PITCH_PROMPT.format(
        company_name=brief.get("company_name", "Target Company"),
        company_context=brief.get("company_context", ""),
        role_title=brief.get("role_title", "Target Role"),
        job_description=job_description[:2500].strip(),
        resume_text=resume_text[:3000].strip() or "Not provided",
    )
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.4),
    )
    return (response.text or "").strip(), getattr(response, "usage_metadata", None)


def fetch_learning_resources(
    api_key: str,
    role_title: str,
    company_name: str,
    areas_for_improvement: List[str],
    model: str = "gemini-3.5-flash-lite",
) -> Tuple[str, List[str], Any]:
    """Use Google Search grounding + live HTTP verification to return working, current free resources."""
    client = genai.Client(api_key=api_key)
    areas_text = "\n".join(f"- {a}" for a in areas_for_improvement)
    prompt = LEARNING_RESOURCES_PROMPT.format(
        role_title=role_title or "Target Role",
        company_name=company_name or "Target Company",
        areas_text=areas_text,
    )
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.3,
        ),
    )
    verified_sources: List[str] = []
    seen_urls = set()
    try:
        candidates = response.candidates or []
        if candidates and candidates[0].grounding_metadata:
            chunks = candidates[0].grounding_metadata.grounding_chunks or []
            for ch in chunks:
                if ch.web and ch.web.uri:
                    resolved = _verify_and_resolve_url(ch.web.uri)
                    if resolved and resolved not in seen_urls:
                        seen_urls.add(resolved)
                        title = (ch.web.title or resolved).replace("[", "").replace("]", "")
                        verified_sources.append(f"[{title}]({resolved})")
    except Exception:
        pass
    return (response.text or "").strip(), verified_sources[:8], getattr(response, "usage_metadata", None)
