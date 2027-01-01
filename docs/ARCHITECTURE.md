# Architecture

How Face is put together. `docs/PRD.md` says what it must do. This file describes the plan, and it is updated as the code takes shape.

## Overview

```mermaid
flowchart LR
    browser["Browser"]
    helper["Helper on the owner's Mac<br/>only during make help-scan"]
    iam["iam<br/>only for logging in and out"]

    subgraph face["Face"]
        server["Server<br/>API and web interface"]
        checks["Short-lived processes<br/>open uploads, full-size photos<br/>and example photos"]
        scanner["Scanner<br/>finds and matches faces"]
        movie["Movie process<br/>reads one movie at a time"]
    end

    database[("Postgres + pgvector")]
    storage[("File storage<br/>uploads, previews, stills")]
    photos[("Connected photo folder<br/>read-only")]

    browser --> server
    helper --> server
    server -.-> iam
    server --> checks
    server --> database
    server --> storage
    server --> photos
    scanner --> movie
    scanner --> database
    scanner --> storage
    scanner --> photos
```

An arrow goes from the part that asks to the part that answers. The server and the scanner never talk to each other directly: the waiting list in Postgres connects them. The processes that open photos and movies get an open file and have no rights of their own.

- **Server:** the API and the built web interface, in one container.
- **Scanner:** takes waiting photos from Postgres and processes them. It never serves web requests. Only the photo of someone who searches with an example goes past it: a short-lived process of the server looks at that one, see "Searching with an example". The server's checks of uploads and photos in full size also happen in such processes, see "Opening photos from users".
- **Postgres:** the only place that holds state, apart from image files.
- The server and scanner share one Python project and one container image, started with different commands.
- The server also needs read access to the connected folder, to show originals.

## Technology

| Area | Choice |
|---|---|
| Python | 3.14, managed with `uv` |
| API | FastAPI |
| Database access | SQLAlchemy 2 with psycopg 3, and Alembic for database changes |
| Images | Pillow with pillow-heif. The ready-made pillow-heif contains the GPL encoder x265, so `deploy/Dockerfile` builds it without that. Keep libheif and libde265 there on the newest version. `make check-updates` says when they have a known security problem. |
| Movies | FFmpeg, through PyAV. The ready-made PyAV contains the GPL encoders x264 and x265, so `deploy/Dockerfile` builds both without them. Keep FFmpeg there on the newest version, too. Only the tests on developers' computers use the ready-made one, because they need its encoders to make movies. |
| Face models | YuNet to find faces, and SFace to tell people apart. See `docs/prototype-results.md`. Both run in OpenCV (`opencv-python-headless`), without ONNX Runtime: the vectors are the same, and it is faster and one library less. |
| Web interface | React with React Router, TypeScript 6 in strict mode, Vite, `pnpm` |
| Python checks | Ruff for style, Pyright for types, pytest |
| Web checks | ESLint 9, Prettier, the TypeScript compiler, Vitest, and Playwright for whole journeys |
| Base images | `python:3.14-slim-trixie`, `node:24-trixie-slim` (only while building), `pgvector/pgvector:pg18-trixie` |

TypeScript 7 and ESLint 10 exist, but on 2026-12-30 `typescript-eslint` and `eslint-plugin-jsx-a11y` did not support them yet.

## Folders

```
server/          Python project: API, scanner, shared code
  src/face/
    tables.py    the database tables
    migrations/  database changes, inside the package so that the image contains them
    geonames/    the list of towns, with its licence
  tools/         scripts for developers and for building the image, not part of the app
  .models/       the face models for the tests, never in Git
  tests/
    samples/     made-up data for each database version
web/             TypeScript web interface
  src/text/      all text people see, with one file for each language
  src/map/       the map, with the outlines of the world and their licence
  src/pages/     one file per page
  src/parts/     shared parts, such as forms, dialogs, messages and the photo grid
  journeys/      Playwright tests of whole journeys, in Chromium and WebKit (Safari)
  tools/         prepares the outlines for the map
deploy/
  Dockerfile     one image for the server and scanner
  compose.yaml   version 1
  check-updates.py     looks for known security problems, for "make check-updates"
  known-problems.toml  the ones it leaves out, with reasons and end dates
  smoke-test.sh  starts a separate copy of the app and checks it
  watch-network.py  names what the containers of that copy try to reach outside
  help-scan.sh   lets this computer help another one with a scan, for "make help-scan"
  backup.sh      backs up and restores, for "make backup" and "make restore"
  backup-test.sh backs up one copy of the app and restores it into another
  publish.sh     builds the images and uploads them, for GitHub
  k3s/           version 2, see `docs/PI.md`
    base/        everything that is the same in each home
    address/     puts the address of the website wherever it is needed
    example/     the settings of one home. The real ones are in `mine/`, which Git ignores.
    pi/          the program that connects the folders of the NAS on the Pi
    restore/     the pod that restores a daily backup
    deploy.sh    builds, copies and starts it, for "make deploy"
    cleanup.sh   takes Face out of k3s again, for "make cleanup"
    restore.sh   restores a daily backup on the Pi, for "make restore-pi"
    test.sh      deploys to a k3s in Docker and tries it out, for "make check-k3s"
prototype/       measures accuracy in photos (T01 to T03) and movies (T56), not part of the app
docs/
```

Photos, models, previews and database files are never stored in the repo. Model files are downloaded while the container image is built, and checked against a fixed SHA-256 value. `server/tools/get_face_models.py` does this, and holds their addresses and SHA-256 values. It also downloads their licences: MIT for YuNet and Apache 2.0 for SFace. `make face-models` runs it for the tests. In the image, the models are in `/app/models`, where the app cannot change them.

## Data model

The details are in `server/src/face/tables.py`. The diagrams show how the tables connect, with the most important columns only. A table that belongs to another diagram has no columns. When a table or a connection changes, change them too.

**Photos, movies and their files**

```mermaid
erDiagram
    sources ||--o{ photo_files : "holds"
    photos |o--o{ photo_files : "was found in"
    places |o--o{ photos : "taken in"
    places |o--o{ places : "city of a district"
    photos |o--o{ photos : "shown instead of a copy"
    photos ||--o| photo_looks : "looks like"
    photos ||--o| lookalikes : "is in a group"
    photos ||--o| lookalike_choices : "was chosen or not"
    users |o--o{ lookalike_choices : "chose"
    photos ||--o{ different_pictures : "is not the same as"
    photos ||--o{ different_pictures : "was shown instead"
    photo_files ||--o| uploads : "came as"
    photo_files ||--o{ uploaders : "uploaded by"
    photo_files ||--o| scan_jobs : "waits in"
    users |o--o{ uploaders : ""
    users |o--o{ different_pictures : "said"

    sources {
        bigint id PK
        varchar kind
        text name UK
    }
    photo_files {
        bigint id PK
        bigint source_id FK
        bigint photo_id FK "empty until the file is read"
        text path "relative to the source"
        timestamptz missing_since
    }
    photos {
        bigint id PK
        bytea content_hash UK
        varchar kind "photo or movie"
        bigint length_ms "only movies"
        timestamp taken_at "without a time zone"
        bigint place_id FK
        bigint copy_of FK
    }
    places {
        bigint id PK "from GeoNames"
        text name
        bigint city_id FK
    }
    photo_looks {
        bigint photo_id PK, FK
        vector look "192 numbers"
    }
    lookalikes {
        bigint photo_id PK, FK
        vector look "192 numbers"
        bigint group_id "shared by a group"
    }
    lookalike_choices {
        bigint photo_id PK, FK
        varchar choice "favourite, other or kept"
        bigint photo_file_id "only of a favourite, can be gone"
        bigint favourite_id "only of the others, can be gone"
        bigint files "how many there were"
        bigint user_id FK
    }
    different_pictures {
        bigint id PK
        bigint photo_id FK
        bigint other_id FK
        bigint user_id FK
    }
    uploads {
        bigint photo_file_id PK, FK
        bytea content_hash UK
        text name
    }
    uploaders {
        bigint id PK
        bigint photo_file_id FK
        bigint user_id FK
    }
    scan_jobs {
        bigint id PK
        bigint photo_file_id FK, UK
        varchar state
        bigint attempts
        text reason "why it was skipped"
    }
```

**Faces, people and answers**

```mermaid
erDiagram
    photos ||--o{ faces : "shows"
    faces |o--o{ faces : "same face in a copy"
    faces ||--o{ face_vectors : "one for each model"
    faces ||--o| face_people : "is now"
    people ||--o{ face_people : ""
    faces ||--o| questions : "is doubtful"
    people ||--o{ questions : ""
    faces ||--o{ answers : "is asked about"
    people ||--o{ answers : ""
    answers ||--o| undone_answers : "undone by"
    faces |o--o{ people : "main picture"
    users |o--o{ answers : "gave"
    users |o--o{ undone_answers : "undid"

    faces {
        bigint id PK
        bigint photo_id FK
        double left "and top, right, bottom"
        bigint seen_at_ms "only movies, with from and to"
        bigint copy_of FK
    }
    face_vectors {
        bigint face_id PK, FK
        text model PK
        vector vector
    }
    people {
        bigint id PK
        text name "empty for an unnamed group"
        boolean hidden
        bigint main_face_id FK
    }
    face_people {
        bigint face_id PK, FK
        bigint person_id FK
        varchar decided_by "software or a user"
    }
    questions {
        bigint face_id PK, FK
        bigint person_id FK
        real similarity
    }
    answers {
        bigint id PK
        bigint face_id FK
        bigint person_id FK
        varchar answer "yes, no or not sure"
        bigint user_id FK
    }
    undone_answers {
        bigint answer_id PK, FK
        bigint user_id FK
    }
```

**Accounts and helpers**

```mermaid
erDiagram
    users ||--o{ sessions : "logged in"
    users |o--o{ helper_attempts : "allowed"
    users ||--o{ helper_logins : "allowed"
    helper_logins ||--o{ leases : "works on"
    scan_jobs ||--o| leases : "lent as"

    users {
        bigint id PK
        text name
        varchar role "owner or family"
        text password_hash "only the owner"
        text iam_id UK "only family"
    }
    sessions {
        bytea token_hash PK
        bigint user_id FK
        timestamptz expires_at
    }
    helper_attempts {
        bytea secret_hash PK
        bytea code_hash UK
        bigint user_id FK "empty until allowed"
    }
    helper_logins {
        bigint id PK
        bytea token_hash UK
        bigint user_id FK
        timestamptz expires_at
    }
    leases {
        bigint job_id PK, FK
        bigint helper_id FK
        text key UK
        timestamptz ends_at
    }
```

Five tables are connected to nothing: `visitor_access`, `failed_logins`, `unfinished_deletions`, `nightly_backup` and `preview_space`.

**All tables**

| Table | Holds | Notes |
|---|---|---|
| `users` | Name, role, and a password hash or the number of the person in iam | Roles are `owner` and `family`. There is exactly one owner, and only that account has a password. |
| `sessions` | Hash of the login cookie, user, when it ends, and what iam said | One row per logged-in browser. Changing a password removes the user's other rows. |
| `helper_attempts` | Hashes of the secret and the code of a command that wants to help, when it ends, and who allowed it | Gone once the command has its token. See "Help from another computer". |
| `helper_logins` | Hash of the token of such a command, user, when it started and ends | Never good for the website. |
| `visitor_access` | Whether people may look without a login | One row at most. Without it, they may not. |
| `failed_logins` | Hash of the name, number of failures, time of the last | Rows older than a day are removed. |
| `sources` | A connected folder, or uploads; when it was checked, and whether someone asked for a new check | The real path comes from settings, not the database. The only folder of a computer is called `photos`, and one of several `photos/<its name>`. |
| `photos` | One row per distinct picture or movie: content hash, kind, length of a movie, size, date taken, coordinates, place, and the limits its faces were matched with | The content hash is unique. The date is what the camera's clock showed, without a time zone. |
| `photo_looks` | For finding copies: what a photo looks like in 192 numbers, and whether it was compared | Can be rebuilt from the previews. |
| `lookalikes` | Which photos look alike, and what each looks like in 192 numbers | Can be worked out again. Not the same as `photo_looks`, see "Similar photos". |
| `lookalike_choices` | What people decided about a photo in such a group: the favourite, another one that was there, or kept as well | No scan changes it. The user is empty once that account is removed. |
| `different_pictures` | Two photos that a person said are not the same picture, user, time | An answer like those about faces: no scan changes it. Undoing it deletes the row. |
| `photo_files` | Where a photo was found: source, relative path, file size, modified time, missing since | One photo can have several files. |
| `uploads` | An uploaded file, its content hash, and the name it came with | The path in `photo_files` says where the file is now. |
| `uploaders` | An uploaded file, and a user who uploaded it | Several people can upload the same photo. The user is empty once that account is removed. |
| `unfinished_deletions` | A path below the uploads whose file has to go, what the file looked like, and when | Usually empty. New uploads are here for a moment too. See "Uploads". |
| `faces` | Photo, position, eyes, nose and mouth, how sure the detector was, and in a movie when the face was seen | Positions are fractions of the upright photo, from 0 to 1. A new recognition model needs the eyes, nose and mouth to line up the face. |
| `face_vectors` | Face, model name and version, the vector | Kept apart from `faces`, so a new model can be added without losing answers. |
| `questions` | A doubtful match to ask about: face, person, similarity | Can be rebuilt, like `face_people`. |
| `people` | Name, hidden or not, the chosen main picture | An unnamed group is a person without a name. The main picture is a user's choice, so it cannot be rebuilt. |
| `face_people` | The current person for each face, and whether software or a user decided | What searches read. |
| `answers` | Face, person, yes / no / not sure, user, time | Only added to, never edited. The user is empty once that account is removed. The newest answer for a face and person counts, unless it was undone. This is the record that must survive everything. |
| `undone_answers` | An answer that no longer counts, user, time | Only added to. Disappears together with its answer. |
| `scan_jobs` | Photo file, state, attempts, why it was skipped | The waiting list. |
| `leases` | A waiting file that a helper works on: a random key, when it ends, and the file as it was | Ends after 3 minutes, unless the helper says that it is still there. |
| `places` | Town, country code, coordinates, number of people, and the city if it is a district | Loaded from GeoNames. The details are under "Place names". |
| `nightly_backup` | When the last daily backup was tried, why it failed, and when the last good one was made | One row at most. See "Daily backups". |
| `preview_space` | The size of all previews, and when that was counted | One row at most. |

