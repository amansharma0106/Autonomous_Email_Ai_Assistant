# Autonomous Email AI Assistant

Triages incoming email, extracts action items, checks your calendar and drafts replies.
Nothing is sent or scheduled until you approve it.

## Run the demo (no accounts or keys needed)

    python -m venv .venv
    source .venv/bin/activate          # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    python -m uvicorn app.main:app

Open http://127.0.0.1:8000. Run tests with `python -m pytest`, and the model evaluation with `python evaluate.py`.

Demo mode uses sample emails, a fake calendar and a rule-based mock in place of the LLM.

## Use a real LLM
1. `cp .env.example .env`
2. Put a key from https://aistudio.google.com in `GEMINI_API_KEY`.
3. Restart. Delete `demo.db` to reprocess the sample emails.

Google may use free-tier prompts to improve its products, so do not send private mail on the free tier.

## Connect real Gmail and Calendar
Use a test Google account first.
1. In Google Cloud Console create a project and enable the Gmail API and Google Calendar API.
2. Configure the OAuth consent screen and add yourself as a test user.
3. Create an OAuth client ID of type **Desktop app**, download it as `credentials.json` into this folder.
4. Set `DEMO_MODE=false` in `.env`, restart, and sign in in the browser window that opens.

## Architecture
    Gmail API -> ingestion (background poll) -> LLM classify/extract (JSON) -> SQLite task store
      -> calendar availability -> LLM draft -> HUMAN APPROVAL -> send / create event -> metrics

| File | Job |
|---|---|
| `app/pipeline.py` | ingestion, retries, availability, proposals |
| `app/llm.py` | prompts, JSON schema output, mock |
| `app/google_clients.py` | Gmail, Calendar, OAuth, fakes |
| `app/actions.py` | approval gate |
| `app/db.py` | storage, logs |
| `app/main.py`, `app/dashboard.html` | API, worker, UI |

## Limits
- Single user, runs locally, no login. Do not expose it to the internet.
- Polls the newest 20 inbox emails from the last 2 days.
- Plain-text email bodies only (HTML-only mail falls back to the snippet).
- An action interrupted by a crash stays `executing` and needs a manual check.
- Email text is stored unencrypted in the local database.
