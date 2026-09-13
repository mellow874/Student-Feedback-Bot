# Melsoft Academy — Student Feedback Bot

A Discord bot that collects student feedback after every scheduled training
session, computes NPS, and puts the results in front of mentors and admins
within minutes of a session ending. No spreadsheets, no chasing.

Reference: **MEL-DEV-2026-FB01**

---

## How it works

```
  scheduled_end passes                mentor runs /session end
           │                                    │
           └──────────────┬─────────────────────┘
                          ▼
            session status → OPEN, closes_at = now + 48h
                          │
                          ▼
        DM every active student in the cohort  ──(DMs closed)──▶  channel
        (embed + "Give feedback" button)                          fallback post
                          │
                          ▼
        Modal: rating 0–10 (required) + comment (optional, ≤1000)
                          │
                          ▼
        INSERT … UNIQUE (session_id, student_hash)  ← duplicates rejected here
                          │
           ┌──────────────┴──────────────┐
           ▼                             ▼
   /nps · /feedback recent      window expires → status CLOSED
   /report session                  + summary posted to mentors channel
```

Every number is computed on demand from the rows; there are no cached
aggregates to go stale.

### Layout

| Path | Responsibility |
| --- | --- |
| `src/feedback_bot/analytics/` | **Pure** NPS and summary maths — no Discord, no DB |
| `src/feedback_bot/validation.py`, `permissions.py`, `hashing.py`, `exporting.py`, `timeutils.py`, `scheduling.py` | Other pure modules (parsing, role rules, the student hash, CSV, recurrence maths) |
| `src/feedback_bot/db/` | Models, engine, and every query |
| `src/feedback_bot/services/` | Submission rules, session lifecycle, report assembly |
| `src/feedback_bot/bot/` | Client, slash commands, button/modal, embeds, DM delivery |
| `src/feedback_bot/scheduler/` | APScheduler sweeps (open due, close expired) |
| `migrations/` | Alembic migrations (committed) |
| `tests/`, `tests/integration/` | Unit suite (SQLite) and full-flow suite (PostgreSQL) |

---

## Quick start (Docker)

```bash
cp .env.example .env      # then fill in the Discord + secret values
docker compose up --build
```

That brings up PostgreSQL, waits for it to be healthy, runs `alembic upgrade
head`, and starts the bot against a fresh database.

Seed a demo cohort once the stack is up:

```bash
docker compose exec bot feedback-bot-seed
```

Stop with `docker compose down` (add `-v` to drop the database volume).

## Quick start (local, uv)

```bash
uv sync                                    # installs from the committed uv.lock
cp .env.example .env                       # fill in DISCORD_TOKEN, GUILD_ID, ...
docker compose up -d postgres              # or point DATABASE_URL at your own
uv run alembic upgrade head
uv run python -m feedback_bot.seed         # optional demo data
uv run feedback-bot                        # start the bot
```

`uv run feedback-bot` and `uv run python -m feedback_bot` are equivalent.

---

## Discord application setup

1. Create an application at <https://discord.com/developers/applications>, add a
   **Bot**, and copy its token into `DISCORD_TOKEN`.
2. Under **Bot → Privileged Gateway Intents**, enable **Server Members Intent**.
   The bot requests exactly three intents:

   | Intent | Why |
   | --- | --- |
   | `Guilds` | See the guild, its channels and its roles |
   | `GuildMembers` (privileged) | Resolve enrolled students and their roles |
   | `DirectMessages` | Deliver the feedback prompt by DM |

   `MessageContent` is **not** requested — the bot never reads message text.
3. Invite it with the `bot` and `applications.commands` scopes. The bot prints
   its invite URL if it is not yet in any server; the link is:

   ```
   https://discord.com/api/oauth2/authorize?client_id=<DISCORD_CLIENT_ID>&permissions=117760&scope=bot%20applications.commands
   ```

   Those permissions are: View Channels, Send Messages, Embed Links, Attach
   Files, Read Message History.
4. Create a **mentor** role and an **admin** role and put their IDs in
   `MENTOR_ROLE_ID` / `ADMIN_ROLE_ID`. Every command re-checks these role IDs
   server-side on each invocation — Discord's own default-permission UI is only
   a hint and is never trusted on its own.

Commands are synced to `GUILD_ID` on startup, so they appear immediately rather
than waiting on global propagation.

## Environment variables