**Rules**

- Identify photos by content hash, and store paths relative to their source. So the folder can be connected in another place later without a new scan.
- The database refuses to change an answer, and refuses to delete a face, photo or person that still has answers. Code that is asked to delete one deletes its answers first, on purpose. To merge two people, add copies of the answers for the person who stays, then delete the old ones. Leave out undone answers when copying, or they count again.
- To find out what people said, never read `answers` alone. Use `newest_answers` or `STANDING` in `matching.py`, which leave out the undone ones.
- `photos.copy_of` leads from a copy to the photo that is shown instead, and `faces.copy_of` from a face in it to the same face there. Both can be rebuilt. A list or count of photos needs `IS_SHOWN` from `shown.py`, or it shows a picture twice.
- `face_people` can always be rebuilt from `face_vectors` and `answers`. "Matching" says what that means for groups.
- When only the recognition model changes, keep the rows in `faces` and calculate new vectors.
- Vectors from different models are never compared.

## Scanning

1. **Find.** Go through the connected folder, or receive an upload. A new or changed file gets a `scan_jobs` row. Unchanged size and modified time means the file is skipped. `folder.py` does this in the scanner, after the server has stored the request. Details are below.
2. **Identify.** Calculate the content hash. If the photo is already known, only record the new location.
3. **Read.** Decode the image, turn it upright, and read the date and coordinates. Never guess a missing date. `photos.py` does this, and gives a `SkipReason` when it cannot. The web interface turns that reason into a sentence.
4. **Preview.** Save a preview of about 1,280 pixels on the long side.
5. **Find faces.** Run YuNet at more than one scale, because it handles faces from about 10 to 300 pixels. Boxes are cut off at the edge of the photo.
6. **Describe faces.** Align each face and calculate its vector. SFace scales its own input. `recognition.py` says what the scanner gets, and `opencv_faces.py` does the work for this step and the one before. The server process never loads OpenCV. Besides the scanner, only `example_worker.py` and `helper_worker.py` do.
7. **Look for copies.** See "The same picture".
8. **Match.** Compare the faces with those people have confirmed, using the two limits below, and group the rest. This has its own short transaction after the photo is saved. The newest photos come first.
9. **Look for similar photos.** After everything else, also after movies. See "Similar photos".

The scanner takes jobs with `SELECT … FOR UPDATE SKIP LOCKED`. Each photo is saved in one transaction, so a restart never leaves half a photo behind (`S3`). A photo that keeps failing is marked as skipped, with a reason (`A5`).

`scanner.py` is the loop, and `scan.py` handles one photo. How they stay reliable:

- **Order.** Uploads come first, and photos that failed before come last. Movies come after all photos, see "Movies". Between two photos, the scanner looks for a request to check the folder.
- **Attempts.** An attempt is counted and stored before the work starts. A photo that fails 3 times is skipped, even if it kills the scanner each time by using up the memory. Being stopped politely does not count.
- **Not the photo's fault.** When the folder is off, a file has vanished or the disk is full, the attempt does not count, and the scanner tries again after 5 minutes. It goes on with other photos. For the first two it also asks for a folder check, which forgets vanished files and tells the owner about the folder. A check that a person asks for ends the wait.
- **Locks.** During the slow work it holds only an advisory lock on the job, which keeps other scanners away and disappears when the scanner dies. It is given back at once when the work ends, because Postgres notices a closed connection only a moment later. The transaction that saves a photo calls `wait_for_other_changes` before anything else, as deleting does. Then it checks that the file is still the same one, and otherwise throws the result away.
- **Previews.** A preview gets its final name just before that transaction ends, so every photo has one. Previews are deleted under the same lock, and only when no photo needs them.
- **Tidying up.** When it starts, and every 10 minutes, the scanner finishes deletions, and deletes previews without a photo, what a killed backup or restore has left, and files in `incoming/` that are older than a day. What cannot be deleted is tried again the next time.
- **Lost previews.** When it tidies up, the scanner also looks for photos without a preview, for example after restoring a daily backup. It puts all their files back on the waiting list, because one of them may be in a folder that is off. For a photo that is in the library already, only the preview is made: nobody looks for faces again, so faces, names and answers stay as they are (`P5`). An upload whose file is gone is left alone, or it would wait for ever. A helper does the whole work for such a photo, but only its preview is used.
- **Stopping.** Reading and finding faces happen in one separate thread, always the same one, because the models must not be shared between threads. When asked to stop, the scanner abandons that work. If one photo takes more than 10 minutes, the scanner ends, and Docker starts it again.

**Progress and previews**

- `GET /api/scan` counts files that are done, waiting and skipped, in the folder and in uploads. It leaves out files that are not photos.
- `GET /api/photos` lists scanned photos in pages, the last added first.
- `GET /api/photos/<id>/preview` checks the login every time. The browser may keep a preview, but has to ask before it shows it again.
- The Photos and Photo folder pages ask again every 2 seconds while something is waiting.
- The speed comes from the last 30 photos that were finished, within 10 minutes. Files that are done at the same moment count as one: their photos were known already, so nobody scanned them.

**Checking the connected folder**

- `FACE_PHOTO_FOLDER` in `deploy/.env` names the folder on the computer. The containers see it as `/photos`, read-only.
- A changed file is hashed at once, and so is a new file with the same size as a known photo. This recognises moved, renamed and copied photos without scanning them again (`A7`).
- A photo is missing when no file holds it any more. It stays in the library, with its faces and answers, until the owner removes it (`A8`).
- When the folder cannot be read, or suddenly holds no files, nothing changes. Files below a subfolder that cannot be read do not count as missing.
- What a check finds is stored 1,000 files at a time, in one transaction. On a computer like the Mac, the first check of 100,000 files takes 15 seconds, and a later one less than 2, with about 210 MiB for the whole scanner.
- Hidden files and links are ignored. A link could lead out of the folder.

**Several folders** (`A1`, `A8`). With `FACE_PHOTO_FOLDERS_DIR` instead of `FACE_PHOTOS_DIR`, every folder in that one is a photo folder of its own. `folders.py` says which there are now, and `sources` has a row for each.

- **Each is checked for itself,** with its own time and its own problem. So a folder that is off, empty or no longer allowed keeps all of its photos, and the others go on.
- **An empty one is always a problem,** even if it never held a photo. A folder that is not connected is an empty one on the disk of the Pi.
- **A folder that hangs** cannot be interrupted. So the scanner looks through a folder, and reads photos, in a thread of its own (`reach.work_on`). It asks every few seconds whether the folder still answers, and leaves the thread behind after 30 seconds without an answer.
- **A photo that moves from one folder to another** keeps its faces, as within one folder. In between, it can look as if it was gone. So nothing can be removed until all folders are checked, and the scanner checks them again when one was disconnected.
- **Folders come and go while Face runs.** When a folder is no longer there at all, the owner has disconnected it. Nothing happens to its photos. The "Photo folder" page then offers to remove them (`folder.forget`), except those that are also somewhere else. That works only while the folder is not there.

**A folder on a NAS** (`A10`, `A11`, `D6`)

- The scanner looks for new photos every 15 minutes without being asked. `FACE_CHECK_FOLDER_MINUTES` changes that, and 0 turns it off. A NAS may not put its disks to sleep while someone looks that often. So `FACE_QUIET_HOURS`, such as `21:00-7:00`, says when it does not look, in the time zone `FACE_TIME_ZONE` (`quiet.py`). Whatever somebody asks for still happens, and waiting photos are still scanned. For the same reason, the scanner tidies up the uploads on a NAS only twice a day, and not in the quiet hours.
- It skips the folders that a Synology NAS keeps for itself, such as `@eaDir` and `#recycle`.
- A NAS that is off does not fail, but keeps everyone waiting. So the server asks `reach.py` first, which gives up after 3 seconds. Only one thread waits for each folder, however many people ask. Search and previews need nothing from the NAS.
- **Times.** SMB counts in steps of 100 nanoseconds. So `times.py` compares them only that exactly. An upload gets the time of the server in full seconds, after it is closed. Otherwise the time that SMB shows first is not the one that the NAS keeps.

**Uploads**

- `storage.py` decides where the app's own files go, in the `storage` volume: `uploads/` and `previews/`.
- **The name of the file** is the date of the photo: `uploads/2026/03/202603121122.jpg` was taken on 12 March 2026 at 11:22, as the camera's clock showed it. `upload_names.py` makes these names, so that people can find photos without the app.
  - More photos from the same minute get `-2`, `-3` and so on, even if one is a JPEG and the other a PNG.
  - Without a date, a photo keeps its name, in the folder of the month of its upload. Names that differ only in capital letters count as the same, because many disks and network shares cannot tell them apart. Characters that Windows does not allow become `_`.
  - The ending stays, in small letters. The content never changes.
  - The date comes from the process that checks the upload, and is checked like any other input.
- **The name a photo came with** is in `uploads`. The app shows that one in the list of uploads and next to the photo, and a downloaded file gets it.
- **Uploads from before this** stay in `uploads/<content hash>/<file name>`. Nothing depends on the kind of path any more.
- An upload is saved in `incoming/` first, and moved only after `photos.py` could open it, in a process of its own. The size limits are the same as for scanning. One upload is checked at a time. If its sender leaves before the end of the check, it is not kept.
- Uploading a photo again changes nothing. Deleting an upload deletes the photo, its preview, faces and answers, unless the connected folder also holds that photo (`A9`).
- The owner can delete every upload. Family members can delete only photos that nobody else has uploaded, see "Family accounts".
- **A deleted file is never forgotten.** The transaction that deletes an upload also writes its path into `unfinished_deletions`. The file is deleted after that, and the row last. Month and year folders that are empty then go too. If the disk refuses, the answer is 202 instead of 204. Then, or if the server dies in between, the scanner deletes the file later.
- **Uploading the photo again** in the meantime works. It gets the same name if the old file can be deleted at that moment, and another one if not.
- **No file is ever overwritten.** An upload takes these steps, and only the short ones in the database keep others waiting. So a NAS that hangs holds up nobody else.
  1. Choose a name that neither the database nor the disk has, and write it into `unfinished_deletions`. From then on, no other upload can get it.
  2. Give the file that name with a hard link, which fails if something is there already. Then the next name is tried.
  3. In one transaction, add the upload to the library and remove the row.
- If the server dies in between, the row is still there, and the scanner deletes the file after an hour.
- **Before a file is deleted,** it must still be the one that was uploaded, by its size and time or by its content. If somebody has changed it or put another one there, it stays on the disk.
- **Uploads that the database does not know** are never deleted for that reason alone, because a lost database would then also cost the uploads.

**Uploads on another disk** (`A12`). With `FACE_UPLOADS_DIR`, uploads are in a folder of their own, such as on the NAS, and previews stay in `FACE_STORAGE_DIR`.

- People can look through the folders of years and months there, without the app.
- A file cannot move from one disk to another in one step. So `incoming/`, and the work folders of a backup, exist on both disks. `Storage.file` says what belongs where.
- Without the NAS, its place is an empty folder. Nobody but root may write to that one, so that no upload ends up under it. Uploads are refused then, deletions are finished later, and a backup is refused instead of leaving them out.

## Help from another computer

The owner's Mac can help with a long scan (`S6`). `make help-scan` starts the program `face-scan-helper` there, in the same image as the app. It fetches waiting photos from the server, finds the faces and sends them back. The scanner of the server keeps working at the same time.

| File | What it does |
|---|---|
| `helper_routes.py` | The addresses, and allowing a command |
| `helpers.py` | Lends photos, checks results and stores them |
| `scan_helper.py` | The command: how much to do at once, and stopping |
| `helper_connection.py` | How the command talks to the server and logs in |
| `helper_worker.py` | The processes of the command that open photos |
| `version.py` | Whether both sides are the same |

**Allowing it.** The command never sees a password and never talks to iam. iam needs no change for it.

1. The command asks `POST /api/helper/login`. It gets a secret, which it keeps in memory, and a short code, which it shows.
2. The owner opens `/help-scan` on the website and logs in through iam. `?to=help-scan` brings them back there. The server knows this one page by its name, so a link cannot lead anywhere else.
3. The owner types the code. The page says what they allow. A link never fills in the code, so nobody can get the owner to allow a command with one click.
4. The command asks every 3 seconds with its secret, and gets its token once.

- **Only the owner, and only through iam.** `sessions` holds what iam said, so a login with the password is told apart, and the page then offers to log in through iam.
- An attempt ends after 10 minutes. At most 50 wait at the same time, and a new one takes the place of the oldest. The database holds only hashes of the secret, the code and the token.
- Wrong codes count like wrong passwords: after 5, each further try has to wait. There are 25 billion codes.
- **The token** is good for 24 hours, and only for the routes with `HELPER` in `rights.py`. The cookie of the website is not good for those. The command keeps it in memory only.
- **It ends** when the command stops, when the owner ends it on `/help-scan`, and when the owner changes the password. A role that was taken away in iam works like for the website: that login can still allow a command until it ends, which takes at most 7 days. When the token ends during a scan, the command shows a new code and then goes on.

