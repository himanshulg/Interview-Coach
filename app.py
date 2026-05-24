"""
app.py — FastAPI web server for the Brutal Interview Coach.

Endpoints
  GET  /                                 → web UI
  POST /api/sessions                     → create new session (resume PDF + JD text)
  POST /api/sessions/{id}/answer         → submit an answer, get follow-up / next / report
  GET  /api/sessions                     → list past sessions
  GET  /api/sessions/{id}                → full session detail
  DELETE /api/sessions/{id}              → delete a session

Run:
  python app.py
  (or: uvicorn app:app --reload)
"""

from __future__ import annotations

import os
from pathlib import Path

from anthropic import Anthropic
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from starlette.requests import Request

import db
from agent import (
    MAX_FOLLOWUPS,
    analyze_jd,
    evaluate_answer_and_followup,
    extract_resume_claims,
    generate_questions,
    generate_report,
    parse_resume_bytes,
    score_answer,
)

# ---------------------------------------------------------------------------
load_dotenv()
API_KEY = os.environ.get("ANTHROPIC_API_KEY")
if not API_KEY:
    raise RuntimeError("ANTHROPIC_API_KEY not set. Copy .env.example to .env and add your key.")

client = Anthropic(api_key=API_KEY)
db.init_db()

BASE_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

app = FastAPI(title="Brutal Interview Coach")

if (BASE_DIR / "static").exists():
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


# ---------------------------------------------------------------------------
# HTML page
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse(request, "index.html")


# ---------------------------------------------------------------------------
# API: list / get / delete sessions
# ---------------------------------------------------------------------------

@app.get("/api/sessions")
async def api_list_sessions():
    return {"sessions": db.list_sessions()}


@app.get("/api/sessions/{session_id}")
async def api_get_session(session_id: int):
    s = db.get_session(session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    # Trim heavy fields out of response for list view; keep for replay
    s["resume_text"] = s["resume_text"][:500] + ("..." if len(s["resume_text"]) > 500 else "")
    return s


@app.delete("/api/sessions/{session_id}")
async def api_delete_session(session_id: int):
    db.delete_session(session_id)
    return {"ok": True}


# ---------------------------------------------------------------------------
# API: create session
# ---------------------------------------------------------------------------

@app.post("/api/sessions")
async def api_create_session(resume: UploadFile = File(...), jd: str = Form(...)):
    if not resume.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Resume must be a PDF")
    pdf_bytes = await resume.read()
    try:
        resume_text = parse_resume_bytes(pdf_bytes)
    except Exception as e:
        raise HTTPException(400, f"Couldn't read PDF: {e}")
    if not resume_text.strip():
        raise HTTPException(400, "Resume PDF has no extractable text (is it scanned/image?)")
    if not jd.strip():
        raise HTTPException(400, "JD is empty")

    claims = extract_resume_claims(client, resume_text)
    jd_analysis = analyze_jd(client, jd)
    questions = generate_questions(client, claims, jd_analysis)
    if not questions:
        raise HTTPException(500, "Couldn't generate questions — try again")

    session_id = db.create_session(resume_text, jd, claims, jd_analysis, questions)
    return {
        "session_id": session_id,
        "role": jd_analysis.get("role_title", "Unknown role"),
        "claims_count": len(claims),
        "question": questions[0],
        "q_num": 1,
        "total": len(questions),
    }


# ---------------------------------------------------------------------------
# API: submit an answer
# ---------------------------------------------------------------------------

class AnswerIn(BaseModel):
    answer: str


@app.post("/api/sessions/{session_id}/answer")
async def api_submit_answer(session_id: int, body: AnswerIn):
    s = db.get_session(session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    if s["status"] == "completed":
        raise HTTPException(400, "Session is already complete")

    answer = body.answer.strip() or "(no answer)"
    cur_answers = s["cur_answers"] + [answer]
    cur_follow = s["cur_follow"]
    current_q = s["current_q"]
    questions = s["questions"]
    current_question = questions[current_q]

    # Decide: drill into the answer with a follow-up, or move on?
    if cur_follow < MAX_FOLLOWUPS and answer != "(no answer)":
        verdict = evaluate_answer_and_followup(
            client, current_question["question"], cur_answers, cur_follow,
        )
        if verdict.get("verdict") == "FOLLOWUP" and verdict.get("followup"):
            cur_follow += 1
            db.update_session(session_id, cur_answers=cur_answers, cur_follow=cur_follow)
            return {
                "type": "followup",
                "followup": verdict["followup"],
                "reasoning": verdict.get("reasoning", ""),
                "followup_num": cur_follow,
                "max_followups": MAX_FOLLOWUPS,
            }

    # No more drilling — score it
    score = score_answer(client, current_question["question"], cur_answers)
    result = {
        "question": current_question,
        "answers": cur_answers,
        "followups_used": cur_follow,
        "score": score,
    }
    new_results = s["results"] + [result]

    # Advance to next question, or wrap up
    next_q = current_q + 1
    if next_q < len(questions):
        db.update_session(
            session_id,
            results=new_results,
            current_q=next_q,
            cur_answers=[],
            cur_follow=0,
        )
        return {
            "type": "next",
            "scored": score,
            "question": questions[next_q],
            "q_num": next_q + 1,
            "total": len(questions),
        }

    # Last question — generate the report
    db.update_session(session_id, results=new_results, cur_answers=[], cur_follow=0)
    report = generate_report(client, new_results, s["claims"])
    db.complete_session(session_id, report)
    return {
        "type": "complete",
        "scored": score,
        "report": report,
        "results": new_results,
    }


# ---------------------------------------------------------------------------
# Run as a script
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=True)
