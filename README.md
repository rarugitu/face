# Face

A private website that finds people in your family's photos. It runs on your own hardware and sends no photos, faces or names anywhere.

Version 1 is finished: it finds faces, groups them, and lets you name and search people. See `docs/PRD.md` for the plan and `docs/TASKS.md` for progress.

## Start it

You need an ARM64 computer, such as a Mac with Apple silicon, with Docker.

```sh
make up
```

Then open http://127.0.0.1:8080. `make stop` stops it and keeps its data, and `make help` lists all commands.

The first start creates `deploy/.env` with the database password. Keep that file: without it, the app cannot open its database.

The website speaks English and Polish. It follows the language of the browser, and "Polski" and "English" at the bottom of each page change it.

## Connect your photos

Add a line with the full path of your photo folder to `deploy/.env`, then run `make up` again:

```sh
FACE_PHOTO_FOLDER=/Users/anna/Pictures/Family
```

Face only reads this folder and never changes it. The "Photo folder" page shows what it found. The folder must exist when the app starts, so connect its disk first.

Face also finds people in the movies of phones there: MOV and MP4. Many Android phones store only when a movie was taken in UTC. So add your time zone too, or those movies have no date:

```sh
FACE_TIME_ZONE=Europe/Warsaw
```

## Add single photos

The "Photos" page takes photos from the file picker, or dropped anywhere on the page. Face keeps its own copy of these, in a Docker volume.

## Add your family

The first account has a password. Everyone else logs in with a passkey through [iam](https://github.com/rarugitu/iam), a small login service that you run yourself. Face never sees a password of theirs, and iam only learns who logs in to Face and when.

**In iam,** open "Clients and roles" and create a client named `face`:

| | Value |
|---|---|
| Redirect URI | `https://face.example.com/api/login/iam/back` |
| Post-logout redirect URI | `https://face.example.com/login` |
| Roles | `owner` and `family` |

Use the address of your Face instead of `face.example.com`. Then give each person a role: `family` for family members, and `owner` for yourself. The role `owner` opens the first account, so give it to nobody else.

**In Face,** add these lines to `deploy/.env` and run `make up`:

```sh
FACE_ADDRESS=https://face.example.com
FACE_IAM_ADDRESS=https://iam.example.com
```

To try it on your own computer, without HTTPS, create a second client named `face-dev`. Its addresses are `http://127.0.0.1/api/login/iam/back` and `http://127.0.0.1:8080/login`. In `deploy/.env`, leave out `FACE_ADDRESS` and add `FACE_IAM_CLIENT=face-dev`.

- **You see both of your names,** such as `anna (Owner)`: the one from iam, and the one of the first account. With the password, log in with the name of the first account.
- **A family member gets an account at their first login.** You then see it on the "Family accounts" page.
- **To remove someone,** first take their role away in iam, and then remove the account in Face. If you only do it in iam, they can stay logged in for up to 7 days.
- **If iam or the internet is down,** nobody new can log in through it. The first account still works with its password.

Everyone sees the same photos and people. Only the owner can manage accounts and the photo folder, and delete photos that others have added.

**Looking without a login.** On the same page, the owner can let everyone look at the library without logging in. This is off at first. Visitors see all photos, names and places, and can search and download the originals, but change nothing. It is for everyone who can open the address, such as every guest in your Wi-Fi. After restoring a backup it is off again.

## Let your Mac help with a long scan

If Face runs on a Raspberry Pi, the first scan of a large library can take very long. A Mac with Apple silicon can help. It needs Docker and the same version of this repo as the Pi. Run this there, with the address of your Face:

```sh
make help-scan FACE=https://face.example.com
```

1. The command shows a code, and opens the page "Help with scanning" of your Face.
2. Log in there with your passkey, and type the code.
3. The Mac fetches the waiting photos, finds the faces, and sends them back. The command shows how far the scan is, and ends when nothing is left.

Stop it at any time with Ctrl+C, or just close the Mac. Nothing is lost, and the Pi goes on by itself.

- **Only you can allow it,** as the owner, and only with a passkey through iam. The password is not enough. iam needs no other settings than those in "Add your family".
- **What you allow:** the Mac can fetch all original photos that wait for scanning, for up to 24 hours. The page "Help with scanning" lists the computers that may do so now, and ends that at once. Only type a code that you see in your own command window.
- **Photos stay in the memory of the Mac.** They are never written to its disk.
- **If it needs too much of your Mac,** add for example `WORKERS=2`. Giving Docker more memory makes it faster. A network cable helps too, because all photos travel to the Mac.
- **"Another version"** means that the Mac and the Pi have different versions of Face. Get the same one on both.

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
4. Everyone has to log in again. The first account has the password from when the backup was made.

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

## Run it on a Raspberry Pi

Version 2 runs on a Raspberry Pi 5 with k3s, with the photos on a NAS. It works, and the trial with a large library is still to come. `docs/PI.md` explains how to set it up. It backs up its database to the NAS every day.

## Work on it

Read `AGENTS.md`. It applies to people as well as coding agents.