**Lending photos**

- An advisory lock cannot last from one request to the next. So a helper gets a lease in `leases` that ends after 3 minutes, and the command renews all of its leases every 5 seconds. The scanner and other helpers leave a photo with a lease alone, and helpers leave a photo alone that the scanner has locked.
- **Closing the Mac** costs nothing: its leases end, and somebody else gets the photos. Stopping with Ctrl+C gives them back at once: each lease belongs to a login, and goes with it. The same happens when the owner ends the help. No attempt counts.
- **A photo that fails** or kills the process that looks at it counts as an attempt, because the command itself survives that and says so. After 3 it is skipped, as in the scanner.
- A photo that needs more memory than the Mac has is left to the scanner of the server, for an hour.
- When the NAS is off, the server puts its photos off as the scanner does, and the command waits. Files and results have threads of their own, so a NAS that does not answer holds up only the helpers.

**What the server does not believe**

- **Which photo it is.** The server calculates the content hash while it sends a file, and keeps it in the lease. Nothing in the result says which photo it belongs to. If the server knows the photo already, the result is ignored (`A7`).
- **Everything else is checked:** sizes, numbers, the number of faces, the length of each vector, and the model. The size, date and coordinates of the photo can only come from the helper, because the server never opens the photo.
- **The preview** arrives as plain pixels, and the server makes the JPEG from them, with the same steps as the scanner. So it decodes nothing, and needs no process of its own for that. A harmful photo that took over the helper cannot put a harmful file among the previews. The price is about 4 MB for each photo on the network.
- **What the photo looks like,** for finding copies, comes from the helper too. A wrong answer can keep two copies apart, but hides nothing, because the scanner then compares the previews itself. If a helper sends none, the scanner makes it from the preview.
- `finish` in `scan.py` then stores the result, exactly as for the scanner.
- **Both sides have to be the same version,** because only faces that the same steps found can be compared. `version.py` compares all Python files of the app and the libraries for photos. A test shows that the scanner and a helper store the same, down to each byte of the previews.

**On the Mac**

- Several processes look at photos. They give up the same rights as those in "Opening photos from users", but each opens many photos, because loading the face models takes longer than using them.
- The number of processes depends on the processor and the free memory. Each says how much a photo needs before it decodes it, and waits until there is room. A few more threads fetch the next photos meanwhile.
- The container gets nothing from the Mac except the address. It has no volume, cannot write to any disk, and Docker does not keep what it says. Its processes are the first to be stopped when memory runs out.
- The certificate of the server is always checked. Plain HTTP works only for this computer.

Measured in the sandbox on a MacBook with 10 processor cores and 8 GB, everything on the same computer, with generated photos of 12 megapixels and 5.6 MB: the scanner did 5 photos a second, and a helper 5.5 with one process, 13 with four and 14.5 with seven. The server needed 0.05 seconds of one core for each photo, and the database 0.02 more while 20,000 photos were waiting. On the Pi, both take longer. Each photo sends about 9 MB over the network, so Wi-Fi can be what limits the speed.

## Place names

- `find_place` in `places.py` gives the nearest town within 30 km, or none. The limit is wide enough for national parks. A photo close to the coast gets the nearest town on land, and one further out at sea gets none.
- The list is `cities500` from GeoNames: towns with more than 500 people, and the seats of small regions. A shortened copy is in the repo, because GeoNames changes its files daily and keeps no old versions. `server/tools/shorten_geonames.py` makes it and explains how to renew it.
- GeoNames lists many districts without naming their city. The script works that out from the city's population, so a photo in Montmartre belongs to Paris. This can also join a small town to a large city right next to it.
- `face-update-database` loads the list after the database changes. If the list has changed, it looks up all photos again, so no photo keeps a town that is no longer listed.
- The database holds country codes. The browser can turn them into names with `Intl.DisplayNames`, without a list of our own.
- GeoNames must be credited (CC BY 4.0). The bottom of every page does that after logging in.

## The map

The page "Location" shows where the photos were taken (`F7`). `world_map.py` gathers them, `map_routes.py` has the addresses, and `web/src/map/` draws the map without a library.

| Address | Gives |
|---|---|
| `GET /api/map` | The circles and names of towns on a part of the map, for one zoom |
| `GET /api/map/photos` | A page of the photos in one circle, like search results |
| `GET /api/map/places` | Countries and towns with their number of photos and their part of the map, and how many photos have no location or no town nearby |

**Places on the map** are fractions of its width and height, from 0 to 1, in the usual square picture of the world (Web Mercator). Only `world_map.py` and `prepare-map.ts` know the formula. Both ends of the map meet at the date line, and the map goes on there without an edge. A part of the map across that line has a right side of more than 1. Places closer to a pole than 85 degrees are shown at the edge.

**Circles**

- The server counts photos in squares of 32 pixels. The square with the most photos takes the squares around it, up to 64 pixels away, then the fullest one that is left, and so on. A circle is 56 pixels wide and in the middle of the photos of its fullest square, so two never overlap.
- It always does this for the whole world, so moving the map never changes a circle. The zoom, column and row of the fullest square are enough to find its photos again.
- The page asks for half a screen more on each side, and only again when someone leaves that or gets to another whole zoom. In between, it moves the circles itself.
- Photos with the coordinates 0, 0 have no location: `photos.py` treats them so, because cameras write that when they do not know.

With 20,000 photos, each answer took 10 to 60 milliseconds, and up to 0.3 seconds if every photo is in a place of its own. This was measured on a MacBook, with the test database. No index is needed.

**Land, borders and names**

- `far.bin` and `near.bin` hold the outlines from Natural Earth, which are in the public domain. The second one is five times as exact, and only loaded after zooming in. They are packed JSON, 158 and 882 KB. `web/tools/prepare-map.ts` makes them from the npm package `world-atlas` and the lakes, and explains how to renew them. They are in the repo, like the list of towns.
- **Which borders.** The map shows the same countries as the place names from GeoNames. Natural Earth also draws who controls an area, for example a border between Crimea and the rest of Ukraine, or through Cyprus. The script leaves those out, because GeoNames lists the towns there under Ukraine and Cyprus.
- The lakes come from Natural Earth itself, because the package has none. They are drawn on top of the land, together with their islands.
- The browser knows the names of the countries. Those of towns come from `places`, the largest first. `TOWN_SIZES` says from which zoom on a town is named.
- The land is drawn on a canvas, which is only a picture for screen readers. `map.css` holds its colours. The circles are buttons on top of it.
- `licences.ts` adds the licence to `licences.txt`.

**What is in the address, and what is not.** A country or town is in the address of the page, such as `/location?country=PL`, as on the search page. The part of the map and the chosen circle are not. They can show where someone lives, almost to the house. Browsers offer old addresses to everyone who uses them, and many send them to other devices through the maker of the browser. So the page keeps them in the state that belongs to an entry of the browser's history. Going back and reloading bring back the same map and photos, but a copied address does not. The requests of the page do contain them. The browser does not list those, it never stores the answers, and our log leaves out what follows the question mark.

**Using it**

- `useMapMoves.ts` follows the mouse, wheel, trackpad and fingers, and `view.ts` does the calculation. Fingers on the map never scroll the page, so on every phone there is room beside the map for that.
- The map can have the focus. Arrow keys then move it, and + and − zoom. Buttons do the same.
- The list of countries and towns is an equal way to the same photos, and a link skips the map. On small screens the list starts closed.
- Photos open in the viewer at `/location/photos/<id>`.
- **From a photo to the map.** The place next to an open photo is a link. It opens the map with the photo in the middle, and shows the photos of its circle. The page works out which square the photo is in, and the server answers with the circle that this square belongs to. Like everything about the map, where that is stays out of the address.

## The same picture

The library can hold a picture in several sizes and formats, such as a HEIC original, a JPEG export and a smaller copy on the NAS. Lists, searches, counts, questions and the map show it once (`A13`).

| File | What it does |
|---|---|
| `look.py` | Says whether two pictures are the same |
| `copies.py` | Finds copies, chooses the one to show, and keeps what people say about them |
| `twins.py` | Finds the same face in two copies |
| `shown.py` | Leaves copies out of lists, and counts them |

**Nothing is merged.** A copy stays a photo of its own, with its files, faces and answers. Only `copy_of` says that another photo is shown instead. `work_out_again` in `copies.py` takes all of that back, and the scanner then starts from the beginning. It does so by itself when `KEY` in `copies.py` changes.

**Finding copies.** The scanner does it after each photo, from the previews alone. So it needs neither the photo folder nor a new scan, also in a library from before.

1. Each photo has a look: the picture in 8 by 8 squares, with their light and colours. It is made during the scan, in the same process as everything else about the photo. Postgres finds the photos with a similar one.
2. The proportions have to be the same, and so has the time when it was taken, if both photos have one.
3. The two previews are put on top of each other and compared in six ways, such as the largest difference in a small and in a larger spot. All six have to be small. A photo has to be the same as every copy that a picture has already.
4. Two photos with the same size and format have to look exactly the same. Otherwise they could be two shots of a burst.

In doubt, both are shown. Plain pictures, such as snow, fog and night, and photos with less than 800 pixels on the long side are never compared, because too little tells them apart.

**Which one is shown:** one whose file is there, then the one with the most pixels, then the format that cameras make (HEIC, JPEG, others), then the one that was there first. It changes when files come and go. A photo with a date or place is never hidden behind one without.

**What people say always wins** (`P5`).

- **Faces.** An answer on any copy counts for the face that is shown, also after another copy is shown, and after the one with the answer is deleted: its answers are then repeated for the copy that stays. A face that somebody answered about, and that nobody found in the photo that is shown, is added there.
- **Answers that contradict each other** keep two photos apart. When the answers agree later, the scanner compares them again.
- **"Not the same picture"** in the viewer separates a copy for good, and `different_pictures` remembers it. Everyone with an account can say it, and undo what they said themselves. The owner can undo it for everyone. A copy that was separated keeps the answers given on its own faces. The others stay with the photo that was shown.

**How well it works.** Measured with made-up pictures in eight kinds of scenes. Half of them were used to choose the limits. The other half gave nearly the same numbers: 152 of 176 copies found, after 148 of 176.

| | Result |
|---|---|
| Copies with enough detail and at least 800 pixels: other sizes, JPEG, WebP, saved twice, other colour profiles | 300 of 352 found. Most of the others were sharpened, made smaller in a rough way, or had very strong colours of an iPhone. |
| Snow, night and plain pictures | None found, and none joined wrongly |
| Moved or turned a little, cropped, black and white, brighter, more contrast, warmer, with a date | Never taken for a copy |
| Closed eyes on a small face, and small retouched places | Taken for a copy in 28 of 192 pairs |
| Stronger or weaker colours | In 8 of 224 pairs, all on a grey page |
| A smaller copy of another shot in which nothing had moved | In 64 of 224 pairs, but never if both photos have the full size |

The owner has accepted that this is wrong now and then, because the viewer shows every copy and can separate it. The nearest picture that has to stay apart is 8 percent beyond the limits: a printed date on a copy with 800 pixels. `tests/test_look.py` checks both sides with made-up pictures. After changing a limit, measure again, and change `KEY`.

**Speed,** with 24,000 photos, 4,000 of them copies, on a MacBook: finding similar photos takes 4 ms, comparing two previews 12 ms, and joining two photos 6 ms. If somebody has answered about a face in them, joining takes 0.2 seconds, because the faces like it are matched again. Searches and lists take as long as before, within 2 ms.

**In the web interface,** a photo with copies has a small mark with their number in every grid. `PhotoCopies` in the viewer lists them with a small picture, size, format and file, and opens each to compare it.

## Similar photos

Version 4 groups photos that look alike, so that people can pick the best one and get a list of the other files (`G1` to `G8`). Face only lists them. It never deletes or changes a file because of a choice.

| File | What it does |
|---|---|
| `alike.py` | Says whether two previews look alike |
| `lookalikes.py` | For the scanner: puts photos into groups |
| `favourites.py` | The groups as people see them, what they choose, and the report |
| `favourite_routes.py` | The addresses |

**Two different things.** "The same picture" hides copies everywhere, so it has to be certain. Here nothing is hidden and a person decides, so the limits are looser. Neither changes what the other does.

**What a group is**

- All photos with the same `group_id` in `lookalikes`. It is only a number, and a photo without one stands alone. Movies never have a group.
- Copies of one picture (`photos.copy_of`) are always in the same group, even before the scanner has given them a number.
- A group is listed when it has at least two files that are not missing. So one photo that is stored in two folders is a group too. A page shows the files, not only the photos, because the files are what fills the disk.
- The web address of a group holds the number of any photo in it, such as `/similar/12`. So it still works when the groups change.

**What people choose** is a row for each photo in `lookalike_choices`:

- `favourite`: the best one. `photo_file_id` says which of its files stays, if it has several. Until somebody chooses another one, it is the file that was there first, in a connected folder rather than in the uploads. When the chosen file gets another name or place, the check of the folder follows it if it is certain which one it is now. Otherwise people choose again. The number stays when the file is deleted or its folder is no longer connected, so that is noticed too.
- `other`: somebody had it on the screen when they chose the favourite. `favourite_id` says which one. Next to another favourite, it counts as not seen.
- `kept`: it stays as well. It is no longer counted in its group, but the page of the group still shows it, for taking that back.

`files` is how many files the photo had then. When it gets more, the group is open again until somebody has looked at them. Taking back a choice sends what is on the screen, or the favourite, so the choices of another group that has joined this one stay.

**The state of a group** is never stored. Of its photos with files, those that are not kept decide it:

