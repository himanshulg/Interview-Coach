"""
agent.py — All the Claude/prompt logic for the Brutal Interview Coach.

Both the CLI (`interview_coach.py`) and the web app (`app.py`) import from here,
so prompt changes propagate to both.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pdfplumber
from anthropic import Anthropic

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

MODEL = "claude-sonnet-4-5"
MAX_FOLLOWUPS = 3
NUM_QUESTIONS = 6


# ---------------------------------------------------------------------------
# JSON helpers (prefill + multi-strategy extraction + fallback)
# ---------------------------------------------------------------------------

def _extract_json(text: str) -> dict | None:
    """Pull a JSON object out of a string using several strategies."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?\s*", "", stripped)
        stripped = re.sub(r"\s*```$", "", stripped)
        try:
            return json.loads(stripped)
        except json.JSONDecodeError:
            pass
    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last > first:
        try:
            return json.loads(text[first : last + 1])
        except json.JSONDecodeError:
            pass
    return None


def ask_claude(client: Anthropic, system: str, user: str, max_tokens: int = 1500) -> str:
    resp = client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    return resp.content[0].text.strip()


def ask_claude_json(
    client: Anthropic,
    system: str,
    user: str,
    max_tokens: int = 1500,
    fallback: dict | None = None,
) -> dict:
    """Claude call that returns JSON. Uses prefilling to force JSON shape."""
    resp = client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=[
            {"role": "user", "content": user},
            {"role": "assistant", "content": "{"},
        ],
    )
    raw = "{" + resp.content[0].text
    parsed = _extract_json(raw)
    if parsed is not None:
        return parsed

    retry = ask_claude(
        client,
        system,
        user + "\n\nIMPORTANT: Return ONLY a valid JSON object. No prose, no markdown, no code fences.",
        max_tokens,
    )
    parsed = _extract_json(retry)
    if parsed is not None:
        return parsed

    if fallback is not None:
        return fallback
    raise ValueError(f"Could not parse JSON from Claude. Raw start: {raw[:300]!r}")


# ---------------------------------------------------------------------------
# Resume + JD ingestion
# ---------------------------------------------------------------------------

def parse_resume_pdf(pdf_path: str | Path) -> str:
    with pdfplumber.open(pdf_path) as pdf:
        return "\n\n".join((page.extract_text() or "") for page in pdf.pages).strip()


def parse_resume_bytes(pdf_bytes: bytes) -> str:
    import io
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        return "\n\n".join((page.extract_text() or "") for page in pdf.pages).strip()


def extract_resume_claims(client: Anthropic, resume_text: str) -> list[dict]:
    system = (
        "You are a senior tech interviewer who reads resumes critically. "
        "Your job is to surface every claim that an interviewer would probe."
    )
    user = f"""Read this resume and extract the specific claims an interviewer would drill into.
For each claim, identify what makes it interesting AND what makes it suspicious or vague.

Resume:
\"\"\"
{resume_text}
\"\"\"

Return JSON in this exact shape:
{{
  "claims": [
    {{
      "claim": "exact phrase from resume",
      "category": "project | metric | leadership | skill",
      "drill_down_angle": "what a sharp interviewer would ask to test if this is real"
    }}
  ]
}}
Aim for 8-12 claims. Pick the ones with numbers, leadership language, or specific tech."""
    return ask_claude_json(client, system, user, max_tokens=2500, fallback={"claims": []}).get("claims", [])


def analyze_jd(client: Anthropic, jd_text: str) -> dict:
    system = (
        "You are a senior tech interviewer. Read a job description like an interviewer "
        "preparing to grill a candidate."
    )
    user = f"""Read this JD and identify what an interviewer for this role would actually test.

JD:
\"\"\"
{jd_text}
\"\"\"

Return JSON:
{{
  "role_title": "...",
  "core_requirements": ["..."],
  "likely_probes": [
    "specific things an interviewer for this role would ask about"
  ]
}}"""
    return ask_claude_json(
        client, system, user, max_tokens=1500,
        fallback={"role_title": "Unknown role", "core_requirements": [], "likely_probes": []},
    )


# ---------------------------------------------------------------------------
# Question generation
# ---------------------------------------------------------------------------

def generate_questions(
    client: Anthropic,
    claims: list[dict],
    jd_analysis: dict,
    n: int = NUM_QUESTIONS,
) -> list[dict]:
    system = (
        "You are a senior interviewer. Generate questions that are specific to THIS candidate "
        "and THIS role — never generic. Mix behavioral, technical, and resume drill-downs."
    )
    user = f"""Resume claims to potentially drill into:
{json.dumps(claims, indent=2)}

Role + likely probes:
{json.dumps(jd_analysis, indent=2)}

Generate exactly {n} interview questions. Mix:
- 2 behavioral (STAR-style, tied to a specific claim on the resume)
- 2 technical (drawn from the JD's core requirements)
- 2 resume drill-downs (pick a specific number/claim and ask them to defend it)

Return JSON:
{{
  "questions": [
    {{"type": "behavioral|technical|drill_down", "question": "...", "targets": "what this tests"}}
  ]
}}"""
    return ask_claude_json(
        client, system, user, max_tokens=2000,
        fallback={"questions": []},
    ).get("questions", [])


