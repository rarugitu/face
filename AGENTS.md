# Instructions for coding agents

Face is a private, self-hosted website that finds people in a family's photos. Version 1 runs on a MacBook with Docker Compose. Version 2 runs on a Raspberry Pi 5 with k3s and a Synology NAS. Version 3 adds movies. Version 4 groups similar photos.

## Read first

| File | What it answers |
|---|---|
| `docs/PRD.md` | What to build and why. Requirement IDs such as `A7` or `P5` come from here. |
| `docs/ARCHITECTURE.md` | How it fits together: folders, data model, scanning, conventions. |
| `docs/TASKS.md` | What to do next, what depends on what, and when a task is done. |

If these files disagree, the PRD wins. Point out the conflict instead of quietly choosing.

## Rules that are never broken

1. **Never open, view or describe the owner's photos.** Reading an image into an agent's context sends it to an outside service, which the product promises never happens. This includes movies, face crops, previews and still pictures. Run programs on the photos and look only at totals, such as counts, timings and accuracy.
2. **Never commit photos, movies, face data, people's names, database dumps or secrets.** Real photos stay outside the repo. Do not weaken the image rules in `.gitignore`.
3. **Never add anything that contacts an outside service while the app is running.** No analytics, web fonts, map tiles, or models downloaded at startup. The only exception is iam, the login service of the owner (`U9`): only `iam.py` contacts it, only for logging in and out, and only if the settings name it.
4. **Never write to the connected photo folder.** It is mounted read-only, and the code must not try.
5. **ARM64 only.** Before adding a library or image, check that it has a native ARM64 build. No amd64 and no emulation.
6. **Only use models and libraries whose licences allow commercial use and fit an MIT project.** InsightFace's ready-made models are not allowed. Do not copy code from Immich, which is AGPL.
7. **A person's answer always beats the software's guess** (`P5`). No scan, regrouping or model change may override it.

## How to work

1. Take the first task in `docs/TASKS.md` that is open and whose dependencies are done, unless told otherwise.
2. Create a branch named after the task, such as `t08-reading-photos`.
3. Read the requirements the task lists. Build only what the task asks for.
4. Write tests along with the code. Each requirement in the task needs at least one.
5. Run all checks. Do not mark a task done while any of them fail.
6. Tick the task in `docs/TASKS.md` in the same branch, and update the other docs if the work changed something they describe.

Tasks marked **Owner** need the owner's photos, hardware or a decision. Prepare what you can, then ask.

Ask before you change a requirement, add a service or container, replace a technology named in `docs/ARCHITECTURE.md`, or delete stored data. Make smaller choices yourself and mention them in your summary.

## Commands

You need Docker, `uv`, Node 24 and `pnpm`. Run these in the main folder:

| Command | What it does |
|---|---|
| `make up` | Starts the app at `http://127.0.0.1:8080` |
| `make update` | Downloads newer base images with security updates, then does the same as `make up` |
| `make stop` | Stops it and keeps its data |
| `make logs` | Follows what it reports |
| `make backup` | Saves the library to `~/face-backups`, or to `TO=…` |
| `make restore FILE=…` | Restores a backup, after a question |
| `make help-scan FACE=…` | Lets this Mac help another computer that runs Face with a long scan. Only for the owner, because someone has to log in. |
| `make cleanup PI=…` | Takes Face out of the k3s on the Pi, with its accounts and names, after a question. Only the owner runs it. |
| `make restore-pi PI=…` | Lists the nightly backups on the NAS, and restores one with `FILE=…`, after a question |
| `make -j4 check` | Runs all checks. Use this before finishing a task. |
| `make check-server` | Checks one part. Also `check-web`, `check-prototype`, `check-app` and `check-backup`. |
| `make check-k3s` | Tries out version 2 on a k3s in Docker. Needs the internet, so it is not part of `make check`. Run it after changes in `deploy/`. GitHub does not run it. |
| `make deploy PI=…` | Copies Face to the owner's Pi and starts it there. With `FROM=ghcr` it downloads the images that GitHub built, instead of building them. Only when the owner asks. |
| `make check-updates` | Looks for known security problems in the packages. Needs the internet, so it is not part of `make check`. GitHub runs it every Monday. |
| `make face-models` | Downloads the face models for the tests and for measuring movies. `make check-server` and `make check-prototype` do this too. |
| `make format` | Formats all code |

To run a single test:

```sh
cd server && uv run pytest tests/test_app.py -k healthy
cd web && pnpm vitest run src/App.test.tsx
./deploy/smoke-test.sh --project safari --grep keyboard
```

- To change the database: edit `server/src/face/tables.py`, then run `uv run face-update-database --draft 0004 "what changes"` in `server/`, with `FACE_DATABASE_URL` set to a throwaway database. Check the result by hand, and add `tests/samples/0004.sql` with a row for every table. Never edit a migration that is already on `main`.
- The server tests start their own Postgres in Docker. `make check-server` runs them in four processes, and each has its own. To use another one, set `FACE_TEST_DATABASE_URL`.
- `make check-backup` uses two copies of the app with names of their own. Never run `make backup`, `make restore`, `make restore-pi` or `make cleanup` to test something: they work on the owner's library.
- `make check-app` downloads two test browsers the first time. On Linux they also need system libraries: run `pnpm exec playwright install-deps chromium-headless-shell webkit` in `web/`.
- On Linux, do not run `make check-app` and `make check-backup` at the same time. Chromium stops loading a page when Docker adds a network.
- To work on the web interface with instant updates, run `make up`, then `pnpm dev` in `web/`.
- When `make check-updates` fails, update the package. Only a problem that cannot affect Face, or that nobody can fix yet, goes into `deploy/known-problems.toml`, with the reason and an end date.
- The tool that compares models, and measures accuracy in photos and movies, is explained in `prototype/README.md`.
- In a sandbox that shares its folder with a Mac, set `UV_PROJECT_ENVIRONMENT=.venv-sandbox`, so the two do not overwrite each other's Python packages.

## Git

- `main` holds both versions. Work starts from it and goes back there only through a pull request. GitHub refuses everything else.
- One task per branch, with small commits. The first line says what changed, in the imperative and under 70 characters.
- Use the Git identity already configured by the owner. Do not make one up.
- Open the pull request when the task is done and all checks pass: `gh pr create`, then `gh pr merge --auto --squash --delete-branch`. GitHub merges it by itself once its check `ci` passes and the code owner has approved it. Start the next task from the new `main`.
- The title of the pull request becomes the first line of the commit on `main`, so it follows the same rules.
- Never put links to agent sessions in commits, pull requests, comments or files.

## Writing

Interface text and docs use plain, short English. Say "people", "faces" and "photos", not "clusters", "embeddings" or "assets", in anything a user can see.

The interface is in English and Polish. Every new text needs both, in `web/src/text/en.ts` and `web/src/text/pl.ts`. Write the Polish one as a good Polish app would say it, not word for word. Do not decline people's names, and do not guess whether someone is a man or a woman.
