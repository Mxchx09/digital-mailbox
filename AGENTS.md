# AGENTS.md

Guidance for AI coding agents working on this repository. Human-facing setup and
CLI docs live in `README.md` (German).

**Project:** Schul-Postfach – an anonymous mailbox where students send messages to
school contacts (student council, girls' council, social work, direction) and fetch
replies with a random code. Flask + SQLite, deployed with Docker/Podman behind the
school's reverse proxy.

## Workflow rules

- **Never commit, push or open pull requests on your own.** Leave changes in the
  working tree for the user to review. Only run `git commit` / `git push` / `gh pr create`
  when the user explicitly asks for it in the current request.
- Write tests in `tests/` for every new feature or changed behaviour (see [Testing](#testing)).
- Run `pytest` before reporting a change as done, and say so if tests fail.
- Keep changes small and in the existing style. Don't add dependencies, frameworks or
  build steps without asking. Put new code in the module it belongs to (see
  [Architecture](#architecture)); ask before adding a new module.

## Anonymity rules (most important – do not break these)

Anonymity is the core feature. Any change must preserve:

- **Nothing identifying about students is stored or logged:** no IP addresses, user
  agents, device info or time of day. Messages and chat entries store only the date
  (`db.today()`, never a timestamp).
- `ProxyFix` keeps **`x_for=0`** (explicitly, because its default is 1). The app must
  never see a client IP. Only `x_prefix` and `x_proto` are trusted.
- The `werkzeug` logger stays at `ERROR`; gunicorn runs with `--access-logfile /dev/null`.
- The reply code is stored **only as a SHA-256 hash** (`hash_code` in `src/web.py`).
  The plain code must never appear in a URL, log or the DB. That's why `/senden` and
  `/status/schreiben` render the result page directly instead of redirecting – keep it so.
- **No cookies for students.** The session/CSRF cookie is only used under `/verwaltung`
  (the footer promises "setzt keine Cookies"). Don't call `session`, `csrf_token()` or
  `logs.audit()` from public routes or in templates rendered by them.
- The bot/spam protection in `Guard` (`recent`, `seen`, `fails`) is global, in RAM only
  and never keyed by client. Don't make it per-IP or persistent. The form token
  (`make_token`) is a stateless signed timestamp – it must stay free of user data.
- Notification mails never contain message content, categories or codes – only the
  count per section and a link to `/verwaltung`.
- Access control: a user only sees messages whose `empfaenger` is in their `sections`
  (`Web.my_areas`). Messages from other sections return **404, not 403** – their
  existence must not leak. An unknown code on `/status/schreiben` is also a 404.
- No third-party requests, analytics, fonts or CDNs.

### Logging

There are two logs (set up in `src/log.py`, class `Logs`):

- **Service log** (`logs.service`, stdout → container logs): startup, notification
  schedule and errors. Log exception **type names** (`type(e).__name__`), not messages
  that might carry data.
- **Audit log** (`logs.audit(action, target, actor)`, file `AUDIT_LOG`, default
  `audit.log` next to the DB, rotated daily, kept 180 days): only **staff and system
  actions**, never anything a student does.
  - `action` is a fixed snake_case code; `target` is a username, message id or count.
    Never free text, message content, passwords or codes.
  - Never write user input to the log. A failed login for an unknown name logs
    `unbekannt`, not the typed name.
  - New actions must be added to the action table in `README.md` (section "Logs").

## Architecture

The code lives in **`src/`**, split into classes. Each class gets its dependencies
through its constructor; there is no module-level state besides constants.

| Module | Contents |
|---|---|
| `src/app.py` | `Postfach`: wires all parts together and creates the Flask app (ProxyFix, cookie settings, `MAX_CONTENT_LENGTH`). Exposes `postfach` and `app`. Starts the notifier only under gunicorn. |
| `src/constants.py` | Fixed values (`RECIPIENTS`, `STATUS`, `ROLES`, limits, `CODE_ALPHABET`) and `Config` (all environment variables). |
| `src/log.py` | `Logs`: service log and audit log. |
| `src/db.py` | `SCHEMA`, `Database`: connections, migration, and the queries used by the web part. |
| `src/mail.py` | `Mailer` (SMTP), `Notifier` (digest mails and the daily schedule). |
| `src/web.py` | `Guard` (rate limit, duplicates, form token, login lockout), `Web` (all routes, CSRF, security headers), `hash_code`, `new_code`, `validate`. |
| `src/cli.py` | `CLI`: all admin commands (`flask --app … <command>`). |

- `templates/` and `static/` stay at the repo root; `Postfach` points Flask there.
- Import sibling modules the same way `src/app.py` does. Don't mix import styles.
- Plain `sqlite3`, no ORM.
- **One gunicorn worker with threads** (see `Dockerfile`): `Guard` state is shared
  in-memory state. Don't switch to multiple workers.
- The entry point is referenced in several places: `Dockerfile` (`COPY` lines and
  gunicorn `CMD`), `compose.yml`, `backup_db.sh` (`flask --app …`) and the
  commands in `README.md`. If the module path or files change, update all of them.
  The Dockerfile copies files explicitly, so new top-level files/folders must be added there.

### Configuration

- Configuration comes **only from environment variables**, read once in
  `Config.__init__`. Never hard-code secrets, hosts or paths, and never put them in the repo.
- Code reads settings from the `Config` object (`self.config.smtp_host` …), never from
  `os.environ` directly. (Exception: `AUDIT_LOG` is currently read in `Logs`; prefer moving it into `Config`.)

### Database

- Schema changes go into **both** `SCHEMA` and `Database.migrate_conn`. Migrations must
  work on existing production DBs (add columns with defaults, never drop data silently).
- Connections: `db.conn` is the per-request connection (stored in `flask.g`, closed on
  teardown; routes call `db.commit()` themselves). `with db.cli() as c:` opens its own
  connection for CLI commands and the background notifier and commits on exit.
  Always open connections through `Database` so the PRAGMAs below are set.
- New queries for the web part go into `Database` as methods, not inline in `Web`.
- **Never rename keys in `RECIPIENTS`** once messages exist – they're stored in
  `messages.empfaenger` and `users.sections`. Labels, hints and topics may change.
- `messages.mail_gesendet` has three states: `0` = not notified, `2` = claimed by a
  running notification job, `1` = notified. Claiming must stay a single atomic
  `UPDATE ... RETURNING`, so concurrent runs never send twice. On failure claimed rows
  go back to `0`; `Notifier.start` releases rows stuck at `2` after a crash.
- A student reply (`mark_student_reply`) sets `neu_vom_schueler=1`, resets
  `mail_gesendet=0` and reopens `erledigt` messages.
- Connections use `PRAGMA foreign_keys=ON` (chat cascades with its message) and
  `PRAGMA secure_delete=ON`. Commands that delete messages run `db.vacuum()` afterwards.

### Notifications

- `Notifier.run()` sends one digest per address, only for the sections that user has.
- The daily schedule (`Notifier.start`) only runs under gunicorn, not for `flask` CLI
  commands, and only if `NOTIFY_AT` and SMTP are set. It retries hourly, up to 6 times.
- Times are computed via UTC (`seconds_until`) so daylight saving changes work.

### Admin features

- Account and data management is done via **Flask CLI commands** in `src/cli.py`, not a
  web UI. The web part for staff is only: login, inbox, message detail (status, note,
  reply). New admin features should be CLI commands.
- Every CLI command that changes data writes an audit entry.
- Destructive commands ask for confirmation and offer `--yes`; keep the
  "last admin can't be removed/demoted" checks.
- Usernames are stored lowercase (`_name`); passwords need at least 10 characters.
- All POSTs under `/verwaltung` are CSRF-checked in `Web.protect_admin_posts`; forms there
  need `<input type="hidden" name="csrf" value="{{ csrf_token() }}">`. Logout is POST-only.
- **`backup_db.py`** backs up a running container from the host: it runs `flask backup`
  into `/data/backups` inside the container, copies the file to `$BACKUP_PATH` with
  `podman cp` / `docker cp` and then deletes the copy in the container – in a `finally`,
  so it's removed even when a step fails. Every failing command aborts with exit code 1.
  After a successful backup it deletes backups older than 30 days (`KEEP_DAYS`), judged
  by the timestamp in the file name (`FILENAME_FORMAT`); files with other names are
  never touched, and nothing is deleted when the backup failed.
  The container name `postfach` is fixed via `container_name` in `compose.yml`.
  Host settings come only from environment variables (`BACKUP_PATH` required; `ENGINE`
  optional, default `podman`; `CONTAINER_NAME` optional, default `postfach`) – never
  hard-code host paths, usernames or server details, the repo is public.
  Backups contain every message (written with mode `0600`), so don't leave copies inside
  the container volume.

### Container

- The container runs as a non-root user with `read_only: true`, `cap_drop: ALL` and
  `no-new-privileges`. Only `/data` (volume: DB, audit log, backups) and `/tmp` are
  writable. Anything the app writes must go to `/data`. Don't loosen these settings.

### Container image

- Images are built and published to GHCR by `.github/workflows/publish-image.yml` and
  pulled by `compose.yml` as `ghcr.io/mxchx09/digital-mailbox:${POSTFACH_VERSION:-latest}`.
- Tag scheme: every push to `main` publishes `:main` (bleeding edge); a `v*` tag
  publishes the semver tags (`:1.2.3`, `:1.2`) plus `:latest` (curated release).
  `latest` is added by `metadata-action`'s `latest=auto` for semver refs only – don't
  add a `type=raw,value=latest` entry for branches, so `latest` stays reserved for
  curated releases.
- Until the first `v*` release is pushed there is no `:latest`; use
  `POSTFACH_VERSION=main` (bleeding edge) or a concrete version tag.

## Frontend

- Security headers are set in `Web.security_headers`. CSP is `default-src 'self'`:
  **no inline `<script>`, no inline `style=` or `<style>`, no external resources.**
  JS goes into a file in `static/`, loaded with `defer`.
- Pages must work **without JavaScript** (e.g. topics are shown grouped by recipient
  as a fallback; `empfaenger.js` only enhances).
- Pass data to JS via `data-*` attributes (see `data-topics` in `index.html`).
- Keep the JS dependency-free and small. Design tokens are CSS variables in
  `static/style.css` `:root`. Layout must work on phones.
- All templates extend `base.html`.

## Language and conventions

- **User-facing text is German** (with umlauts: ä, ö, ü, ß), addressing students
  informally ("du").
- Code comments, docstrings and CLI output in `src/` are German **without umlauts**
  (`ae`, `oe`, `ue`, `ss`) – follow the surrounding style.
- Tests, commit messages and this file are in English.
- Routes, DB columns and domain words are German (`senden`, `empfaenger`, `datum`,
  `kategorie` …); keep new names consistent with that. Class and method names and
  technical helpers are English (`Database`, `messages_for`, `rate_limited`).

## Testing

```bash
source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
pytest                           # all tests
pytest -k validate               # by name
```

Tests live in **`tests/`**:

- `tests/conftest.py` imports the app once and exposes the shared instance as **`pf`**
  (`from conftest import pf`): use `pf.app`, `pf.db`, `pf.config`, `pf.guard`,
  `pf.notifier` … Change settings with `monkeypatch.setattr(pf.config, "<name>", …)`.
  The conftest path setup and test imports must match the module layout in `src/`.
- Fixtures:
  - `fresh_db` (autouse) – each test gets an empty temp DB.
  - `client` – Flask test client; clears the `Guard` state.
  - `no_real_mail` (autouse) – blocks real SMTP, even if SMTP variables are set in the shell.
  - `mail_server` – fake SMTP server that records sent messages; use it to test mail.
  - `audit_lines` – records audit log entries as `"actor action target"`.
- Submitting the form needs a valid token (`pf.guard.make_token()`) and
  `monkeypatch.setattr(pf.guard, "min_seconds", 0)` to skip the bot delay.
- Patch module-level things like `time.sleep` or `threading.Thread` on the module that
  uses them (e.g. the `src/mail.py` module), not globally.
- One test file per source module (`test_web.py`, `test_mail.py`, `test_db.py`, `test_cli.py`,
  `test_log.py`, `test_constants.py`, `test_app.py`), grouped by section headers. Add new tests
  next to related ones. Helpers used by several files (`add_user`, `add_message`, `cli` …) live in
  `tests/conftest.py`.
- **Always write tests for new features and changed behaviour** – a change isn't done
  without them. This matters most for anything touching anonymity, logging, access
  control or notifications.

## Keep docs in sync

- New or changed **environment variable** → update `Config`, the table in `README.md`,
  `.env.example` and `compose.yml`.
- New or changed **CLI command** → update the command list in `README.md`.
- New **audit action** → update the action table in `README.md`.
- Changes to the entry point, file layout, the `backup` command, the `/data` volume or
  `container_name` → check `Dockerfile`, `compose.yml`, `backup_db.py` and `README.md`.
- Don't reference local, untracked files (personal scripts, `.env`, local DBs) in
  shared docs or code.
