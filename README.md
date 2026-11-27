# Snap Action

Turns a screenshot or flyer photo from an iPhone into proposed calendar events
and email drafts.

**Status:** phase 2 of 4 (tools and validation). The server proposes actions;
the iPhone confirmation flow comes next.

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

`POST /analyze`: multipart form with one image under any key, plus the header
`X-Auth-Token`. `GET /health` needs no token.

| Status | Meaning |
|---|---|
| 401 | Missing or wrong token |
| 413 | Upload too large (default 10 MB) |
| 415 | Not a readable image |
| 422 | No file in the request |
| 429 | Model rate limit reached |
| 502 | Model call failed, or produced no valid action |
| 503 | Model overloaded |

A successful response has `request_id`, `actions`, `rejected_calls` (invalid
proposals that were dropped) and `step_limit_reached` (the list may be
incomplete). Each action has a `type`:

| Type | Main fields |
|---|---|
| `calendar_event` | `title`, `start`, `end`, `location`, `notes`, `assumptions`, `warnings` |
| `email_draft` | `to`, `subject`, `body` |
| `clarification` | `question`, `about`, `known_details` |
| `no_action` | `reason` |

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