# ---------------------------------------------------------------------------
# The interview loop primitives
# ---------------------------------------------------------------------------

CRITIC_SYSTEM = """You are a senior interviewer evaluating a candidate's answer in real time.
You care about:
  - Specifics over generalities (real numbers, real names, real decisions)
  - Cause vs. correlation (did THEY do it, or did it just happen around them?)
  - Trade-offs (do they understand what they gave up?)
  - Honesty (are they hand-waving where they don't know?)

You ask ONE sharp follow-up at a time, surgically targeting the weakest part of their answer.
You are direct but professional. You never compliment empty answers.
If the answer is genuinely strong and specific, you say so and move on."""


def evaluate_answer_and_followup(
    client: Anthropic,
    question: str,
    answer_so_far: list[str],
    followups_used: int,
) -> dict:
    convo = f"Original question: {question}\n\n"
    for i, ans in enumerate(answer_so_far):
        convo += f"Candidate's answer #{i+1}:\n{ans}\n\n"

    remaining = MAX_FOLLOWUPS - followups_used
    user = f"""{convo}
You have {remaining} follow-up(s) left for this question (you don't have to use them).

Decide:
  - If the answer is now specific, defensible, and complete → verdict: DONE
  - If a sharp follow-up would expose a gap → verdict: FOLLOWUP, and write ONE follow-up question

Return JSON:
{{
  "verdict": "DONE" or "FOLLOWUP",
  "reasoning": "one short sentence — what's the weakness OR why it's solid",
  "followup": "your follow-up question, if any"
}}"""
    fallback = {
        "verdict": "DONE",
        "reasoning": "(coach: couldn't parse verdict, moving on)",
        "followup": "",
    }
    return ask_claude_json(client, CRITIC_SYSTEM, user, max_tokens=600, fallback=fallback)


def score_answer(client: Anthropic, question: str, answers: list[str]) -> dict:
    full_answer = "\n\n---\n\n".join(answers)
    user = f"""Question: {question}

Candidate's full answer (including any follow-up responses):
{full_answer}

Score each STAR component from 1-5, with a one-sentence justification.
Return JSON:
{{
  "situation": {{"score": 1-5, "note": "..."}},
  "task": {{"score": 1-5, "note": "..."}},
  "action": {{"score": 1-5, "note": "..."}},
  "result": {{"score": 1-5, "note": "..."}},
  "overall": 1-5,
  "biggest_weakness": "one sentence"
}}"""
    fallback = {
        "situation": {"score": 0, "note": "scoring failed"},
        "task": {"score": 0, "note": "scoring failed"},
        "action": {"score": 0, "note": "scoring failed"},
        "result": {"score": 0, "note": "scoring failed"},
        "overall": 0,
        "biggest_weakness": "scoring failed",
    }
    return ask_claude_json(client, CRITIC_SYSTEM, user, max_tokens=700, fallback=fallback)


# ---------------------------------------------------------------------------
# Final report
# ---------------------------------------------------------------------------

def generate_report(client: Anthropic, results: list[dict], resume_claims: list[dict]) -> str:
    summary_input = [
        {
            "question": r["question"]["question"],
            "type": r["question"]["type"],
            "score": r["score"],
            "answer_length": sum(len(a) for a in r["answers"]),
            "followups_used": r["followups_used"],
        }
        for r in results
    ]
    system = (
        "You are an honest interview coach giving end-of-session feedback. "
        "You tell the candidate exactly where they're weak and exactly what to fix before next time. "
        "No fluff, no compliments to soften the blow."
    )
    user = f"""Here are the per-question results from this session:
{json.dumps(summary_input, indent=2)}

Resume claims the candidate had on paper:
{json.dumps([c['claim'] for c in resume_claims], indent=2)}

Write a brutally honest end-of-session report with these sections:
  1. **Overall verdict** — one paragraph, average score, and would you hire?
  2. **Top 3 weaknesses** — specific moments, with the exact resume claim or question.
  3. **Resume bullets to rewrite** — pick the 2-3 claims they couldn't defend; suggest a sharper version.
  4. **Homework before next session** — 3 concrete tasks (e.g. "rewrite bullet X with real numbers", "practice trade-off framing for system design").

Use plain markdown. Be direct. Don't start with 'Great job'."""
    return ask_claude(client, system, user, max_tokens=2500)