| Variable | Required | Default | Meaning |
| --- | --- | --- | --- |
| `DISCORD_TOKEN` | yes | — | Bot token |
| `DISCORD_CLIENT_ID` | yes | — | Application ID (used for the invite URL) |
| `GUILD_ID` | yes | — | The academy server; commands sync here |
| `ADMIN_ROLE_ID` | yes | — | Role allowed to run `/admin …` |
| `MENTOR_ROLE_ID` | yes | — | Role allowed to run mentor commands |
| `DATABASE_URL` | yes | — | `postgresql+asyncpg://…` (a plain `postgresql://` URL is upgraded automatically) |
| `HASH_SECRET` | yes | — | Secret in the student hash. **Rotating it breaks duplicate detection for existing sessions** |
| `MENTORS_CHANNEL_ID` | no | unset | Where `/report session` and auto-close summaries are posted |
| `STUDENT_FALLBACK_CHANNEL_ID` | no | `MENTORS_CHANNEL_ID` | Where students with closed DMs are prompted |
| `FEEDBACK_WINDOW_HOURS` | no | `48` | How long a feedback window stays open |
| `MIN_AGGREGATE_COUNT` | no | `3` | Counts below this are shown as `<3` in anonymous sessions |
| `DEFAULT_ANONYMOUS` | no | `true` | Whether new sessions and timetabled classes are anonymous unless told otherwise |
| `TIMEZONE` | no | `Africa/Johannesburg` | Interpretation of `end-time` options, timetable times and the scheduler clock |
| `TIMETABLE_HORIZON_HOURS` | no | `24` | How far ahead timetabled classes become real sessions |
| `SCHEDULER_INTERVAL_SECONDS` | no | `60` | How often the open/close sweeps run |
| `LOG_LEVEL` / `LOG_JSON` | no | `INFO` / `true` | structlog output |

A missing or malformed value stops the process with a one-line explanation
rather than a traceback.

---

## Command reference

Every reply is ephemeral (only the caller sees it) except `/report session`,
which posts publicly to the mentors channel.

### Mentor role or above

| Command | What it does |
| --- | --- |
| `/session create title module cohort mentor end-time [anonymous]` | Schedules a session. `end-time` is `YYYY-MM-DD HH:MM` in academy time. Feedback opens automatically when that time passes. |
| `/session end [session]` | Ends the session now: opens the window and DMs every active student. Defaults to your most recent `OPEN`/`SCHEDULED` session. |
| `/session close [session]` | Closes the window early and shows you the summary. Defaults to your most recent `OPEN` session. |
| `/schedule list [cohort]` | The weekly timetable (your own classes; admins see all). |
| `/feedback recent [session] [limit]` | The latest responses with ratings and comments (names only for identified sessions). |
| `/nps session <session>` | NPS for one session. |
| `/nps cohort <cohort>` | NPS across every session of a cohort. |
| `/nps module <module>` | NPS across every session of a module. |
| `/nps mentor <mentor>` | NPS across every session a mentor ran. |
| `/nps range <from> <to>` | NPS for sessions that ended in a date range (`YYYY-MM-DD`, inclusive). |
| `/report session <session>` | Posts the formatted summary embed to the mentors channel. |

### Admin role only

| Command | What it does |
| --- | --- |
| `/admin cohort add <name> <start-date> [end-date]` · `/admin cohort list` | Manage cohorts. |
| `/admin module add <name> <cohort>` · `/admin module list [cohort]` | Manage modules. |
| `/admin mentor add <user> [display-name]` · `/admin mentor list` | Register mentors. |
| `/admin enrol <user> <cohort>` | Enrol a student; any earlier enrolment is deactivated. |
| `/admin unenrol <user>` | Deactivate a student's enrolment. Past feedback is kept. |
| `/admin privacy <session> anonymous\|identified` | Switch a session's privacy mode. **Refused once the session has responses.** |
| `/admin export <cohort>` | CSV attachment of every response in the cohort. |
| `/schedule add <cohort> <module> <mentor> <days> <start-time> [duration] [title] [anonymous]` | Timetable a weekly class, e.g. `days:mon,tue,thu start-time:10:00`. One rule per day; sessions are then created automatically. |
| `/schedule remove <schedule>` | Stop a weekly class being scheduled. Sessions already created are untouched. |

Cohort, module, mentor and session options all autocomplete, so nobody has to
memorise IDs.

Summaries show: response count, response rate (responses ÷ enrolled), NPS,
promoter/passive/detractor split, the 0–10 histogram, and the five most recent
comments.

## The weekly timetable