| State | When |
|---|---|
| `kept` | At most one file is left that is not kept, and at least one photo is kept |
| `decided` | Exactly one favourite, and every other photo is `other` next to it. None of them has more files than when it was chosen. |
| `open` | Everything else, such as a new photo that nobody has seen, two groups that became one, or a favourite whose file is gone. If only the chosen one of its files is gone, that counts as long as several others are left. |

Only decided groups are in the report. So no file is ever listed next to a favourite before somebody has seen both.

| Address | Does |
|---|---|
| `GET /api/lookalikes?show=open&page=1` | A page of groups, those with the most files first, and how many there are of each state. `left` says how many photos still have to be compared. |
| `GET /api/lookalikes/{photo_id}` | The group of this photo, with all files and choices, the next open group, and the one before it in the list, whatever its state |
| `PUT /api/lookalikes/{photo_id}/favourite` | Makes this photo the favourite. The body has `seen`, the photos on the screen, and can have `file_id`. |
| `DELETE /api/lookalikes/{photo_id}/favourite` | This photo is no favourite any more, and the photos next to it count as not seen. Kept photos stay kept. 409 if another one is the favourite now. |
| `PUT` and `DELETE /api/lookalikes/{photo_id}/kept` | Keeps this photo as well, and takes that back |
| `PUT /api/lookalikes/{photo_id}/all-kept` | Keeps all photos in `seen`, or takes that back with `kept: false` |
| `GET /api/lookalikes/report?page=1` | The files of all decided groups, and the totals |
| `GET /api/lookalikes/report.csv` | The whole report as a file, with commas, or with semicolons for Excel in Polish (`?separator=semicolon`) |

**In the web interface,** the pages are at `/similar`, `/similar/<photo>` and `/similar/report`. Visitors do not see them.

- The page of a group sends the numbers of all photos it has loaded as `seen`, so a photo that came later is never taken for seen. It sends one change at a time, and then asks for the group again.
- A photo opens in the usual viewer, which moves only within the group. The page passes two buttons to it in `extra`. Each shows its key, which comes from `lookalikes.keys` in the texts: F and K in English, U and Z in Polish. The order stays until the viewer is closed, also when someone keeps a photo and it moves on the page.
- The setting that turns single keys off is the same as for the questions.
- On phones, the table of the report scrolls sideways, and the page does not.

**Finding groups.** The scanner does it when there is nothing else to do, for about a second at a time. Everything comes from the previews, so it needs neither the photo folder nor a new scan, also in a library from before. New photos go first.

1. Each photo gets a look: the picture in 8 by 8 squares, as if all photos were equally bright. Unlike in "The same picture", small and plain photos have one too. Postgres finds the photos with a similar one.
2. OpenCV looks for the same spots in both previews, and for the way to move, turn and enlarge one picture so that it lies on the other. A burst or a crop needs only a little of that, and more is refused.
3. Then most of the picture has to show the same. So somebody in it may have moved.
4. Fog, snow and white walls have no such spots. They have to be nearly the same as they are.

How strict this is depends on the time between the two photos. The limits are in `alike.py`.

| Taken | What is alike |
|---|---|
| Within a minute | The same scene, in three quarters of the picture |
| At an unknown time | In nine tenths of it, and with a closer look |
| Further apart | Nearly everything. That is meant for copies and edited photos, because a clock can be wrong. |

**No chains.** In a long series, each photo is like the next one, but the first is nothing like the last. So a photo joins a group only if it is like more than half of the pictures in it. Of a large group, 7 are compared, spread over its time. Two groups become one when more than half of the pairs between them are alike, of up to 5 pictures each. Copies of a picture count once.

**What changes later**

- When two photos turn out to be copies of each other, the copy moves to the group of the photo that is shown. That photo is then compared again, in case both groups belong together.
- A photo without a preview waits until the preview is back. So do others that should have been compared with it. `count_left` does not count photos whose files are all gone.
- The number of a group comes from the same sequence as the numbers of photos, so it is never used for another group.
- When `KEY` in `lookalikes.py` changes, all groups are made again. `lookalike_choices` stays as it is.

**How well it works.** Measured with made-up pictures of ten kinds, such as streets, beaches, rooms, pages of text, screenshots, fog and lights at night. Three places of each kind were used to choose the limits. These are the results for five others. Real photos can be harder, and only the trial (T63) can say how much.

| Pairs that were found | Within a minute | Unknown time | Further apart |
|---|---|---|---|
| Burst: the camera and the people moved a little | 150 of 150 | 150 of 150 | 115 of 150 |
| Up to a minute later: about three times as much | 148 of 150 | 111 of 150 | 44 of 150 |
| Other sizes down to 320 pixels, HEIC, WebP, with a date | 300 of 300 | 300 of 300 | 300 of 300 |
| Brighter, more contrast, stronger colours | 150 of 150 | 146 of 150 | 132 of 150 |
| Cropped by 4 percent or a tenth | 100 of 100 | 94 of 100 | 73 of 100 |
| Black and white | 42 of 50 | 16 of 50 | 15 of 50 |
| **Wrong:** another place of the same kind | 0 of 300 | 0 of 300 | 0 of 300 |
| **Wrong:** the same place on another day, with other people and light | does not happen | 2 of 120 | 0 of 120 |

Edited photos usually keep their time, so the first column counts for them. Not found: photos that were turned by 90 degrees or mirrored, and most with less than 100 pixels. After changing a limit, measure again with `uv run python tests/bursts.py --start 100` in `server/`, which takes about a minute, and change `KEY`.

**Speed,** in the sandbox on a MacBook: about 60 ms for each photo in bursts of 8. Opening a preview takes 11 ms, and comparing two 10 to 14 ms. With 20,000 photos, finding similar looks takes 4 ms. Up to 40 opened previews are kept during one such second, and nothing after it. It never runs beside an unfinished movie, because on k3s there is no memory for both.

## Matching

`matching.py` decides who each face is. The scanner calls it after every photo, so groups appear while a scan is still running (`S5`).

| Similarity to a person's confirmed faces | Result |
|---|---|
| At or above the upper limit | Added automatically |
| Between the limits | Added to the "Is this Anna?" list, in `questions` |
| Below the lower limit | Grouped with similar unnamed faces, or left alone |

**Limits**

- `RULES` in `matching.py` is the only place with the limits and the model they belong to. `docs/prototype-results.md` says where the numbers come from.
- After a change to `RULES`, the scanner goes through all photos again in the background, without scanning them. Guesses can change, answers cannot. Each photo remembers the limits it was matched with, so this can stop and go on at any time.
- Before switching to a new model, calculate its vectors for all faces, starting with the confirmed ones. A photo keeps its old guesses until all its faces have new vectors.

**People**

- Only faces that people confirmed attract others. Faces added by the software do not, because a person could then slowly turn into someone else.
- Compare with a person's individual faces, not an average. This is what lets one person look different at 2 and at 12 (`P6`).
- The most similar person counts, as in the prototype. The app asks only about people who have a name and are not hidden.
- "Yes" fixes a face to a person. If several people have a "yes", the newest counts. "No" rules that person out for that face permanently (`P5`).
- After "not sure", the software never adds that face to that person. It asks again only when a face confirmed later reaches the upper limit.
- The back of a head attracts others like it once it is confirmed. So the page with the questions advises "not sure" for those, even when the person is right.
- Two faces in one photo are almost never the same person. The software adds only the most similar one to a person, and asks about the others. A person may still say yes to both.

**Movies** (`M6`)

- Each moment is a face like any other. A confirmed moment attracts faces in photos too, and the other way round.
- "Two faces in one photo" means two moments that overlap, for people and for groups. So Anna can be in many moments of a movie. Moments that only touch count as overlapping, because both faces were found in the picture at that time. In doubt, the app then asks instead of adding someone twice.
- For each person and movie, only the most similar doubtful moment is a question. The next one follows at once after an answer, also after "not sure". A "yes" often settles the others, which have the same light and clothes. Until it is their turn, they are grouped like other unnamed faces.
- `movies` in `RULES` can hold an upper and a lower limit for movies. It is empty until T56 has measured them, and movies then use those for photos. Setting it matches only the movies again, without a scan. Groups have one limit for both.
- Two moments of a stranger in one movie are a group already. The list of groups starts with those in the most photos and movies, so that such strangers come last.

**Undo**

- `undo_answer` adds a row to `undone_answers`. The answer itself stays, but everything then works as if it was never given, also after a rebuild.
- The answer before it counts again. If there is none, the software decides again, so the question comes back. This way a slip of the finger never costs an earlier answer (`P5`).
- It undoes one particular answer. If someone else has answered since, that newer answer still counts.
- An undone answer still keeps its person or group from being removed, because the record must not lose it.
- Moving, confirming and taking away faces give the numbers of the answers that they stored. `POST /api/faces/undo` takes those back in one step. If the action also made a new person, and nobody has said anything else about them since, that person goes too.

**Groups**

- A face joins a group when it is similar to more than half of its faces, so one face in between does not connect two people. Two groups join when more than half of all pairs are similar. For large groups, 100 faces of each are compared.
- The limit for this is the upper one. Grouping two faces without asking needs the same certainty as adding one to a person.
- Two faces from one photo are never in the same group, unless a person says so.
- A group stays as it is when its photos are matched again. When two groups join, the larger one keeps its number. A group with fewer than two faces disappears.
- The software never removes or joins away a person who has a name, is hidden or has answers. Such a person can end up without any faces.

**Rebuilding.** People and questions depend only on the vectors, the answers, and which people are named and hidden, not on the order of events. `rebuild` therefore gives the same result as going step by step. Groups can come out differently, because nobody has confirmed them. An action that has to survive, such as naming or hiding a group, must record a "yes" for each of its faces.

**Changing people.** Code that changes people or answers calls `wait_for_other_changes` first, and then `record_answers`, `undo_answer`, `answers_changed` or `person_changed`. These update all matches and questions at once. Only putting faces into groups is left to the scanner, which does it a moment later.

**Queries.** Statistics are often outdated during a scan. The queries in `matching.py` are written so that Postgres then still chooses a fast plan. Measure with 50,000 faces after changing one. With 3,000 movies of 10 moments on top of that, one answer took 0.3 seconds, and matching a movie 0.2 seconds, on a MacBook with Postgres limited to two cores.

## Search

`search.py` finds photos by people, dates and places. `search_routes.py` turns a web address into such a search, so every search can be reopened from its address. It explains each part of the address and each reason to refuse one.

- `GET /api/search` gives a page of photos and the total. `order=oldest` runs the dates the other way. Without it, the newest come first. Photos without a date are last either way. `GET /api/search/choices` gives the countries, towns and dates that occur in the library.
- **People.** A photo has to show everyone in `with` and nobody in `without`. Only `face_people` counts, so an open question is not a match. Hidden people and unnamed groups can be searched too, but the number of a group can disappear when the scanner joins groups.
- **Photos or movies** (`M8`). `kind=photo` or `kind=movie` limits a search. Without it, both are results. It works together with everything else.
- **Dates.** They have no time zone. `from` and `to` are days on the camera's clock, and both count fully.
- **Photos without a date or place.** A range of dates cannot judge a photo without a date, so that photo is not a result. The answer counts such photos in `left_out`, together with the values that find them: `date=none`, `place=none` for photos without coordinates, and `place=no_town` for photos more than 30 km from any town. Only photos that fit the rest of the search are counted. Without a range, photos without a date are normal results and come last.
- **Missing files.** A photo whose files are missing is still found, because it stays in the library until the owner removes it.
- **Pages.** The last taken come first. `next` holds the date and number of the last photo on a page, so photos that are added or deleted in the meantime never repeat or hide another one.
- **No answer is not an empty answer.** Unknown people and towns, and searches that contradict themselves, are refused with a reason.

With 20,000 photos and 50,000 faces, a search took less than 0.1 seconds with Postgres limited to two cores, also with outdated statistics. It needs no index of its own. With 3,000 movies of 5 moments on top of that, a search took up to 0.2 seconds, without any statistics and without that limit.

**The search page** is at `/search`, with the same parts in its address as `GET /api/search`. It passes the address on as it is, without `limit`, so the server alone decides what a search means. `/search?with=7` shows the photos of person 7. `searchAddress.ts` reads and writes addresses.

A result opens in the photo viewer at `/search/photos/<id>`, followed by the same search. `useResultNeighbours` gives the photos before and after it, and asks for another page of results only when someone gets to the border. Closing the viewer does not search again.

- **The form** holds a draft. Only the Search button changes the address. Each search is therefore one step for the Back button, and half a date is never searched.
- **Results** stay until the next answer arrives. An answer that comes after a newer question is ignored. The number of photos is in one `status` area, which is read aloud once for each answer.
- **Pages** have `after` in their address. The way back to newer pages is kept in the browser's history, because an address cannot tell it. Someone who opens the address of a later page gets a button to the first page instead.
- **Nothing found.** The page lists the conditions, and how many photos there would be without each one. It asks the server for that, with one small search for each of the first 8 conditions.
- **Refused searches** get a sentence and links that lead to a search that works, such as the same one without a person who is gone.
- **On a phone,** the form closes after each search and says in one sentence what was searched, so that the results come first. A button opens it again. On computers it is always open.
- **People** who are hidden, unnamed or gone are not offered, but are shown when an address contains them, so that they can be removed.

## Searching with an example

Someone can search with a face in the library, or with a photo from outside it (`F3`). `similar.py` finds the photos, and `similar_routes.py` has the addresses.

| Address | Gives |
|---|---|
| `GET /api/search/similar?face=<id>` | Photos with faces like this one |
| `POST /api/search/example` | The faces in a photo from outside, with their vectors, the people they probably are, and a preview. The photo is the plain body. |
| `POST /api/search/similar` | Photos with faces like a vector from the answer above |

**Results**

