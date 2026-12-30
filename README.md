# Face

A private website that finds people in your family's photos. It runs on your own hardware and sends no photos, faces or names anywhere.

It is at an early stage: the app starts, but does not find faces yet. See `docs/PRD.md` for the plan and `docs/TASKS.md` for progress.

## Start it

You need an ARM64 computer, such as a Mac with Apple silicon, with Docker.

```sh
make up
```

Then open http://127.0.0.1:8080. `make stop` stops it and keeps its data, and `make help` lists all commands.

The first start creates `deploy/.env` with the database password. Keep that file: without it, the app cannot open its database.

## Work on it

Read `AGENTS.md`. It applies to people as well as coding agents.