Melsoft's cohorts attend on a repeating schedule -- `2026-cs-jan` on Mondays,
Tuesdays and Thursdays at 10:00; `2026-cs-apr` the same days at 11:00. Creating
a session by hand for each of those is the difference between "zero manual
effort" and "thirty slash commands a week", so classes are timetabled once:

```
/schedule add cohort:2026-cs-jan module:Week 1 mentor:Mentor A days:mon,tue,thu start-time:10:00
```

Every scheduler tick materialises any timetabled class ending within
`TIMETABLE_HORIZON_HOURS` (default 24) into a real session. From there it
behaves exactly like a hand-made one: the window opens when the class ends,
students are DM'd, and the summary lands in the mentors channel.

* **Running the sweep repeatedly is safe.** `UNIQUE (recurring_class_id,
  scheduled_end)` means a timeslot can only ever be materialised once.
* **A short outage is forgiven.** The sweep also looks 12 hours backwards, so a
  class that ended while the bot was restarting still collects feedback.
* **Removing a rule** stops future sessions; sessions already created stay.
* Times are interpreted in `TIMEZONE`, and each rule covers one weekday --
  `days:mon,tue,thu` creates three.

## Who sees what

* **Mentors see their own teaching.** Every session command, every `/nps`
  scope, `/feedback recent`, `/report session` and even the autocomplete
  suggestions are filtered to sessions that mentor ran. Asking for another
  mentor's session is refused by name.
* **Admins see the whole academy**, unfiltered.
* A mentor querying a cohort they do not teach gets "n/a", not someone else's
  numbers.

## Privacy

* **Feedback is anonymous by default.** `/session create` and `/schedule add`
  both fall back to `DEFAULT_ANONYMOUS` (true), so nobody has to remember to
  ask for it. Passing `anonymous:False` opts a single session or class into
  identified feedback deliberately.
* **Anonymous sessions** never store `student_id` — only the hash exists. The
  hash is `sha256("<session_id>:<discord_user_id>:<HASH_SECRET>")`, so it cannot
  be linked back to a student without the server secret.
* The hash is stored for **every** response, anonymous or not. It is the dedup
  key, enforced by `UNIQUE (session_id, student_hash)` in PostgreSQL — not by an
  application-level check that a race could slip past.
* Comments from anonymous sessions are never shown with a name, and rating
  counts of 1 or 2 are displayed as `<3` so a single respondent cannot be
  identified by elimination (`MIN_AGGREGATE_COUNT`).
* CSV exports include student names and IDs for identified sessions only; rows
  from anonymous sessions carry `anonymous` in both identity columns.
* Logs never record who submitted feedback for an anonymous session.

---

## Seed script (local demo)

```bash
uv run python -m feedback_bot.seed        # or: docker compose exec bot feedback-bot-seed
```

Creates (idempotently) one cohort, one module, one mentor, three students and
one session that ends **two minutes** from now — so you can watch the scheduler
open the feedback window and send the prompts.

To make the demo DM real accounts, set these before running it:

```bash
SEED_MENTOR_ID=<discord user id>
SEED_STUDENT_IDS=<id>,<id>,<id>
```

Without them, placeholder IDs are used and the delivery step logs DM failures
(which is itself a good demonstration of the fallback path).

## Tests

```bash
uv run pytest                    # unit suite: 248 tests, no services required
uv run pytest -m "not integration"   # same thing, explicitly
```

The unit suite runs against SQLite built from the production `Base.metadata`,
so the duplicate-rejection tests exercise the real unique constraint.

The integration suite drives the full flow — scheduler opens the session, DMs go
out, a student answers through the real modal, duplicates are refused, NPS is
computed, the window closes and the report is posted — against real PostgreSQL
with a mocked discord.py client:

```bash
docker compose up -d postgres
TEST_DATABASE_URL=postgresql+asyncpg://feedback:feedback@localhost:5432/feedback \
  uv run pytest -m integration
```

It applies the committed migrations itself, so the migrations are covered too.
Without `TEST_DATABASE_URL` those tests skip rather than fail.

## Linting and types

```bash
uv run ruff check .        # lint
uv run ruff format .       # format
uv run mypy                # strict mode; one documented ignore (a discord.py signature quirk)
```

## Migrations

```bash
uv run alembic upgrade head                          # apply
uv run alembic revision --autogenerate -m "message"  # after changing models
uv run alembic downgrade -1                          # roll back one
```