- A photo is a result when one of its faces reaches the lower limit in `RULES`. The most similar face of a photo decides its place. The page says that these faces look alike, and are not always the same person.
- **The photo that the example is in** is not a result. A photo from outside that is also in the library is one, because that is worth knowing.
- **A person's answer wins** (`P5`). A face is left out when someone said "no" about it and the person of the example, or the other way round. So are faces that are confirmed as someone with another name, if the example is confirmed too. "Not sure" leaves out nothing. The page says how many photos are left out. For a photo from outside, nobody has said anything yet.
- **Hidden people** are found. Hiding keeps strangers out of the list of people, and here someone asks for one face on purpose.
- `next` holds the similarity and number of the last photo on a page, so photos that are deleted in the meantime change nothing else.

**Names for the faces in a photo from outside**

- `recognise` in `matching.py` decides what the scanner would do with these faces in a new photo, with the same code and limits. Only a face that the scanner would add without asking gets a name. So only one face in a photo can be a certain person, and faces that only the software added attract no others.
- A face keeps its number if the match is doubtful, or if the most similar person is a group without a name.
- **It is a guess,** so the page says "Probably Anna". If two people with the same name are in the photo, it says "Face 1, probably Anna" and "Face 3, probably Anna".
- **Hidden people** keep their name, as in the photo viewer.
- Answers about faces in the library count as always, but nobody has answered anything about a face from outside. A copy of a photo in the library can therefore get a name that someone rejected there. The scanner would do the same with such a copy.
- The server looks for names after the process with the photo has ended. No connection to the database is held before that. It compares the vectors itself and does not send them to Postgres.
- With 50,000 faces this took 0.1 seconds when 14,000 of them were confirmed, and 0.3 seconds when all were.

**A photo from outside is never kept**

- **In the server,** the photo goes from the request into a pipe, part by part. It is not read as a form, because the framework writes large form files to the disk. The server never holds the photo as a whole.
- **At the other end of the pipe,** `example_worker.py` finds the faces, in a process of its own that ends after one photo. It gives up the same rights as the process in "Opening photos from users", so it cannot write files, and leaves no memory dump when it crashes. It knows no names either: the server adds them to its answer.
- **If the person leaves,** the server stops that process at once. It also does so after 2 minutes, or when no part of the photo arrives for 30 seconds.
- **Logs** contain only the address and the status. The address is the same for every photo. The file name is never sent, and recognised names are only in the answer. A failure is logged without its reason.
- **In the browser,** the photo, the vectors, the names and the page of the results are only in the memory of `ExamplePage`. They are not in the address or the history, so they are gone after leaving or reloading it. The address of a result that someone opens names only that photo of the library.
- **Between pages,** the browser sends the vector again. The server checks its numbers and its model like any other input.
- "Add this photo to the library" is an ordinary upload, which sends the file again.

**Why a process of its own.** Handing the photo to the scanner would mean storing it somewhere, and waiting during a long scan. Loading OpenCV in the server would keep that memory in use forever, and a harmful or very large photo could take the website down with it. Starting a process for each photo costs a fraction of a second, which is part of the times below.

- One photo is looked at at a time. Those who wait hold no thread, and their photo waits in their browser.
- The process lets others go first. On Linux it is also the first to be stopped when memory runs out.
- Measured on a MacBook in Docker, including the start of the process:

| Photo | Time | Most memory |
|---|---|---|
| Less than 1 megapixel | 0.3 seconds | 170 MB |
| 12 megapixels | 0.5 seconds | 400 MB |
| 48 megapixels | 0.8 seconds | 660 MB |
| 200 megapixels | 2 seconds | 2.2 GB |

The server itself used 120 MB before and after. Finding the similar faces took less than 0.1 seconds with 50,000 faces, 6,000 of them similar. On the Pi, a very large photo from outside and another one in the scanner at the same moment can together need more than the 4 GB planned for the app.

**In the web interface**

- `FaceLink` leads from each face in the viewer to `/search/face/<id>`. That address can be opened again, also at a later page.
- `/search/example` takes a photo from outside. With one face it searches at once, and with several it asks which one. A recognised face has its name on the outline, on its button and above the results, and a link to the page of that person.
- Both use `SimilarPhotos`, which shares its parts with the search page.

## Changing people

`people.py` holds what users can do with people, and `people_routes.py` its addresses. It stores what users say as answers, and leaves the guesses to `matching.py`. This is what makes every action outlive a new scan, a rebuild and other limits.

| Action | What it records |
|---|---|
| Name a group, hide it, or show it again | "Yes" for each of its faces |
| Rename, hide or show a person with a name | Nothing. Guesses stay guesses. |
| Move faces to a person | "No" for the person they were with, "yes" for the new one. Moving a face to where it already is confirms it. |
| Move faces to a group, or take some away from it | The same, and "yes" for the faces that were in the group and stay there |
| Take faces away from a person | "No" |
| Merge | Copies of the answers that should win, with their user and time, and "yes" for each face of a group. See below. |
| Choose the main picture | The face in `main_face_id` of the person, and "yes" for it. For a group, "yes" for all its faces. |
| Go back to the automatic picture | Empties `main_face_id`. The face stays confirmed. |
| Delete a person | Deletes the answers about them. Photos and faces stay. Similar people get the faces, and the scanner groups the rest. |

- **Moving away from a group** that only the software knows records no "no". It would keep an empty group forever, and the "yes" is enough.
- **Moving pulls others along.** Faces that look like a moved one can follow it at once, because it is now confirmed. Faces with an answer never do.
- **Merging.** Faces that are one of these people now stay with the merged person, even after a "no" about one of the others. For all other faces, a "no" about one of them counts for the merged person, and so does "not sure" if there is no other answer. A "yes" that a later answer overruled is not copied, because it would become the newest. A name is never lost to a group.
- **The main picture** (`P9`) stands for a person wherever they appear. `summaries` in `people.py` decides which one it is: the chosen face, or else the largest confirmed one, or else the largest.
  - **Choosing confirms.** Someone who picks a face to stand for Anna says that it is Anna. A guess could otherwise go to someone else after a new scan or other limits, and the choice with it (`P5`).
  - **It counts only while the face is this person.** After moving the face or taking it away, the app picks one again. The choice is not deleted, so it is back when the face comes back, for example after correcting a mistake. The person who gets the face does not get the choice.
  - **When its photo is deleted,** the choice is gone, and the app picks one again.
  - **After merging,** the choice for the person whose name stays wins, and then the one for the person whose number stays. If neither has one, the choice for the others is used.
  - A face that belongs to someone else by now is refused, because choosing a picture must not move it.
- **Names.** Spaces at the ends and double spaces are removed. A name that exists already, whatever its capitals, is refused with the people who have it. The user can then merge them, or say that there really are two.
- **What is refused:** taking all faces away from a group, and deleting a group. The scanner would only make it again. Hiding is the way to get rid of it.
- **Several users.** Actions take turns, and the newest wins. If a person or face is gone, for example because the software has just joined two groups, nothing at all is stored.
- **Pictures of faces.** `GET /api/faces/<id>/picture` cuts a square of at most 256 pixels from the preview, each time it is needed. That takes about 10 ms, works while the folder is off, and leaves no more face data to delete. The price is that faces that are tiny in a photo look blurred.

With 50,000 faces, naming a group of 6,000 takes about 1 second, and so does merging two people with 14,000 faces together.

**The People page** (`PeoplePage.tsx`) shows people with a name, then groups with the largest first, and hidden ones on request.

- Naming goes from group to group: type a name, press Enter, and the next field has the focus. `NameForm` offers known people while someone types.
- A group keeps its place on the screen whatever happens to it. During a scan, new groups are added at the end, numbers change in place, and a group that is gone says so. A group that was named or hidden stays there as well. The list is sorted again only by "Update the list", or when a name could not be saved because the group is gone.
- After a scan or a change, the page looks a few more times, because the scanner makes groups a moment later.
- Hiding does not ask first, and can be taken back at once.
- A field above the people with a name leaves only those whose name has the typed letters (`P10`). The page has all names anyway, so the browser does this alone. The typed text is kept with the page in the history, for coming back from a person, and never in the address.

**The page of a person** (`PersonPage.tsx`, `/people/<id>`) shows all faces in pages. Confirmed ones say so in words. A group has the same page without renaming, merging and deleting.

**Time travel** (`TimeTravelPage.tsx`, `/people/<id>/time`) is the same photos and movies, from the newest to the oldest. `?order=oldest` turns that around. Photos without a date stay at the end either way. The gallery uses the search, with `order`, and groups the page by year. Opening a photo keeps that order.

- The main picture is at the top, with whether a person chose it, and has a star in the list of faces. "Use as main picture" needs exactly one chosen face. The button that goes back to the automatic picture never disappears, so the focus is not lost.
- `SamePerson` asks before every merge, because it cannot be undone. It also shows the people from a "name taken" answer, and offers to use the name for someone else.
- Moving, confirming, taking away and hiding never ask, because a person can correct them. Moving asks only when the typed name is taken.
- After moving, confirming or taking away, the message offers Undo. It stays when someone goes to another page, until they close it or another message comes. `useUndone` tells the pages to look again.
- `useGiveFaces` says who some faces are, with a known person or a typed name. The Questions page and the page with similar faces use it too.
- `useChange` runs one change at a time and loads everything again afterwards, because moving a face can pull others along. If a person or face is gone, it says that nothing was saved.

## Asking about doubtful faces

`question_routes.py` and the Questions page ask "Is this Anna?", one face at a time (`P4`). Every user may answer.

- `GET /api/questions` gives the number of open questions and the next 10. Each has up to 4 confirmed faces of the person, the most similar first. With `limit=0` it only counts.
- `POST /api/questions/answers` stores an answer, and `POST /api/questions/answers/<id>/undo` undoes it. Family members can undo only their own. Both give the next questions too, because an answer can close, change or add others.
- `first` in a request names the face on the screen. Its question stays first while it is open, so it is not replaced by a more similar one.
- "Someone else" moves the face to another person or a new one, with the same request as the page of a person. `instead_of` names the person in the question, so the answer about them is "no".
- An answer counts even if its question has just been closed. What a person says about a face is always worth keeping.

How the page stays quick without mixing up answers:

- It shows the next question at once, and sends the answers in the background, one after another. It uses the list from the server only when nothing else is on its way.
- It accepts an answer only when the picture of the face has been on the screen for a third of a second. A double click or a second key press therefore never answers the next question.
- If an answer cannot be saved, the page says so and asks that question again.
- Undo goes back through the answers given since the page was opened.
- "Show the whole photo" opens the viewer on top of the question, for a movie at the right moment. The face in question stands out there. The photo is not in the address, so the question and the answers to undo stay as they are.
- The keys are in `text/en.ts` and `text/pl.ts`, because they depend on the language. `useKeys` ignores them in text fields, while a dialog is open, and together with Ctrl, Cmd or Alt. People can turn them off, as WCAG 2.1.4 asks. The browser remembers that.
- The menu shows the number of open questions. It asks for it once for each page someone opens, and does not announce it.

## Family accounts

`iam.py` talks to the login service, `login.py` holds the logins, `accounts.py` what the owner does with accounts, and `rights.py` who may use which route.

**Logging in through iam** (`U9`)

iam is a login service that the owner runs. It speaks OpenID Connect: a code that is good for one minute and one use, with PKCE, and no secret that Face would have to keep. Its guide is `docs/integration.md` in the repo `rarugitu/iam`.

1. `GET /api/login/iam` makes three random values, keeps them in a cookie for 10 minutes, and sends the browser to iam.
2. The person logs in there with a passkey. iam sends the browser to `/api/login/iam/back` with a code.
3. The server exchanges the code for a signed note, and checks the signature, who made it, whom it is for, its age, and the random values. So nobody can log someone else in to an account of their choice.
4. The note says who this is and which roles they have in Face. Then Face makes a login of its own, as for the password. iam is not asked again.

- **Roles.** Without `owner` or `family`, nobody gets in. With `family`, someone gets an account at their first login, found by their number in iam and never by their name. If the name is taken, a number follows it. The role `owner` opens the first account, so there is always exactly one owner, and no route changes a role.
- **The owner has two names.** The first account keeps the name from the setup, because the password belongs to it. Each login through iam also stores the name from there, and people see both, such as `anna (Owner)`. The database makes that text (`shown_name`). Family members have only their name from iam.
- **Nobody gets in through iam before the first account exists.**
- **How long.** These logins last 7 days, and those with the password 30. Only a new login shows whether iam still lets someone in, so that is how long a role that was taken away can still work. Removing the account in Face ends its logins at once.
- **Logging out** also ends the login at iam. Otherwise the next person at the same computer would be in with one click.
- **When iam cannot be reached,** the login page says so. The first account has a password for that. Nothing contacts iam before someone wants to log in.
- **The address of the website** has to be the one that iam knows. `FACE_ADDRESS` names it, also because Traefik takes the HTTPS away before the server sees a request. Without it, the server uses the address of the request, and 127.0.0.1 instead of `localhost`.
- iam must use HTTPS. The only exception is this computer, for the stand-in in the tests.

**Accounts** (`U4`)

- **Removing** deletes the name and the number in iam, and ends all logins at once. Everything that person added stays (`P5`): photos, names and answers. Only whose they were is forgotten, because that is data about a person who has left. The history then says "Someone whose account was removed". Whoever still has a role in iam can log in again, as somebody new. Old backups still hold the removed account, and restoring one brings it back.
- Whoever is removed while an action of theirs is waiting for its turn gets a 401, and nothing of it is stored.
- **The owner account** cannot be removed.

**Visitors** (`U10`)

