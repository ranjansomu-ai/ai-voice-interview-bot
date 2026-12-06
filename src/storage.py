"""Supabase persistence for Archive-and-Switch roles and reusable Q&A Answer Bank."""

import hashlib
import re
from typing import Any, Dict, List, Optional

from supabase import Client, create_client

STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", "of",
    "with", "by", "from", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "could", "should",
    "can", "you", "your", "me", "my", "we", "our", "this", "that", "how", "what",
    "why", "when", "where", "which", "who", "tell", "about", "describe", "explain",
}


def get_supabase_client(url: str, key: str) -> Optional[Client]:
    if not url or not key:
        return None
    return create_client(url.strip(), key.strip())


def _make_role_key(company_name: str, role_title: str, jd: str) -> str:
    base = f"{company_name.strip().lower()}|{role_title.strip().lower()}|{jd[:300].strip().lower()}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:20]


def upsert_active_role(
    client: Client,
    company_name: str,
    role_title: str,
    job_description: str,
    brief_json: Dict[str, Any],
) -> str:
    """Create or activate a role record in Supabase and return its UUID."""
    role_key = _make_role_key(company_name, role_title, job_description)
    existing = client.table("interview_roles").select("id").eq("role_key", role_key).execute()
    if existing.data:
        role_id = existing.data[0]["id"]
        client.table("interview_roles").update({"is_active": True, "brief_json": brief_json}).eq("id", role_id).execute()
        return role_id

    inserted = (
        client.table("interview_roles")
        .insert(
            {
                "role_key": role_key,
                "company_name": company_name,
                "role_title": role_title,
                "job_description": job_description,
                "brief_json": brief_json,
                "is_active": True,
            }
        )
        .execute()
    )
    return inserted.data[0]["id"]


def archive_active_roles(client: Client) -> None:
    """Archive all currently active roles (Archive & Switch)."""
    client.table("interview_roles").update({"is_active": False}).eq("is_active", True).execute()


def list_roles(client: Client) -> List[Dict[str, Any]]:
    res = client.table("interview_roles").select("*").order("created_at", desc=True).execute()
    return res.data or []


def save_completed_session(
    client: Client,
    role_id: str,
    mode: str,
    scorecard: Dict[str, Any],
    cost_summary: Dict[str, Any],
) -> str:
    """Save session scorecard, cost breakdown, and individual Q&A evaluations to Supabase."""
    session_res = (
        client.table("interview_sessions")
        .insert(
            {
                "role_id": role_id,
                "mode": mode,
                "overall_score": scorecard.get("overall_score"),
                "hiring_signal": scorecard.get("hiring_signal"),
                "scorecard_json": scorecard,
                "cost_json": cost_summary,
            }
        )
        .execute()
    )
    session_id = session_res.data[0]["id"]

    qa_rows = []
    for item in scorecard.get("qa_evaluations", []):
        q = (item.get("question") or "").strip()
        ans = (item.get("candidate_answer") or "").strip()
        if not q or not ans:
            continue
        qa_rows.append(
            {
                "session_id": session_id,
                "role_id": role_id,
                "topic": item.get("topic", "General"),
                "question": q,
                "candidate_answer": ans,
                "answer_score": item.get("score"),
                "what_was_missing": item.get("what_was_missing", ""),
                "stronger_version": item.get("stronger_version", ""),
            }
        )

    if qa_rows:
        client.table("qa_bank").insert(qa_rows).execute()
    return session_id


def fetch_qa_bank(
    client: Client,
    role_id: Optional[str] = None,
    search_query: str = "",
    limit: int = 50,
) -> List[Dict[str, Any]]:
    q = client.table("qa_bank").select("*, interview_roles(company_name, role_title, is_active)")
    if role_id:
        q = q.eq("role_id", role_id)
    res = q.order("answer_score", desc=True).order("created_at", desc=True).limit(limit).execute()
    rows = res.data or []
    if search_query.strip():
        needle = search_query.strip().lower()
        rows = [
            r
            for r in rows
            if needle in (r.get("question") or "").lower()
            or needle in (r.get("topic") or "").lower()
            or needle in (r.get("candidate_answer") or "").lower()
        ]
    return rows


def _keywords(text: str) -> set:
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {t for t in tokens if len(t) > 2 and t not in STOPWORDS}


def find_similar_past_answers(
    client: Client,
    question_text: str,
    role_id: Optional[str] = None,
    limit: int = 2,
) -> List[Dict[str, Any]]:
    """Zero-cost keyword-overlap matcher to surface best prior answers for similar questions."""
    q_kw = _keywords(question_text)
    if not q_kw:
        return []

    rows = fetch_qa_bank(client, role_id=role_id, limit=100)
    if not rows and role_id:
        rows = fetch_qa_bank(client, role_id=None, limit=100)

    scored = []
    for r in rows:
        r_kw = _keywords(r.get("question", ""))
        if not r_kw:
            continue
        overlap = len(q_kw & r_kw) / max(1, len(q_kw | r_kw))
        if overlap >= 0.18:
            scored.append((overlap, float(r.get("answer_score") or 0), r))

    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [item[2] for item in scored[:limit]]


def activate_role(client: Client, role_id: str) -> Optional[Dict[str, Any]]:
    """Archive other roles, reactivate the selected role, and return its full record."""
    archive_active_roles(client)
    res = (
        client.table("interview_roles")
        .update({"is_active": True})
        .eq("id", role_id)
        .execute()
    )
    return res.data[0] if res.data else None


def get_role_sessions(client: Client, role_id: str) -> List[Dict[str, Any]]:
    """Fetch all completed interview sessions for a role in chronological order."""
    res = (
        client.table("interview_sessions")
        .select("*")
        .eq("role_id", role_id)
        .order("created_at", desc=False)
        .execute()
    )
    return res.data or []
