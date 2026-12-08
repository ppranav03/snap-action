# Snap Action

Turns a screenshot or flyer photo from an iPhone into proposed calendar events
and email drafts.

**Status:** phase 3 of 4 (iPhone flow). Evals come next.

To set up the phone, follow [docs/SHORTCUT.md](docs/SHORTCUT.md).

## Setup

1. Create a free API key at <https://aistudio.google.com/apikey>.
2. Put it in `.env` after `GEMINI_API_KEY=` (see `.env.example`). `.env` also
   needs `API_TOKEN`, the secret your iPhone sends.
3. Run:

```powershell
uv sync
uv run uvicorn main:app --host 0.0.0.0 --port 8000
```

## Privacy

On Gemini's free tier, Google may use uploaded images and responses to improve
its products, and human reviewers may read them. Don't upload anything
sensitive, confidential or personal. See the
[Gemini API terms](https://ai.google.dev/gemini-api/terms).

The server processes images in memory, strips their metadata (including GPS)
and saves nothing. Traffic from the phone is plain HTTP, so use it only on a
network you trust.

## API

- `POST /analyze`: multipart form with one image under any key.
- `POST /clarify`: JSON with `clarification_id` and `answer`.
- `GET /health`: no token needed.

The two `POST` endpoints need the header `X-Auth-Token`.

| Status | Meaning |
|---|---|
| 401 | Missing or wrong token |
| 404 | Question expired or already answered |
| 413 | Upload too large (default 10 MB) |
| 415 | Not a readable image |
| 422 | No file in the request |
| 429 | Model rate limit reached |
| 502 | Model call failed, or produced no valid action |
| 503 | Model overloaded |

A successful response has `request_id`, `actions` and `notice` (empty unless
something was left out). Each action has a `type`, a ready-to-show `display`
text, and these fields (empty string when there is no value):

| Type | Main fields |
|---|---|
| `calendar_event` | `title`, `start`, `end`, `location`, `notes`, `assumptions`, `warnings` |
| `email_draft` | `to`, `subject`, `body` |
| `clarification` | `question`, `about`, `clarification_id` |
| `no_action` | `reason` |

## Backup model

If the main model (`MODEL`) times out, is rate limited or has a server error,
the request starts again on `BACKUP_MODEL`. Setup errors, such as a bad key or
model name, don't trigger it. Open questions are held in memory for 15 minutes.

## Rules for missing information

- No end time: 1 hour, listed under `assumptions`.
- No year: the next upcoming date, listed under `assumptions`.
- Missing date, start time or recipient, a relative date, or a weekday that
  doesn't match the date: a clarification instead of a proposal.

## Tests

```powershell
uv run pytest
```
# snap-action