- The owner can let everyone look without a login. Then all routes with `VISITOR` in `rights.py` also answer without one. They only read, and a test holds a second list of them.
- Two of them are searches with a POST: for faces from outside, and with a photo. That photo is opened like every other, see "Opening photos from users".
- What stays closed: uploads, questions, the history of a face, because it names family members, and everything that changes something.
- The web interface leaves out all of that. `useMayChange` tells the parts of a page.
- The server looks this up for each request, so switching it off works at once. It is not restored from a backup, because the library may then be somewhere else, where more people can reach it.

**Rights** (`U5` to `U7`)

| In `rights.py` | Who |
|---|---|
| `ANYONE` | Also without a login |
| `VISITOR` | Everyone with an account, and also without a login if the owner allows it |
| `FAMILY` | Everyone with an account |
| `OWN` | Everyone for what they did themselves, and the owner for everything. The route checks whose it is. |
| `OWNER` | Only the owner: accounts, the connected folder with its missing photos, deleting people, and allowing a computer to help |
| `HELPER` | Only a command that the owner allowed, with its own token. No login of the website. |

- The guard in `login.py` looks up every request there. A route that is missing is only for the owner, and a test fails until it is added.
- Everyone sees the same photos and people, and may name, correct, merge and hide people. Only the owner deletes them, because that cannot be undone and takes the answers of everyone along. Undo after moving faces works for whoever moved them, and for the owner.
- **The same photo from two people** is stored once, with both in `uploaders`. Then only the owner can delete it, because each of them trusts that it is there. That stays so when one of the two accounts is removed. Uploads from version 1 belong to the owner.
- The web interface leaves out what someone may not do. The Photos page says why some photos have no Delete button, and the pages for the owner say so to others.

**The history of a face** (`U8`)

- "History" next to a face in the photo viewer shows who confirmed, moved or rejected it, and when. `history_routes.py` answers it.
- Answers that one person gave at one moment are one action, such as "Eve said that this is Tom, and not Anna". They are undone together, but only for this face, also when the action named a whole group.
- The owner can undo every action, and family members their own. "Undo" above says what happens then. An old action can be undone while a newer one counts. The history says which ones a newer answer has replaced.
- The order is that of the answers, and not of their times. After merging two people, the copy of an old answer can be the newest one. It keeps its user and time. Answers that merging left out are not in the history any more, and neither are those about a deleted person.
- Renaming a person says nothing about a face, so it is not in the history.

**Two people at the same time.** Actions take turns, and the newest answer counts for everyone. The older one stays in the history, so the owner can bring it back by undoing the newer one. Pages do not change by themselves when somebody else does something. They show it the next time they load.

## Viewing

`viewer_routes.py` answers the photo viewer, and `originals.py` opens the original files.

| Address below `/api/photos/<id>` | Gives |
|---|---|
| (nothing more) | Size, date, place, files, faces and copies. From the database alone, so it works when the folder is off. |
| `/different` | `POST` says that this copy is not the same picture, and `DELETE` with a number undoes it. See "The same picture". |
| `/neighbours` | The photos or movies next to it in the list of all, with their kind and length |
| `/full` | The photo in full size, in a form that the browser shows upright |
| `/original` | The original file, unchanged and with its own name, to be saved |
| `/movie` | The original of a movie, in the parts that the browser asks for. See "Movies". |
| `/stills/<at_ms>` | The picture of a moment in a movie. `photo_routes.py` answers it, like previews. |
| `/original/state` | Why there is no original now, or nothing. An image or a download cannot say why it failed. |

**Opening originals**

- A path comes from the database, and is opened folder by folder without following links, so it cannot lead out of the folder.
- The size and time have to be those of the scan. If only the time is different, the content hash decides. A changed file is never sent.
- If several files hold the photo, the first that can be opened is used. Otherwise the answer says why: `folder_off`, `no_access`, `changed` or `gone`. The preview still works (`D6`).
- Files are sent in parts, and never held in memory as a whole (`sending.py`). Downloads are never opened by the browser, and their name is encoded, because it can contain anything.

**Full size**

- JPEG is sent as it is, because every browser turns it upright. So are PNG and WebP without a stored rotation.
- HEIC is sent as it is only to browsers that list `image/heic` in their `Accept` header, as Safari does. Others get a JPEG.
- Everything else, such as a rotated PNG or print colours, becomes a JPEG too. This uses the same code as scanning, so the outlines of the faces fit.
- A process of its own converts the photo, see "Opening photos from users". The server itself only reads the details at the start of a JPEG, in Python alone, to see whether it can be sent as it is.
- Only one photo is converted at a time, and those who wait hold no thread. Converted photos are not stored, but the browser may keep them as it keeps previews.

**In the web interface**

- `PhotoViewer` lies on top of the page that lists the photos. That page stays as it is, and tells the viewer which photo comes before and after.
- `useViewer` keeps the open photo in the web address, such as `/photos/12`, together with the search behind it. The page and the photo need routes that share one element, as in `App.tsx`.
- The page with similar faces (`SimilarFacesPage.tsx`) says who the face is, and lets people change that, also when nothing similar was found. Similar faces that they tick go to the same person in the same step, from all pages of the results.
- `FaceLink` leads from a face to its person, and to similar faces. For a face in no group, "Who is this?" leads to the similar faces as well, because its name can be given there. The page of a person leads back to the photo of each face, and to a search for all their photos.
- Outlines are fractions of a box with the proportions of the upright photo, so they fit at every size. The list of faces next to the photo holds the same names for screen readers. `faceActions` adds buttons and links to each face there.
- Fingers swipe to other photos, and zoom in to the full size. `useTouch.ts` listens to them and `gestures.ts` does the calculation, without a library. A swipe that starts at the edge of the screen is left to the browser, which goes back with it. Every photo and the full size can also be reached with the buttons.
- The photos before and after the open one lie beside it on one strip, out of sight, and come in with the finger. `strip.ts` moves the strip and lets it glide, without React and without drawing the photos again. A quarter of the width is far enough to go on, and so is a short, fast movement. When nothing follows, the photo resists and goes back. A finger can stop a glide and swipe on. If it is not known yet what follows, the swipe waits for that. Phones that ask for less movement (`prefers-reduced-motion`) change photos at once.
- The viewer loads the details and the preview of one photo on each side ahead. When that photo opens, it keeps its element, so nothing is loaded or drawn anew. Its details are asked for once more, because they can have changed. Screen readers and the keyboard do not notice the photos beside the open one.
- The arrow keys show other photos. In full size they look around instead. Single letters do nothing, because they would get in the way of speech control.

## Movies

Version 3 finds people in movies (`M1` to `M12`). Built, but not yet measured with the owner's movies (`T56`).

**A movie is a row in `photos`,** with its kind and length. So its files, date, place, people, answers, backup, and everything that lists or searches photos work as they are. Lists that must not mix the two say so themselves.

**A moment is a row in `faces`,** with the time of its best picture, and when the face came and went. So names, questions and corrections work as for photos, too.

**Reading a movie** (built, in `movies.py`)

- **FFmpeg does it, used from Python through PyAV.** The Dockerfile builds both, as it builds libheif: without GPL parts, and with nothing but MOV and MP4, H.264 and HEVC. What is not in there cannot be attacked. `make check-updates` covers FFmpeg, and `smoke-test.sh` checks what is in the image. Its messages are switched off, because they can describe the movie.
- **It works without any rights,** as "Opening photos from users" describes. It gets an open file and no path. A process that gives up its rights has to call `movies.warm_up` before it gives up opening files.
- **Mostly key pictures are decoded.** Those are complete in themselves, and the file has a table of them. One is taken about every second. Where two are more than 1.5 seconds apart, the pictures between them are decoded as well, without those that no other picture needs, and one is taken about every second at even distances. Ten seconds of a made-up movie took 0.3 seconds for HEVC in 4K, in a sandbox on the MacBook with three threads, and 0.8 seconds with key pictures 5 seconds apart. Check the distance with movies from real phones.
- **Times are those of a browser,** rounded up to a millisecond, so that jumping there shows the same picture. This includes movies that were cut on the phone, which still contain the part that is not shown.
- **Never in memory as a whole.** Photos are read at once and end at 300 MB. Movies are read in parts, also for the content hash. Movies above 8K are skipped as too large. Reading one in 8K took 560 MB, and in 4K up to 330 MB.
- **HDR** (HLG and PQ) is turned into the normal colours of a screen by FFmpeg. Otherwise the pictures are pale. The tests compare grey, white and skin with the right values. The first HDR picture takes about half a second longer, for a table of colours.
- **The date** is what the clock showed, as for photos. iPhones store that. Most Android phones store only the time in UTC. Some Samsung phones add the distance to local time, and for the others `FACE_TIME_ZONE` gives it. Without that setting, the movie has no date.
- **Damage.** A movie that was cut off, or has some bad parts, keeps its good pictures. After a bad part, everything up to the next key picture is left out. Without a single good picture, the movie is damaged. When the NAS is off, that is an error and not damage.
- **To make lost previews again,** `pictures_at` gives exactly the same pictures for the same times.

**From pictures to moments** (built: `M4` `M5`)

1. `movie_worker.py` finds and describes the faces in each picture, with the same models and steps as for photos.
2. `moments.py` joins faces in pictures that follow each other when their place and their vectors fit. Up to about 3 seconds without the face, such as a turned head, do not end a moment. Another scene does, because then the place or the vector is different. Two faces in one picture are never joined.
3. Each moment keeps its best picture: a large, sharp face that looks into the camera. Its position and vector become the row in `faces`. The picture itself, a still, is saved like a preview in `previews/<2 characters>/<hash>/<time>.jpg`. Faces are cut from it, and moments that are best in the same picture share it.
4. The preview is the picture with the best face. Without any face, it is the first picture that is not nearly black.

- **Left out** is only a face that was seen once and is hopeless: tiny, blurred and in profile. Of a crowd, the 30 largest faces in a picture count, and a movie keeps its 500 best moments.
- The limits in `moments.py` are first guesses that work with made-up movies. T56 measures them.

**Matching** is built (`M6`), and works as for photos. "Movies" under "Matching" has the three differences.

**Scanning** (built: `M1` `M3`)

`movie_scan.py` handles one movie at a time. It uses the waiting list, the locks and the attempts of `scan.py`.

- **Photos first.** `MovieScanner.go_on` works for about a second and then returns to the loop in `scanner.py`. So photos that arrive during a long movie, folder checks and matching all go on, and a photo waits for about a second at most. On k3s, a photo stops the movie, see "Memory" below. The process that reads the movie goes on in the meantime, with a lower priority.
- **What the process says** comes through a pipe, and is checked like the words of a helper: sizes, times, numbers and the model. The scanner makes the JPEGs itself, from plain pixels. Stills go to a folder in `incoming/` at once, so they do not fill the memory. They get their names just before the transaction ends that stores the movie, as for previews.
- **Stuck** means 10 minutes without any progress, however long the movie is. Then the process is stopped, and the attempt counts, as after a crash. The scanner itself goes on.
- **Not the movie's fault** is a folder that does not answer, an error while reading, and a file that changes meanwhile. The attempt does not count.
- **After a restart,** a movie starts again from its beginning, because phone movies are short.
- **Without an end.** A damaged movie can give pictures for ever. So it may go on for 10 minutes more than twice its length, and after that the attempt has failed.
- **Memory.** On k3s, the process gets 75% of what the scanner may use, and the scanner the rest while there is a movie. That is enough for a movie in 4K with HDR, which needs up to 850 of 936 MiB. But it is not enough for the face models in the scanner: with them and a photo, it needs 400 MiB and more, and not 312. So photos and movies take turns there. The scanner closes its models before a movie, and a photo stops the movie, which starts again after all photos. After 3 stops, the movie goes on to its end, and photos wait for that, so that every movie ends at some time. The scanner counts this in memory only. With Docker Compose, the process has 1.5 GB, and photos are scanned beside it. A photo that fails there stops the movie and gets a second try, so that no photo fails because of a movie.
- **Live Photos.** The movie half has the name of its photo, and is left out. If the photo arrives later, the scanner notices it before it reads the movie. If the movie was scanned already, the next folder check removes it from the library, unless somebody has said something about a face in it. Then it stays a movie (`P5`). Other movies can have the name of a photo too, because cameras start counting again. So a movie in the library that is longer than 5 seconds stays, and a file above 20 MB is always a movie. A smaller one that is new is left out, because a folder check opens no movies.
- **Lost stills** come back like lost previews: only those pictures are made, and nobody looks for faces again.
- **Helpers** get no movies, because the Pi should manage 10 hours alone.
- **Progress.** `movies_waiting` in `GET /api/scan` and `GET /api/folder` says how many of the waiting files are movies. The speed and the time that is left are only about photos.

**Copies.** Only exact copies are recognised, by their content. `copies.py` leaves movies out, so that a movie is never hidden behind a photo that looks like its first picture.

**In lists and searches** (built: `M7` `M8`)

- **The same names everywhere.** Each item of a list has `kind` and `length_ms`, which is empty for photos. `shown.py` has the columns. A face in a list also has `seen_from_ms`, `seen_at_ms` and `seen_to_ms`.
- **Every number of photos includes the movies,** and a number called `movies` beside it says how many of them are movies. The web interface makes "9 photos and 3 movies" from both. In the connected folder, files that wait are told apart by their names.
- **A movie is listed once,** however many moments fit. Among similar faces, the most similar moment counts.
- **In the web interface,** `PhotoGrid` shows the length on the picture, and screen readers hear it in words. The choice between photos and movies is hidden while the library has no movies, unless the address asks for them.
- **A moment in an address** is `?at=` with thousandths of a second, such as `/photos/12?at=12400`, next to the search behind the movie if there is one. `movieTimes.ts` makes and reads it. Links lead to when the face comes into view. `&face=` says which one is meant. `useViewer` gives it to the viewer as `at`, keeps it out of the search, and drops it when someone goes on to another photo or closes the viewer.