`migrations/env.py` takes `DATABASE_URL` from the environment, falling back to
the project's `.env`, so the same setting drives the app and the migration
tooling whether you run inside Docker or at your own command line.

### Running without Docker

If you'd rather not install Docker, point `DATABASE_URL` at any PostgreSQL you
can reach — a local install or a hosted one — then:

```bash
uv run alembic upgrade head
uv run feedback-bot
```

Nothing else changes; Docker is a convenience, not a requirement.

## Operations

* **Logging** is structured (structlog, JSON by default). Notable events:
  `session.opened`, `delivery.completed`, `delivery.dm_forbidden`,
  `feedback.stored`, `feedback.rejected`, `session.closed`, `report.published`,
  `scheduler.*`.
* **Every delivery failure is logged** with the student and the reason, and
  surfaced in the `/session end` reply.
* **Reconnection** is discord.py's own (`reconnect=True`); it is deliberately
  not wrapped or suppressed. Gateway disconnects are logged for visibility only.
* **Graceful shutdown**: `SIGINT`/`SIGTERM` stop the scheduler, close the
  gateway, and dispose the connection pool. `docker compose stop` allows 20s.
* **Buttons survive restarts.** The "Give feedback" button is a persistent
  `DynamicItem` whose `custom_id` carries the session id, so a prompt DM'd on
  Friday still works on Monday.

---

## Assumptions

Decisions taken while building this, none of which contradict the brief:

1. **Field naming.** The brief's camelCase field names map one-to-one onto
   Python's snake_case (`startDate` → `start_date`). Table and column names are
   snake_case.
2. **`Student` carries `display_name` and `active`.** The name is captured at
   enrol time so identified reports and CSVs can show it without an extra API
   call per row; `active` is what "unenrol" flips, which keeps historic feedback
   attached to the cohort it came from. A student has one active enrolment —
   enrolling them elsewhere deactivates the previous one.
3. **`Session` carries `opened_at`, `closes_at` and `closed_at`.** The 48-hour
   window is stored explicitly (`closes_at`) rather than recomputed, so changing
   `FEEDBACK_WINDOW_HOURS` never retroactively reopens or closes a session.
4. **`prompt_message_id` holds the fallback channel post.** DMs produce one
   message per student, so there is no single id to keep; the shared fallback
   post is the message worth referencing later.
5. **"End" means "start collecting".** Per the brief, `/session end` and the
   cron trigger both move a session to `OPEN` and prompt students. Reopening a
   `CLOSED` session is not supported.
6. **Response rate denominator** is active enrolments *now*. Across multi-session
   scopes (cohort, module, mentor, range) it is summed per session — one
   expected response per active student per session.
7. **Times** are entered as `YYYY-MM-DD HH:MM` (ISO `T` and seconds also
   accepted) and interpreted in `TIMEZONE`. `/nps range` treats bare dates as
   whole days and includes both endpoints.
8. **The guild owner is treated as an admin**, so the server can be bootstrapped
   before the role IDs are configured correctly.
9. **Anonymous is the default**, set by `DEFAULT_ANONYMOUS`. Identified
    feedback is an explicit, per-session choice rather than the fallback.
10. **Masking applies to counts of 1 and 2** in anonymous sessions (shown `<3`);
   a count of zero reveals nothing and is shown as `0`.
11. **Only enrolled, active students may submit.** Anyone else gets a clear
    ephemeral message pointing them at an admin.
12. **Privacy mode locks on first response**, in either direction — flipping it
    later would either expose students who answered anonymously or discard
    identities already collected.
13. **Auto-close publishes the report** to `MENTORS_CHANNEL_ID`, which is what
    makes results visible "within minutes" with zero manual effort. If that
    channel is unset, `/report session` returns the embed to the caller instead
    of failing.
14. **A course is a naming convention, not an entity.** Cohorts are named
    `2026-cs-jan` the way the Discord channels are, so "all of Cybersecurity"
    means rolling its cohorts up by hand. Adding a `Course` entity would make
    `/nps course` possible and stop modules being duplicated across intakes.
15. **A student has one active enrolment.** Enrolling someone into a second
    cohort deactivates the first, which matches students taking one course.
16. **`session_status` is stored as `VARCHAR` + `CHECK`**, not a native
    PostgreSQL enum, so adding a status later is an ordinary migration.
17. **CSV is UTF-8 with BOM** so Excel opens accented names correctly.
18. **The hash includes field separators** (`session:user:secret`) so that
    session 11/user 2 cannot collide with session 1/user 12.
