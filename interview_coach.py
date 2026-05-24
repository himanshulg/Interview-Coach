"""
Brutal Interview Coach — CLI front-end.

All the Claude/prompt logic lives in agent.py. This file just orchestrates a
terminal session.

Run:
  python interview_coach.py --resume path/to/resume.pdf --jd path/to/jd.txt
"""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from anthropic import Anthropic
from dotenv import load_dotenv

from agent import (
    MAX_FOLLOWUPS,
    analyze_jd,
    evaluate_answer_and_followup,
    extract_resume_claims,
    generate_questions,
    generate_report,
    parse_resume_pdf,
    score_answer,
)

# ---------------------------------------------------------------------------
load_dotenv()
API_KEY = os.environ.get("ANTHROPIC_API_KEY")
if not API_KEY:
    print("ERROR: ANTHROPIC_API_KEY not set. Copy .env.example to .env and add your key.")
    sys.exit(1)

client = Anthropic(api_key=API_KEY)

SESSIONS_DIR = Path(__file__).parent / "sessions"
SESSIONS_DIR.mkdir(exist_ok=True)


def read_multiline(prompt: str) -> str:
    print(prompt)
    lines = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if line == "":
            break
        lines.append(line)
    return "\n".join(lines)


def run_question(question: dict, q_num: int, total: int) -> dict:
    print(f"\n{'='*70}")
    print(f"Question {q_num}/{total}  ({question['type']})")
    print(f"{'='*70}")
    print(f"\n{question['question']}\n")

    answers: list[str] = []
    followups_used = 0

    while True:
        answer = read_multiline("Your answer (end with a blank line): ")
        if not answer.strip():
            print("(empty answer — moving on)")
            answers.append("(no answer)")
            break
        answers.append(answer)

        if followups_used >= MAX_FOLLOWUPS:
            break
        print("\n[coach is thinking...]")
        verdict = evaluate_answer_and_followup(client, question["question"], answers, followups_used)

        if verdict.get("verdict") == "DONE":
            print(f"\n[coach] {verdict.get('reasoning', '')}\n")
            break
        else:
            followups_used += 1
            print(f"\n[follow-up {followups_used}/{MAX_FOLLOWUPS}]")
            print(f"{verdict.get('followup', '')}\n")

    print("[coach is scoring this round...]")
    score = score_answer(client, question["question"], answers)
    return {"question": question, "answers": answers, "followups_used": followups_used, "score": score}


def main():
    parser = argparse.ArgumentParser(description="Brutal Interview Coach")
    parser.add_argument("--resume", required=True, help="Path to resume PDF")
    parser.add_argument("--jd", help="Path to JD text file (or paste interactively)")
    args = parser.parse_args()

    print("\n" + "="*70)
    print("  BRUTAL INTERVIEW COACH — CLI")
    print("="*70)

    print(f"\n[1/4] Reading resume: {args.resume}")
    resume_text = parse_resume_pdf(args.resume)
    print(f"      ({len(resume_text)} chars extracted)")

    if args.jd:
        print(f"\n[2/4] Reading JD: {args.jd}")
        jd_text = Path(args.jd).read_text(encoding="utf-8")
    else:
        print("\n[2/4] Paste the job description (end with a blank line):")
        jd_text = read_multiline("")
    print(f"      ({len(jd_text)} chars)")

    print("\n[3/4] Analyzing resume + JD...")
    claims = extract_resume_claims(client, resume_text)
    print(f"      Found {len(claims)} drill-down claims.")
    jd_analysis = analyze_jd(client, jd_text)
    print(f"      Role: {jd_analysis.get('role_title', 'unknown')}")
    questions = generate_questions(client, claims, jd_analysis)
    print(f"      Generated {len(questions)} questions.")

    print("\n[4/4] Starting interview. Press Ctrl-C any time to abort.")
    print("       Type your answer, then a blank line to submit.\n")

    results = []
    try:
        for i, q in enumerate(questions, 1):
            results.append(run_question(q, i, len(questions)))
    except KeyboardInterrupt:
        print("\n\n[aborted by user]")

    if not results:
        print("No questions answered. Exiting.")
        return

    print("\n" + "="*70)
    print("  END-OF-SESSION REPORT")
    print("="*70 + "\n")
    report = generate_report(client, results, claims)
    print(report)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    session_file = SESSIONS_DIR / f"session_{timestamp}.json"
    session_file.write_text(
        json.dumps(
            {"timestamp": timestamp, "jd_role": jd_analysis.get("role_title"),
             "questions": results, "report": report},
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\n[saved transcript → {session_file}]")


if __name__ == "__main__":
    main()