**Playing** (built: `M9` to `M12`)

- **`/api/photos/<id>/movie` sends the original** in the part that the browser asks for (`Range`). Safari plays nothing without that, and jumping to a moment needs it. `sending.py` reads the header: one part at a time, and everything else gets the whole file. `/original` is the download, as for photos, and `/full` refuses movies.
- **The path, the size and the time are checked as for any original,** for every part. If only the time is different, the content hash decides, but a movie takes long to read. So `KnownContents` in `originals.py` remembers what a file holds for as long as its size, its times and its place on the disk stay the same. `/original/state` never reads a whole movie. It says that one is there until playing it has shown that it has changed. Only those who want the same movie wait while it is read, and photos have threads of their own. If a file changes while it is sent, the answer ends early, so that nobody saves a mixture of two files.
- **A thread is only borrowed while the disk is read.** A browser that has paused holds none, and there are few for reading and for opening originals. So a NAS that hangs leaves the rest of the website alone.
- **MOV files are called `video/mp4` too,** because Chrome does not know their own name (`video/quicktime`).
- **`/api/photos/<id>/stills/<at_ms>` sends the picture of a moment,** with the rules of previews. It only knows the times in `faces.seen_at_ms`.
- **Nothing of a movie is loaded before someone presses Play.** Until then the viewer shows the preview or the picture of a moment, also for the movie beside the open one. `MoviePlayer` is only there while it plays, with the controls of the browser. It goes when someone moves on, and then the browser stops loading.
- **The browser decides whether it can play a movie,** by failing. Some play only the sound when they do not know HEVC, so a movie without a width counts as a failure too. The viewer then asks `/original/state`, says what is wrong, and offers the pictures and the download. Play tries again.
- **Who is in it, and when,** is in `MovieMoments`, and `moments.ts` sorts it: first those in the search, then others with a name, then the rest. The chosen moment stands in the address, as `?at=` and `&face=`, because two people can come at the same time. So it is still there after coming back from the page of a person. Below it are the same actions as for a face in a photo.
- **The keys and fingers of the player** are its own: the arrow keys while it has the focus, and the lowest 96 pixels for fingers. Everywhere else they change photos.

## Phones

Login, search and viewing are made for phones too (`D5`), from 320 pixels wide, upright and sideways. The other pages only have to fit.

- There are no components of their own for phones. The end of `style.css` and of `viewer.css` changes the layout in two steps: for everything that is used with fingers, and for small screens. Neither applies to a computer with a mouse, unless its window is narrower than 480 pixels.
- What fingers touch is at least 44 by 44 pixels, and text at least 14. Text fields have 16, because Safari on iPhone zooms in on smaller ones.
- `index.html` does not ask for the whole screen (`viewport-fit=cover`), so phones keep the page clear of their notch by themselves.

**As an app** (`D7`). `web/public/app.webmanifest` tells browsers the name, the icons and that Face gets a window of its own. Browsers offer that only over HTTPS, or on the computer itself.

- **Without a connection,** `web/public/no-connection.js` shows a page that says so, and opens Face again once the connection is back. It is a service worker, which browsers keep after someone has opened Face once. The page is a part of that file, with its texts in both languages, because nothing else can be loaded then.
- **It stores nothing.** Otherwise photos and names would stay on each phone, also on a lost one or after an account was removed. Nobody gets an old version after an update either. It only looks at opening a page. Pictures, downloads and the way to iam go past it.
- An installed app on an iPhone has its own cookies, so people log in once more there.
- After a change to `icon.svg`, `node icons.mjs` in `web/` draws the other icons again. `no-connection.js` holds a copy of it.
- In the viewer, the buttons stay at the top. Upright, the details follow below the photo, and sideways they are beside it. In full size, the photo gets all the room.
- The full size starts with one pixel of the photo on each pixel of the screen, which is two or three times smaller than on a computer. Zooming in stops at two page pixels for each pixel of the photo, and zooming out leads back to the whole photo.

## Opening photos from users

Harmful image files are a known way to take over the program that decodes them. The server holds the password of the database, can read all photos and is the only part with access to the internet. So it never decodes a file from a user. `apart.py` sends the photo through a pipe to `photo_worker.py`, which checks an upload or converts a photo for full size, and ends after one photo. Photos to search with go to `example_worker.py`.

**What such a process cannot do.** `confined.py` takes these rights away before any part of the photo is read:

- It gets no settings, so there is no password in it.
- It can open no file and no connection, not even to read. What it needs is loaded before, by `photos.warm_up`. A part of Pillow that loads later would make good photos look damaged, and a test compares the results.
- It cannot write to files, start programs, or look into other processes and stop them. The last one uses Landlock, a part of Linux. On a system without Landlock, the server still hides its own memory and settings from it.
- With Docker Compose, it can use 4 GB of memory. The largest photos that the app takes need less: 8 bytes for each pixel, and 15 for WebP, so 3 GB for 200 megapixels. Beyond the limit, the reason is "too large".
- It lets others go first, and on Linux it is the first to be stopped when memory runs out.

**The server** stops the process after 2 minutes, or when the person leaves. It checks the answer like any other input, also the date that gives an upload its name. A process that crashes, hangs or answers nonsense counts as a failed photo, and is logged without details.

**Speed.** Starting a process takes about 0.1 seconds, longer than opening most photos. So while photos keep coming, two spare processes are started in advance, and end 30 seconds after the last photo. They have seen no photo, and each opens only one. Using a process again would be faster still, but then a harmful photo could change what happens to the photos after it.

**Memory.** One upload is checked, one photo converted and one example looked at at a time. The three do not wait for each other, so uploading many photos does not hold up the viewer. Very large photos in all three at once can need more memory than a Pi has. With Docker Compose, Linux then stops one of these processes and not the website. On k3s they share what there is, see "On k3s".

Measured in the sandbox on a MacBook with 4 processor cores, with generated photos:

| | Decoding in the server | In a process of its own |
|---|---|---|
| Uploads of 12-megapixel JPEGs | 25 a second | 12 a second |
| Uploads of 12-megapixel HEIC photos | 4.4 a second | 4.3 a second |
| Uploads of very small JPEGs | 183 a second | 17 a second |
| JPEG with 12 megapixels in full size | 3 ms | 3 ms |
| HEIC with 12 megapixels in full size | 0.25 seconds | 0.25 seconds |
| HEIC with 48 megapixels in full size | 1.1 seconds | 1.1 seconds |
| Most memory of the server, up to 48 megapixels | 845 MB | 123 MB, and 480 MB for the processes |

The scanner needs longer for a photo than an upload does, so uploads stay ahead of it.

**What still happens elsewhere**

- **Pictures of faces** are cut in the server, from previews. Those are not files from users: the scanner made them from pixels, as new JPEGs, and only a JPEG decoder opens them. Cutting one takes 2 milliseconds, and a page shows 60. A process for each would take 40 times as much work.
- **The scanner** has movies opened by a process like these, and decodes photos in its own process, which knows the password of the database but has no access to the internet. It can also write previews.

## Backup

`backup.py` makes, checks and restores backups (`R3`, `R4`). It is the program `face-backup` in the app's image, and works only with the standard input and output. `deploy/backup.sh` adds what needs the computer: the file, the question, and stopping and starting the app. The daily backups of version 2 use the same code, see "Daily backups".

**The file** is a tar file:

| Part | Holds |
|---|---|
| `about.json` | What this is, the version of the database, and totals. It comes first, so that a file from a newer version is refused at once. |
| `database/<table>.gz` | The rows of each table, as text from Postgres' `COPY` |
| `uploads/`, `previews/` | The files, as in the `storage` volume |
| `contents.json` | Size and SHA-256 of everything before it. It comes last, so half a file never has it. |

- **Why not `pg_dump`.** It is in another container than the photos, so nothing could take both from the same moment without extra steps. A dump is also a program that Postgres runs, while this file holds only data. The tables come from our own migrations, in the version of the backup.
- **New tables and columns** are included without any change here. `LEFT_OUT` names the exceptions: logins, also those of helpers, what they work on, failed logins, whether visitors may look, and unfinished deletions, which are about the disk of one computer. Restoring therefore ends all logins, because an old backup could bring back one that was ended, for example by a new password.
- **Previews are included,** although they can be made again. That would need the originals, and the connected folder may be off or not copied yet. It would also mean a new scan. They take about 300 MB for 1,000 photos.
- **New names of uploads** did not need a new number for the layout. An older version of Face would refuse such names as damage, but it refuses the newer database before that, with the right message. Backups from older versions bring their uploads back to the old places.
- **The connected folder is not included,** and neither is `deploy/.env`.
- **It is not encrypted,** because a lost password would mean a lost library. The README says what that means.
- The default folder is `~/face-backups`: outside the repo, and not in a folder that a Mac may copy to iCloud, such as Documents.

**Backing up while the app runs**

- For a moment, `wait_for_other_changes` keeps all files as they are. In that time, a transaction starts that goes on seeing the database as it is, and every file gets a second name (a hard link) in `backup/`. That takes no space, and a photo that is deleted a moment later is still in the backup.
- `backup.sh` writes to a file that ends in `.part`, reads it again completely, and only then gives it its real name.
- If the library itself has lost a file, the backup is made anyway, with a warning.

**Restoring**

- The app is stopped. The file is checked and unpacked into `restoring/` in the `storage` volume first.
- One transaction then empties the database, creates the tables in the version of the backup, fills them, and applies the newer database changes. Just before it ends, the files move to their places, next to the old ones.
- **Another photo can have the same path** in the old library. It stays, because the old library needs it if anything fails now. The restored photo then gets the next free number, and the same transaction writes that into the database.
- The end of that transaction decides which library there is. Before it, the old library is complete, and after it the new one. The same transaction lists the old uploads in `unfinished_deletions`. They are deleted right afterwards, or by the scanner if this is interrupted. Previews that the database does not know are deleted too.
- **Uploads that neither library knows** stay, because somebody may have put them there, or the database was lost. Only folders named after a hash go, because nobody but Face makes those.
- Postgres writes no errors into its log during this, because they would show the rows.
- If something kills a backup or restore, the scanner deletes `backup/` and `restoring/` when it tidies up. Uploads that a restore had already moved before it failed stay in the volume, unused. They are not deleted automatically, because a lost database would then also cost the uploads. Restoring the same backup again uses them.

A backup of 1,000 photos with 50,000 faces and 414 MB took 15 seconds, and restoring it 17 seconds.

## Daily backups

On the Pi, `nightly.py` saves the database on the NAS every morning (`R7`). It is the program `face-nightly-backup` in the app's image. The CronJob in `deploy/k3s/base/backup.yaml` starts it.

- **The file** is the same as above, with `only_database` in `about.json`, and without uploads and previews. The first are on the NAS already, and the second take up to 6 GB and can be made again. An older version of Face would take such a file for a library that has lost its photos, but it refuses the newer database before that. Writing it needs no other image: `pg_dump` would have to fit the version of Postgres, and nothing could check its file without restoring it.
- **Only that job sees the folder,** and the pod that restores. Someone who takes over the server or the scanner cannot read or delete backups. So the job writes the result into the database, and the website reads it there.
- **Written safely.** The file ends in `.part` until it is complete, saved on the NAS, read again and checked. Between writing and reading, Linux is asked to forget what it holds in memory, so that the NAS has to send it. No file is ever replaced.
- **Never on the Pi.** The job opens the folder once and makes sure that it is on another disk than the folder around it. After that it uses only the open folder, not its path. If the NAS goes away, the folder does too.
- **Any network share will do.** Nothing here needs links, rights, exact times, or names that differ only in capital letters.
- **Which ones stay** is decided from the names alone: all of the 7 newest days that have a backup, and the newest of each of the 4 newest weeks and 6 newest months. After a long break, the old ones therefore stay. The new one always stays, even if the clock was wrong. Files with any other name are never touched, except unfinished ones of our own.
- **Warnings.** The website warns the owner when the last try failed, and when the last good backup is older than 36 hours. The second one also covers a job that never ran or did not reach the database. `FACE_NIGHTLY_BACKUPS` says that there should be backups at all, so Docker Compose never warns.
- **The time** is 7:30 in the time zone `FACE_TIME_ZONE`, after the quiet hours, because a backup wakes the disks of the NAS. After one that was missed, k3s starts the job up to 13 hours later, so not in the quiet hours. A lock in the database keeps two backups apart, also one by hand.

With 20,000 generated photos and 50,000 faces, a backup had 33 MB. In the sandbox on a MacBook, making it took 5 seconds and 136 MB of memory, and restoring it 2 seconds.

**Restoring one** with `deploy/k3s/restore.sh`:

- It starts a pod with the image of the server, checks the file, asks, pauses the daily backups, stops the server and the scanner, and runs `face-backup restore` in the pod. Whatever happens, it removes the pod and starts Face again. If the computer that runs it is turned off halfway, `make deploy` starts Face again.
- **Uploads are never deleted by it.** Those that the restored library does not know are added to it, and scanned as if they were new. They keep the names they came with if the old database still knows them. If a later upload has the path of one that the backup knows, it gets the next free number.
- What people had deleted before the restore stays deleted, if the file was still waiting for that.
- Missing previews come back as described under "Scanning". Previews that are still there are kept.

**Space** (`R8`). The sizes of photos and uploads are in `photo_files`, and Postgres knows its own size. The scanner looks at all previews every 10 minutes anyway, and adds up their sizes then. So the "Storage" page never looks into a folder.

## Security

