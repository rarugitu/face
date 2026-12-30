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

## Connect your photos

Add a line with the full path of your photo folder to `deploy/.env`, then run `make up` again:

```sh
FACE_PHOTO_FOLDER=/Users/anna/Pictures/Family
```

Face only reads this folder and never changes it. The "Photo folder" page shows what it found. The folder must exist when the app starts, so connect its disk first.

## Add single photos

The "Photos" page takes photos from the file picker, or dropped anywhere on the page. Face keeps its own copy of these, in a Docker volume.

## Work on it

Read `AGENTS.md`. It applies to people as well as coding agents.
