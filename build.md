# Build Prompt — Student Feedback Discord Bot (Ref: MEL-DEV-2026-FB01)

You are a senior Python backend engineer. Build a production-ready Discord bot for Melsoft Academy that automatically collects student feedback after every scheduled training session, computes NPS, and surfaces results to mentors and admins. Work autonomously: make sensible decisions, do not stop to ask questions, and deliver a complete, runnable repository.

## Stack (fixed — do not deviate)
- Python 3.12+, fully type-hinted, discord.py 2.x, slash commands only (app_commands)
- PostgreSQL with SQLAlchemy 2.x (async, asyncpg driver); Alembic migrations committed
- APScheduler for scheduled triggers (timezone: Africa/Johannesburg)
- pytest + pytest-asyncio for tests, ruff for linting/formatting, mypy in strict mode
- Dependency management with uv (`pyproject.toml` + lockfile); Dockerfile + docker-compose (bot + postgres)
- Config via `.env` loaded with pydantic-settings (`DISCORD_TOKEN`, `DISCORD_CLIENT_ID`, `GUILD_ID`, `DATABASE_URL`, `ADMIN_ROLE_ID`, `MENTOR_ROLE_ID`, `HASH_SECRET`)

## Data model (SQLAlchemy)
- `Cohort` (id, name, startDate, endDate)
- `Module` (id, name, cohortId)
- `Mentor` (id, discordUserId, displayName)
- `Student` (id, discordUserId, cohortId, active)
- `Session` (id, title, moduleId, mentorId, cohortId, scheduledEnd, status: SCHEDULED|OPEN|CLOSED, anonymous: boolean, promptMessageId?)
- `FeedbackResponse` (id, sessionId, studentId? nullable when anonymous, studentHash — sha256(sessionId + discordUserId + secret) always stored for dedup, rating 0–10, comment?, submittedAt)
- Unique constraint on (session_id, student_hash) — this is the integrity guarantee; enforce at DB level, not just in code.

## Core flow (must work end-to-end)
1. **Session end trigger** — either the cron scheduler detects `scheduledEnd` has passed, or a mentor runs `/session end`. The bot sets status OPEN, then DMs every active student in the session's cohort with an embed naming the session, module and mentor, plus a button "Give feedback". Fall back to a channel post with the same button if DMs are closed. Log every delivery failure.
2. **Submission** — the button opens a Discord Modal: a required 0–10 rating field (validate integer in range, reject anything else with a clear error) and an optional comment (max 1000 chars). On submit: reject duplicates with an ephemeral "You've already submitted feedback for this session", otherwise persist and reply ephemerally with thanks. Feedback window closes automatically 48h after opening (configurable) or via `/session close`.
3. **Analytics** — NPS = %promoters(9–10) − %detractors(0–6), rounded to one decimal, computed on demand from the DB (no cached aggregates). Summaries include response count, response rate (responses ÷ enrolled students), NPS, rating distribution, and the five most recent comments.

## Slash commands
Mentor role or above:
- `/session create title module cohort mentor end-time [anonymous]`
- `/session end [session]` (defaults to the mentor's most recent OPEN/SCHEDULED session)
- `/session close [session]`
- `/feedback recent [session]` — latest responses with ratings and comments
- `/nps session <session>` | `/nps cohort <cohort>` | `/nps module <module>` | `/nps mentor <mentor>` | `/nps range <from> <to>`
- `/report session <session>` — posts a formatted embed summary to the configured mentors channel

Admin role only:
- `/admin cohort add|list`, `/admin module add|list`, `/admin mentor add|list`
- `/admin enrol <user> <cohort>` and `/admin unenrol <user>`
- `/admin privacy <session> anonymous|identified` — cannot be changed once a session has responses
- `/admin export <cohort>` — CSV attachment of all responses (student IDs omitted for anonymous sessions)

All command responses are ephemeral unless posting a report. Permission checks are enforced server-side, not via Discord's default permissions alone.

## Privacy rules
- When `anonymous = true`, never store or display `studentId`; only the hash exists, and it must not be reversible without the server secret.
- When identified, mentors see display names; the CSV export includes them.
- Comments are never shown with a student name in anonymous mode, and rating counts under 3 are shown as "<3" to prevent deanonymisation.

## Quality bar
- NPS and summary logic must live in a pure module (no Discord or DB imports) so it is trivially unit-testable.
- Unit tests for NPS calculation (including edge cases: 0 responses, all passives, rounding), duplicate rejection, and permission checks. Integration test for the full flow using a mocked discord.py client and a real Postgres via docker-compose.
- Structured logging (structlog), graceful shutdown, reconnect on gateway loss (discord.py handles this; do not suppress its reconnect logic).
- `README.md` with: setup, bot invite scopes/intents required (`Guilds`, `GuildMembers`, `DirectMessages`), env vars, command reference, and how to run the seed script that creates one cohort, module, mentor, session and three students for local demo.
- No TODOs, stubs or placeholder logic. Every command listed above must be functional.

## Deliverable
A single repository containing everything above, with `docker compose up` bringing the bot online against a fresh database. Finish by listing any assumptions you made and the exact commands to run the test suite and start the bot.

**Success criteria (from the brief):** zero manual effort to collect NPS, and results visible to mentors within minutes of a session ending.