- `RIGHTS` in `server/src/face/rights.py` says for every route who may use it, see "Family accounts". Every route needs a login unless it is open to `ANYONE` there, or to visitors while the owner allows that. The files of the web interface are open too, because they contain the login page. They hold no photos or names. A test goes through all routes and fails if one is open by accident, or missing in that table.
- Image files are served through the server after the same check, never from a public folder.
- Logins use a session cookie that scripts cannot read. It lasts 30 days, or 7 through iam, and the database holds only a hash of it. The password is hashed with Argon2.
- After 5 failed logins for a name, each further try has to wait: 5 seconds at first, then twice as long each time, up to 15 minutes.
- **Before anything is read.** FastAPI reads the whole body of a request before it asks for the login. `gate.py` therefore comes first. It refuses requests that change something when the browser says they come from another website, or when there is no login, except for the searches of visitors. It stops reading JSON after 1 MB, also when no length was announced. The routes that take photos and results have their own limit. The guard in `login.py` still decides about every route.
- **Names of the website.** Only requests for `127.0.0.1` and `localhost` are answered. Otherwise another website could give its own name the address of this computer (DNS rebinding), and the browser would take both for the same website. `FACE_ALLOWED_HOSTS` adds names, with commas between them. The name in `FACE_ADDRESS` is allowed too.
- **Headers.** Every answer has a content security policy that allows only the app itself, and pictures as `data:` addresses for the preview of a photo from outside. No other website can show the app in a frame, and no address is passed on to other websites. The browser never keeps JSON. A route that sets one of these headers itself keeps its own.
- **Numbers from outside** use `Id` in `ids.py`, which refuses what the database cannot hold. `test_hostile_input.py` tries such numbers in all addresses.
- Version 1 listens only on `127.0.0.1` on the Mac.
- The database, update and scanner are on a network without internet access. The server is not, because Docker needs that to publish its port. So on version 1 nothing stops the server from reaching the internet, but `make check-app` fails if it tries. On k3s a network policy covers all of them.
- The server never decodes a file from a user, see "Opening photos from users". It does not decode anything from a helper either, see "Help from another computer".
- **Containers get only what they need.** `compose.yaml` sets this for all of them, and `make check-app` tries it out in each:
  - Nothing runs as root, the database included. No container has any of root's special rights, or can get new ones.
  - All files are read-only, except the volumes and a small `/tmp` in memory. The app needs `/tmp` only for the scanner's sign of life. Postgres also has a folder for its socket.
  - The memory limits, 4 GB for each part of the app and 2 GB for Postgres, stop a part that has gone wrong from taking everything. They reserve nothing, so they may be larger than the memory that Docker has. The largest photos need about 2.2 GB. If the server reaches its limit, a process that opens a photo is stopped first, and the website goes on.
  - Docker keeps at most 30 MB of logs for each container.
- Logs never contain passwords, people's names, file names, searches or image data. The server writes one line for each request: the method, the form of the address, such as `/api/photos/{photo_id}`, and the status. Successful health checks are left out. Of an error, `logs.py` shows only its kind and its place in the code, because its text can contain anything. Uvicorn's own log of requests is off. Names are still never part of a web address, and `database.py` keeps values out of database errors.

## Updates and licences

**Security updates** come in two ways:

- **Packages** have fixed versions in the lock files, and libheif, libde265 and FFmpeg a fixed commit in the Dockerfile. `check-updates.py` asks osv.dev about all of them, and sends only their names and versions. It needs no account. GitHub runs it every Monday (`updates.yaml`), and it fails when there is a known problem. It also asks about old versions with known problems, so a check that finds nothing there fails too.
- **Python, Debian and Postgres** come from the base images, which are not covered by that check. `make update` downloads the newest ones and builds the app again. `make up` never does, so it works without internet. For that, it downloads missing base images by name once. Docker would otherwise ask the internet about them for every build, even if nothing has changed.

**Licences.** What we pass on has to come with its licences.

- The build lists the packages that really end up in the web interface, with their licence texts, in `licences.txt`. The bottom of every page links to it.
- The Python packages, the face models and the list of towns bring theirs. Those of libheif, libde265 and FFmpeg are in `/usr/local/share/licenses`.
- The build fails when a web or Python package has no licence text. `web/licences.ts` and the Dockerfile check that.

## Testing

- Tests use a real Postgres with pgvector, not a substitute.
- Most tests use a fake face model that returns fixed vectors. This makes them fast and repeatable. `tests/fake_scanner.py` runs the whole scanner with it in its own process, so that tests can kill it.
- A few tests run the real models, in `test_recognition.py`, `test_example_photo.py` and once in `test_scan.py`, on images in `server/tests/fixtures/`. Those must be generated, or openly licensed with the source noted in that folder. Never use the owner's photos.
- `test_example_photo.py` proves that a photo from outside is not kept. It runs the server on a real port, and compares all tables and files before and after each search, also when the search fails or the person leaves. It also notices files that are written and deleted again, and reads the log. It does the same for a face that is recognised.
- `test_apart.py` takes all decoders away from the server and uses it as always. It also puts harmful code into the processes that open photos, and lets others crash, hang or lie.
- `test_helper.py` runs the real command against a real server, with logins through the stand-in for iam. It also kills helpers, restarts the server, and sends wrong results. The journey `helpScan.spec.ts` starts `help-scan.sh` with its container.
- All interface text comes from one file per language, `src/text/en.ts` and `src/text/pl.ts`. A check fails if text is written directly in a component. TypeScript fails if a text is missing in Polish, or takes other parameters than in English. `text.test.ts` calls every text in both languages.
- `make check-app` starts an empty copy of the app and goes through the journeys in `web/journeys/` with real browsers. They also check every page for accessibility problems, in light and dark colours.
- `make check-app` also proves that the app works without the internet, and does not even try to reach it. From the first start to the last journey, every attempt makes the check fail and is named:
  - **iam.** `server/tests/fake_iam.py` takes its place, in the tests of the server too. It shares the network of the server, so talking to it never leaves that container.
  - **Containers.** `compose.smoke-test.yaml` gives them all a network that leads nowhere, because on the real one an attempt fails before anything is sent, and nobody would notice. `watch-network.py` starts before them and reads what they send there: questions for names, connections and other packets, over IPv4 and IPv6. At the end, each container tries to reach something on purpose, so a watcher that sees nothing fails too.
  - **The real network.** The script checks the settings in `compose.yaml` itself, and that a container on the network `inside` finds no way out.
  - **Pages.** Every journey uses the `test` from `web/journeys/offline.ts`. Requests to anything but the app go to a proxy that refuses them. ESLint reports a journey that forgets this.
- `phone.spec.ts` runs with the screen, touches and browser name of an Android phone in Chromium and of an iPhone in WebKit, and the other journeys run only as on computers. `layout.ts` measures every box on phones of four widths, upright and sideways: nothing may stick out, be covered, or be too small to read or to touch. In WebKit, Playwright cannot swipe or use two fingers, so `fingers.ts` sends the page the events of such touches. One journey follows a swipe in every picture that the browser draws, to see that the next photo comes in without a gap or a jump. How the real Safari shares touches with the page has to be tried on an iPhone.
- The journeys need several people, but the repo has one face. `web/journeys/faces.ts` stretches it or makes a negative of it while a test runs, and the real models then take it for someone else. Each journey deletes its photos and people.

- `make check-k3s` starts k3s in Docker and runs the real `deploy.sh` against it, with a stand-in for `ssh`. Disks that it connects and disconnects take the place of the NAS, and `fake_iam.py` the place of iam. It tries out what `docs/ARCHITECTURE.md` says under "On k3s". Not covered: real SMB, `face-nas`, cert-manager itself, and the Linux of the Pi.
- `make check-backup` makes a library in one copy of the app, backs it up and restores it into an empty one, with the same commands that people use. It chooses the copy with `use`, which asks Docker Compose for the names of everything it would touch, and stops unless all of them belong to the test. `test_backup.py` covers damaged files, failures halfway and backups from every older version.

## On k3s

Version 2 runs the same image, from plain manifests in `deploy/k3s/` that Kustomize puts together. `docs/PI.md` explains how to set it up.

```mermaid
flowchart LR
    browser["Browser"]
    iam["iam"]

    subgraph pi["Raspberry Pi with k3s"]
        traefik["Traefik"]
        subgraph pods["Namespace face"]
            subgraph both["Two pods, the same image"]
                server["Server"]
                scanner["Scanner"]
            end
            backup["Backup<br/>once a day"]
            database["Postgres + pgvector"]
        end
        subgraph ssd["SSD"]
            rows[("Database")]
            previews[("Previews and stills")]
        end
    end

    subgraph nas["Synology NAS, over SMB"]
        photos[("Photos<br/>read-only")]
        uploads[("Uploads")]
        backups[("Backups")]
    end

    browser -->|HTTPS| traefik --> server
    server -.-> iam
    both --> database
    backup --> database
    database --> rows
    both --> previews
    both --> photos
    both --> uploads
    backup --> backups
```

**Parts.** The server and the scanner are separate pods, because they may reach different things. Each starts with `face-update-database`, and an advisory lock (7303) lets the second one wait and find nothing to do. There is one of each, and the old one stops before the new one starts, so an old version never works with a changed database.

**The NAS** (`D6`)

- The Pi connects each folder with photos as `/mnt/face/photos/nas/<name>`, the one for uploads as `/mnt/face/uploads/nas`, and the one for backups as `/mnt/face/backups/nas`. The pods get the folders around them, with `HostToContainer`, so they see it when the NAS comes or goes, or when the owner adds a folder. A volume for each would keep a pod from starting while the NAS is off, and every new folder would need a new start.
- **SMB, not NFS,** because NFS knows only the address of a computer. With SMB, the Pi logs in as a user of its own, who has rights only where the owner gives them.
- `pi/face-nas` makes the units for systemd from the list in `/etc/face/nas-folders`, and explains every option it uses. To let Face write to a further folder, add its name next to `uploads` there.
- `readOnly` of such a volume counts for the folder itself, but not for what is connected in it. So the photos are read-only because the Pi connects them with `ro`, and because the NAS allows nothing else. `deploy.sh` refuses to go on without `ro`.
- systemd connects a folder when somebody looks into it. After 5 quick failures it would give up for good, so `face-nas` turns that off with `StartLimitIntervalSec=0`.
- A NAS that has just gone keeps the scanner waiting for about half a minute. k3s starts it again only after 15 to 18 minutes without a sign of life.

**Several computers.** `deploy.sh` asks k3s which of its nodes the named Pi is, and ties everything to that one with a `nodeSelector`. Only that one has the images, the folders of the NAS and the volumes of `local-path`. It stops if the library is already on another node.

**Next to other things.** Everything is in the namespace `face`, except the StorageClass `face-ssd` and the volumes `face-photos`, `face-uploads` and `face-backups`. These have the label `app.kubernetes.io/part-of: face`. `deploy.sh` stops if k3s has something with one of these names but without the label. It removes old images only if their names look exactly like those it makes.

**Rights.** The namespace enforces the level `restricted`: no root, no way to more rights, and only the usual calls to Linux. All files are read-only except the volumes and `/tmp`, and there is no key to k3s in any pod.

**Who reaches whom.** Everything is refused, except:

| From | To |
|---|---|
| Traefik | the server |
| the server, the scanner, the backup and what restores one | the database |
| the server | iam, and the name server of k3s to find it |

- Pods get the address of the database from k3s as a number (`DATABASE_SERVICE_HOST`). So the scanner needs no name server. Through one, someone who controls the scanner could send out data, hidden in the names it asks for.
- When iam runs in the same k3s, the server reaches it through Traefik. Then it also reaches the other websites behind that Traefik.
- k3s says nothing when it cannot apply the rules, for example because the Linux of the Pi lacks a part. Even when it can, they count only up to a second after a pod has started. So the scanner has a step before it, `cut-off`, that waits until k3s itself can no longer be reached. Without the rules, the scanner never starts.

**Memory of the server.** Face pictures are cut from previews in the server itself, four at a time. By default, Linux would keep the memory of each thread for later. After many face pictures, that was 340 MiB in the sandbox, and 820 MiB on the owner's Pi. `confined.keep_little_memory` makes large blocks go back at once, and then it is about 120 MiB in the sandbox.

**Memory.** Kubernetes stops a whole container that runs out of memory (`memory.oom.group`), not only the process that took too much. So on k3s, the processes that open photos have to stay below the limit by themselves. `confined.py` reads the limit of the container, keeps 256 MiB for the server, and gives 40% of the rest to a photo to search with, and 30% each to an upload and to a photo in the viewer. These three are the most that happens at once. With the limit in `base/server.yaml`, that is enough for the 48 megapixels of an iPhone in each: measured, they need 645 of 698 MB, and 429 of 523 MB. The scanner opens photos itself and keeps 128 MiB free. A photo that needs more fails, and the container goes on. It shares the rest with the process that reads a movie, see "Movies". In Docker Compose, each process has 4 GB as before.

**Versions.** The image is copied to the Pi over ssh, and k3s never downloads it. Its name holds the commit and a number that depends on its content, so newer base images also start a new version. Postgres gets there the same way.

**Images on GitHub.** After all checks pass on `main`, `.github/workflows/images.yaml` runs `deploy/publish.sh`. It builds the same two images as `deploy.sh`, for ARM64 only, and uploads them to `ghcr.io` as `face` and `face-database`. Each has a tag with its number, as on the Pi, and `latest`. Face also has one with only the commit. On other branches, GitHub only tries the build, and only when these files change. With `FROM=ghcr`, `deploy.sh` downloads them to the owner's computer, by the commit it has there, and copies them to the Pi as always. So k3s still downloads nothing, and the Pi needs no password for GitHub.

## Version 2 is already in view

Nothing in version 1 may block what version 2 relies on:

- All settings come from environment variables.
- Containers keep no data of their own.
- The server and scanner each have a health check.
- Database changes run as a separate step before a new version starts. In Docker Compose this is the `update` service, which uses the same image and stops when it is done.
