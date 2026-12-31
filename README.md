# Face

A private website that finds people in your family's photos. It runs on your own hardware and sends no photos, faces or names anywhere.

Version 1 is almost finished: it finds faces, groups them, and lets you name and search people. See `docs/PRD.md` for the plan and `docs/TASKS.md` for progress.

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

## Add your family

The owner creates accounts on the "Family accounts" page, with a name and a first password for each person. Tell them both. At the first login, everyone chooses a password that only they know. If someone forgets it, the owner can reset it there.

Everyone sees the same photos and people. Only the owner can manage accounts and the photo folder, and delete photos that others have added.

## Back up

```sh
make backup
```

This saves one file with the date and time in its name, such as `face-backup-2026-12-30-224501.tar`, in the folder `face-backups` in your home folder. You can go on using Face meanwhile. To save it somewhere else, for example on another disk:

```sh
make backup TO=/Volumes/Backup/Face
```

**What is in it:** all names, answers, faces and accounts, your uploaded photos, and the small previews of all photos.

**What is not in it:**

- **The photos in your connected folder.** Face only reads that folder. Back it up yourself, for example with Time Machine.
- The settings in `deploy/.env`.

**Keep it safe.** The file is not encrypted. Anyone who can open it can see the photos and names in it. Only your account on this computer can read it, but that does not protect a copy on a USB stick, on a network disk or with an online service. Copy it only to places you trust, such as an encrypted disk. Keep one copy on another disk, because a backup on the same disk is lost together with it.

**Delete old backups yourself.** Someone you delete from Face is still in the backups you made before. So is an account that you removed, and restoring such a backup brings it back.

## Restore

```sh
make restore FILE=~/face-backups/face-backup-2026-12-30-224501.tar
```

1. Face checks the whole file. If it is damaged, incomplete or from a newer version, nothing changes.
2. If there is a library already, Face says what it holds and asks. The backup replaces all of it. Run `make backup` first if you want to keep it.
3. Face stops for a moment, restores the backup and starts again. If something goes wrong, your old library stays as it was.
4. Everyone has to log in again, with the password they had when the backup was made.

Restoring needs free space for the backup next to the old library. In a script, where nobody can answer the question, add `REPLACE=yes`.

## Move to another Mac

1. On the old Mac, run `make backup`, and copy the file to the new Mac. Then run `make stop`, so that nobody adds something to the old library.
2. Copy your connected photo folder too, with the same subfolders. It may be in a different place.
3. On the new Mac, install Docker and get Face. Then add the folder to `deploy/.env`, as in "Connect your photos". `make deploy/.env` creates that file.
4. Run `make restore FILE=…` with the backup. It also starts Face.
5. Open the "Photo folder" page and check the folder. Face recognises the photos, and does not scan them again.

The previews and faces are there even before the folder is connected. Do not delete anything from the old Mac until you have looked at the new one.

## Update to a new version

```sh
make backup
git pull
make update
```

This also updates the database. It keeps everything, or stops without changing anything.

**Do this about once a month, also when Face itself has not changed.** `make update` downloads the newest Python, Debian and Postgres, which often contain security updates, and builds Face with them. `make up` never does that. It uses what is on your computer already, so it also works without internet.

To go back, get the old version of Face again and restore the backup you made before the update. A backup from an older version works in a newer one, but not the other way round.

## Work on it

Read `AGENTS.md`. It applies to people as well as coding agents.
