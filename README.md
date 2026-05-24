# Brutal Interview Coach — Week 1

A terminal-based AI interview coach that reads your resume + a real job description, then runs an interview where it actually drills into vague answers instead of saying "great job!" to everything.

This is the Week 1 CLI prototype. Once it feels sharp on you and 2-3 friends, we wrap it in a web UI (Week 2).

---

## First-time setup (do this once)

### 1. Install Python

If you don't have it yet, install Python 3.11 or newer from [python.org/downloads](https://www.python.org/downloads/). On the Windows installer, **check "Add Python to PATH"** before clicking Install.

Verify it worked:

```powershell
python --version
```

### 2. Open this folder in a terminal

Open PowerShell (or Windows Terminal), then:

```powershell
cd $env:USERPROFILE\OneDrive\Desktop\interview-coach
```

### 3. Create a virtual environment

A venv keeps this project's packages separate from the rest of your system.

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

After this, your prompt should show `(venv)` at the start.

> If you get a script-blocked error, run this once: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` and answer Y.

### 4. Install dependencies

```powershell
pip install -r requirements.txt
```

### 5. Get your Anthropic API key

1. Go to [console.anthropic.com](https://console.anthropic.com)
2. Sign in (same email as your Claude account is fine).
3. Settings → API Keys → **Create Key**. Copy it.
4. Settings → Billing → add **$10** in credits (this will last you weeks of testing).

### 6. Save your key locally

```powershell
copy .env.example .env
notepad .env
```

Replace the placeholder with your real key. Save and close.

---

## Two ways to run it

### Option A — Web app (recommended)

Make sure your venv is active, then:

```powershell
pip install -r requirements.txt   # one-time, picks up the new web deps
python app.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser. Upload your resume PDF, paste a JD, click "Start interview." Past sessions show up in the left sidebar.

### Option B — Terminal (CLI)

You need two things ready:

- Your resume as a **PDF** (place it inside this folder, e.g. `my_resume.pdf`)
- A real job description as a **.txt file** (e.g. `target_jd.txt`)

Then:

```powershell
python interview_coach.py --resume my_resume.pdf --jd target_jd.txt
```

You can also skip `--jd` and paste it interactively when prompted.

### What happens

1. The coach reads your resume and the JD.
2. It generates 6 questions tailored to *your* claims and *that* role.
3. For each question, you type your answer (end with a blank line). The coach will drill in with sharp follow-ups if you're vague.
4. At the end, you get an honest report: overall verdict, top weaknesses, resume bullets to rewrite, homework for next session.
5. The full transcript is saved to `sessions/session_YYYYMMDD_HHMMSS.json`.

---

## Project layout

```
interview-coach/
├── agent.py                 # All the Claude/prompt logic (the brain)
├── interview_coach.py       # CLI front-end (terminal interview)
├── app.py                   # FastAPI web server
├── db.py                    # SQLite session storage
├── templates/
│   └── index.html           # Web UI (Tailwind + Alpine.js)
├── sessions.db              # auto-created — web app's session database
├── sessions/                # auto-created — CLI transcripts (JSON)
├── requirements.txt         # Python dependencies
├── .env                     # YOUR API key (never commit this)
├── .env.example             # template for the .env file
├── .gitignore               # protects secrets if you push to GitHub
└── README.md                # this file
```

---

## What's coming in Week 2-4

- **Week 2** — Wrap this in a FastAPI backend + simple browser UI (no more terminal).
- **Week 3** — Add login, session history page, "weak claims across sessions" view, deploy to a real URL.
- **Week 4** — Add voice mode (speak your answers instead of typing).

But **don't move on until Week 1 feels actually good on you and 2-3 friends.** That's the most important rule of building products.

---

## Troubleshooting

**`ModuleNotFoundError: No module named 'anthropic'`** — your venv isn't activated. Run `.\venv\Scripts\Activate.ps1` again.

**`ANTHROPIC_API_KEY not set`** — your `.env` file is missing or the key wasn't pasted correctly. Open `.env` in Notepad and check.

**`Authentication error` from the API** — the key is wrong or your account has no credits. Check console.anthropic.com → Billing.

**Resume text comes out garbled** — your PDF is image-based (scanned). Re-export it from Word/Google Docs as a text PDF, or run an OCR tool first.
