# Face: product requirements

- **Status:** version 0.6, approved for building
- **Date:** 2027-01-01
- **Working title:** Face (the repo name; the product name is still open)

**Changed since 0.5:** the page of a person has Time travel (`P11`). It shows that person's photos and movies from the newest to the oldest, or the other way round.

**Changed since 0.4:** version 4 finds groups of photos that look alike, so that people can pick the best one. Its requirements are `G1` to `G8`, under "Similar photos" in section 5. Face can also be installed as an app (`D7`).

**Changed since 0.3:** version 3 finds people in movies too. Its requirements are `M1` to `M12`, under "Movies" in section 5.

**Changed since 0.2:** the work is split into versions. Version 1 runs on a MacBook for the owner. Version 2 runs on a Raspberry Pi 5 with k3s and a Synology NAS, for the whole family, with up to 20,000 photos. The app is built in Python and TypeScript.

## 1. Summary

Face is a private website that finds people in your family's photos. It scans your photos, finds every face and groups the ones that look alike, and you name each person once. After that you can ask for "Anna and Tom, summer 2023, Kraków" and see the matching photos. You can also start from a photo of someone and find every other photo they are in.

There is nothing that the people using it have to install: they open a web address and log in. The app runs on hardware the family controls and sends no photos, faces or names to any outside service.

## 2. Problem and goals

Family photos are spread over a Mac, Apple Photos and a NAS, in folders with names like `IMG_4312`. Finding every photo of one person means scrolling through all of them.

| | Version 1: get it right | Version 2: share it |
|---|---|---|
| **For** | The owner | The owner and their family |
| **Runs on** | MacBook M4, with Docker Compose | One Raspberry Pi 5 (8 or 16 GB, SSD), with k3s |
| **Photos** | A folder on the Mac, and uploads | Folders on a Synology NAS, and uploads |
| **Library size** | Up to 1,000 photos | Up to 20,000 photos |
| **Reached from** | The same Mac | Home network, or a VPN when away |
| **Devices** | Computers | Computers, plus phones for search and viewing |
| **Proves** | Faces are found, grouped and searched well enough | The family can use it daily, and nothing gets lost |

**Version 3: find people in movies.** It runs on the same Pi as version 2, for the same family, and adds up to about 10 hours of phone movies from the NAS.

**Version 4: tidy up similar photos.** It shows groups of photos that look alike, lets people pick a favourite in each, and lists the files. People delete files themselves, outside the app.

**Not planned for any version**

- Public sign-up, or several separate families on one installation
- Private photos or albums that only some family members can see
- Direct connection to iCloud, Google Photos or Dropbox
- Camera RAW files
- Downloading results as a ZIP file
- Editing photos, or changing anything in the connected photo folder
- Running several copies of the app for high availability
- Container images for Intel/AMD (amd64) processors

**Not planned for version 4**

- Deleting, moving or marking files in the connected folders. Face only lists them.
- Groups of similar movies, or of photos of the same place on different days
- Choosing the best photo automatically

**Not planned for version 3**

- Uploading movies through the browser
- Converting movies that a browser cannot play
- Movies from old digital cameras, camcorders and tapes, such as AVI, MPG and MTS
- Outlines that follow the faces while a movie plays
- Recognising people by their voice, or searching for what they say
- Recognising a movie that exists in several sizes or formats. Exact copies are recognised, as for photos.

## 3. Decisions so far

| Topic | Decision |
|---|---|
| Build or reuse | Build it, although Immich covers much of the same ground (section 12) |
| Access | A login for each person, created by the owner; one shared library |
| Family rights | View, upload, name and correct people |
| Processing | On the server |
| Database | Postgres with the pgvector extension |
| Technology | Python for the server and scanner, TypeScript for the web interface |
| Photo sources | A read-only folder the server can reach, and upload through the browser |
| Finding people | Name grouped faces, or search with an example photo |
| Unsure matches | The app asks the user |
| Results | View with the face marked, combine people, filter by date and by place |
| Location | Place names and a simple map, both bundled with the app, no online map |
| Formats | JPEG, PNG, WebP, HEIC. Version 3 adds the movies of phones: MOV and MP4 |
| Movies | Shown once, with the moments of each person. Played as they are, or downloaded where a browser cannot play them |
| Browsers | Chromium browsers (Chrome, Edge and similar) and Safari |
| Container images | Native ARM64 only, no amd64 |
| Licence | MIT, using only models that allow commercial use |
| Language | English and Polish, with text ready for more languages. It follows the browser, and anyone can change it |

## 4. Main user journeys

**Setting up.** The owner starts the app, creates the owner account, and connects a photo folder. Scanning starts, and faces appear in groups while it runs. The owner names the people they care about and ignores the rest.

**Finding someone by name.** The user picks Anna, adds Tom, and limits the dates to 2023. The app shows photos with both of them. The user opens one and sees both faces outlined, with the file name and folder.

**Looking through the years.** The user opens a person and chooses Time travel. The photos and movies run from the newest to the oldest, one year at a time. They can turn the order around. Photos without a date stay at the end.

**Finding someone from a photo.** The user drops in a photo of a cousin. If it shows several faces, the user picks one. The app shows the matching photos and offers to save the cousin as a named person.

**Settling doubts.** The app shows a face and asks "Is this Anna?" The user answers yes, no or not sure. Later matches take the answer into account.

**Starting on the Pi (version 2).** The owner connects the folder on the NAS to the Raspberry Pi and starts with an empty library. Face scans everything there, and the owner's Mac can help. The owner names people again, and then lets the family in. The library on the MacBook is not moved.

**Family use (version 2).** A family member opens the site on their phone, logs in, and finds photos of their grandmother. Later, on a computer, they add photos from a trip, and the app recognises the people it knows.

**Finding someone in a movie (version 3).** The user searches for Anna and sees photos and movies together. They open a movie. Next to it are the people in it, with the moments when each can be seen. The user clicks on "0:12 – 0:40" next to Anna, and the movie plays from there. One face has the wrong name, so the user corrects it on its still picture.

**Tidying up (version 4).** A family member opens "Similar" and sees the largest group first: 14 files of the same birthday cake. They look through the photos, tick the best one, and keep a second one too. Later, the owner opens the report, downloads the list, and deletes the files that nobody ticked on the NAS.

## 5. Functional requirements

**Version** shows when a requirement is due. **Must** means that version does not ship without it. **Should** means it is planned, but can slip.

### Accounts

| ID | Requirement | Version | Priority |
|---|---|---|---|
| U1 | Every page and every photo requires a login, except the login page itself, and what `U10` allows. | 1 | Must |
| U2 | The first account is the owner. There is no public sign-up. | 1 | Must |
| U3 | The owner can change their password. Everyone can log out. | 1 | Must |
| U4 | The owner decides who gets a family account, and can remove it. | 2 | Must |
| U5 | Everyone sees the same library. | 2 | Must |
| U6 | Family members can search, view, upload, and name or correct people. | 2 | Must |
| U7 | Only the owner can manage accounts, connect folders, delete photos added by others, and delete people. Family members can name, correct, merge and hide people. | 2 | Must |
| U8 | Show who named or corrected a face, and let the owner undo it. | 2 | Should |
| U9 | Everyone but the first account logs in through iam, the login service that the owner runs. The owner can also use it for the first account. | 2 | Must |
| U10 | The owner can let everyone look at the library and search it without a login. Visitors can change nothing. This is off at first. | 2 | Must |

### Adding photos

| ID | Requirement | Version | Priority |
|---|---|---|---|
| A1 | Scan a folder connected to the server, including its subfolders. In version 2, this can be several folders. Access is read-only, so the app cannot change these files. | 1 | Must |
| A2 | Upload photos through the browser by drag and drop or a file picker. | 1 | Must |
| A3 | Read JPEG, PNG, WebP and HEIC. | 1 | Must |
| A4 | Respect the rotation stored in the photo file. | 1 | Must |
| A5 | Skip unreadable or unsupported files, and list them with the reason. The movie half of an Apple Live Photo is skipped silently. | 1 | Must |
| A6 | Rescan a folder on request, handling only new and changed photos. | 1 | Must |
| A7 | Recognise a photo that was added twice, moved or renamed, and keep its faces and names. | 1 | Must |
| A8 | When a photo is gone from the folder, mark it as missing and ask the owner before removing it. If the whole folder is unavailable, change nothing. With several folders, this counts for each one. When the owner disconnects a folder for good, its photos stay until the owner removes them. | 1 | Must |
| A9 | Delete an uploaded photo, including its preview and face data. | 1 | Must |
| A10 | Ignore the NAS's own folders, such as Synology's `@eaDir` thumbnails and `#recycle` bin. | 2 | Must |
| A11 | Notice new photos in the folder without being asked, by checking regularly. The owner can set quiet hours without checks, so that the disks of the NAS can sleep. | 2 | Must |
| A12 | Save uploads as ordinary files in their own NAS folder, so they stay usable without the app. | 2 | Must |
| A13 | Show the same picture once when it exists in several sizes or formats, such as an iCloud export and an older NAS copy. | 2 | Should |

### Scanning

| ID | Requirement | Version | Priority |
|---|---|---|---|
| S1 | Scan in the background. Closing the browser does not stop it. | 1 | Must |
| S2 | Show progress as photos done out of the total, with the speed and the time left. | 1 | Must |
| S3 | Continue from where it stopped after a restart, without scanning finished photos again. | 1 | Must |
| S4 | Find every face in a photo, including group photos. | 1 | Must |
| S5 | Show groups while the scan is still running. | 1 | Should |
| S6 | Let the owner's Mac help with a long scan. A command on the Mac fetches waiting photos from the Pi, finds the faces, and sends the results back. It logs in only through iam, and stopping it at any time loses nothing. | 2 | Must |

### People

| ID | Requirement | Version | Priority |
|---|---|---|---|
| P1 | Group similar faces and let the user name a group. | 1 | Must |
| P2 | Merge two groups that are the same person. | 1 | Must |
| P3 | Remove a wrong face from a person, or move it to another person. | 1 | Must |
| P4 | Add clear matches automatically, and queue doubtful ones for a yes / no / not sure answer. The whole photo can be opened from there. | 1 | Must |
| P5 | Never overrule the user: once someone confirms or rejects a face, later scans keep that answer. | 1 | Must |
| P6 | Let one person hold faces that look different, such as the same child at 2 and at 12. | 1 | Must |
| P7 | Rename or delete a person. Deleting a person never deletes photos. | 1 | Must |
| P8 | Hide strangers, so they do not clutter the list. | 1 | Should |
| P9 | Let the user choose the face that represents a person. Until then, or when that face is gone, the app picks one. | 1 | Should |
| P10 | Find a named person in the list by typing a part of the name. Accents and capitals do not matter. | 4 | Should |
| P11 | On the page of a person, Time travel shows that person's photos and movies from the newest to the oldest, and the other way round. Photos without a date stay at the end. The order is in the web address, so it can be opened again. | 4 | Should |

With 20,000 photos there will be many strangers, so P8 becomes a Must in version 2.

### Searching

| ID | Requirement | Version | Priority |
|---|---|---|---|
| F1 | Show all photos of a named person. | 1 | Must |
| F2 | Combine people: photos with all the chosen people, and photos without a chosen person. | 1 | Must |
| F3 | Search with an example: a face in the library, or a photo from outside it. The outside photo is discarded after the search unless the user chooses to add it. | 1 | Must |
| F4 | Filter by the date the photo was taken. Photos without one are listed under "No date", not guessed from the file date. | 1 | Must |
| F5 | Filter by country and town. Photos without coordinates are listed under "No location". | 1 | Must |
| F6 | Use people, date and place filters together. | 1 | Must |
| F7 | Show the photos on a simple map of the world, on a page of its own. Photos near each other share a circle, which splits up when zooming in and opens its photos. A list of countries and towns leads to the same photos. The map has coastlines, lakes, borders and names, but no streets, and is part of the app. | 2 | Should |

### Viewing

| ID | Requirement | Version | Priority |
|---|---|---|---|
| D1 | Open a photo with the matched faces outlined and named. The outlines can be turned off. | 1 | Must |
| D2 | Show the file name, folder, date and place. | 1 | Must |
| D3 | View the photo at full size, and download the original file. HEIC photos are converted for viewing where the browser needs it. | 1 | Must |
| D4 | Move between results with the keyboard. | 1 | Should |
| D5 | Login, search and viewing work well on a phone. Naming, corrections and setup are designed for computers. | 2 | Must |
| D6 | When the NAS is off, searching and previews still work, and the app says that originals are unavailable. | 2 | Must |
| D7 | Install Face as an app from the browser, with its own icon and window. It needs the connection as before, says so when there is none, and keeps no photos on the device. | 4 | Should |

### Movies

Movies follow the rules for photos wherever this table says nothing else. This covers logins and visitors, people and answers, dates and places, and files that are moved, renamed or missing.

| ID | Requirement | Version | Priority |
|---|---|---|---|
| M1 | Find movies in the connected folders, together with the photos. | 3 | Must |
| M2 | Read the movies of iPhones and Android phones: MOV and MP4 with H.264 or HEVC, also in HDR. List other movies as unsupported. | 3 | Must |
| M3 | Scan movies in the background, after waiting photos, so that a long movie holds up no new photos. Show the progress. | 3 | Must |
| M4 | Look at about one picture for each second, and find the faces in it. | 3 | Must |
| M5 | Join the pictures of one face that follow each other into one moment, such as 0:12 to 0:40. Keep only its best picture, so that a movie does not fill the library with faces. | 3 | Must |
| M6 | Recognise the same people as in photos, and learn from answers about both. Someone can be in many moments of a movie. Ask at most one question at a time about each person and movie. | 3 | Must |
| M7 | Show each movie once, among the photos, in lists, searches, on the pages of people and on the map. A mark and the length tell it apart from a photo. | 3 | Must |
| M8 | Limit a search to photos or to movies. | 3 | Should |
| M9 | Show who is in an open movie, and when. Choosing a moment jumps there. After a search for people, their moments come first. | 3 | Must |
| M10 | Play the original in the browser, and download it. Where the browser cannot play it, say so and show the still pictures of the moments. | 3 | Must |
| M11 | Show the still picture of each moment with its face outlined and named, and name or correct the person there. While a movie plays, nothing is drawn on it. | 3 | Must |
| M12 | When the NAS is off, searching and still pictures work, and the app says that the movie cannot be played now. | 3 | Must |

### Similar photos

| ID | Requirement | Version | Priority |
|---|---|---|---|
| G1 | Group photos that look alike: the same file in several places, the same picture in other sizes or formats, and shots taken right after each other. In the background, after all other work, from the previews. | 4 | Must |
| G2 | List the groups on a page of their own, those with the most files first. | 4 | Must |
| G3 | Open a group, and look through its photos as everywhere else in the app. | 4 | Must |
| G4 | Choose one favourite in a group. If it is stored in several places, choose which file stays. Nothing is chosen for people. | 4 | Must |
| G5 | Keep further photos of a group, or all of them. They then leave the group. Every choice can be taken back. | 4 | Must |
| G6 | A choice is never changed by the software (`P5`). If a photo joins a group later, people have to look at the group again. | 4 | Must |
| G7 | Report all files of the decided groups, with their paths and the favourite ticked. Groups without a favourite are not in it. Uploads are marked, because they are deleted in the app. | 4 | Must |
| G8 | Download the report as a CSV file. | 4 | Should |

Everyone with an account can choose, and everyone sees the same choices (`U5`). Visitors do not see these pages. Face never deletes or changes a file because of a choice.

### Running the app

| ID | Requirement | Version | Priority |
|---|---|---|---|
| R1 | Start everything on one computer with a single Docker Compose command. | 1 | Must |
| R2 | Build and run all container images natively on ARM64, including third-party ones. No amd64 images and no emulation. | 1 | Must |
| R3 | Back up and restore the library with one command each, using written steps that have been tested. | 1 | Must |
| R4 | Update to a new version without losing data. | 1 | Must |
| R5 | Deploy to k3s with manifests kept in this repo, using the same container images. | 2 | Must |
| R6 | Dropped on 2026-12-31: moving a library from the MacBook to the Pi. The Pi starts with a new scan of the folder on the NAS. | – | – |
| R7 | Back up the database to the NAS once a day, and warn the owner when a backup fails. | 2 | Must |
| R8 | Show the owner how much space photos, previews and the database use. | 2 | Should |

## 6. Quality requirements

The numbers in this section are proposals. The prototype (section 11) will show whether they are realistic.

**Privacy**

- The app makes no connections to outside services, except to iam for logging in (`U9`), if the owner has set that up. iam learns who logs in and when, and nothing about photos. Models, place names, the map and fonts are part of the app. There are no analytics or outside scripts.
- On k3s, a network policy blocks outgoing connections, so this is enforced and not only promised.
- Deleting a photo also deletes its face data. Deleting a person deletes their name and all answers about them. The faces stay as long as their photos do, without a name.
- In version 2, old daily backups expire on a set schedule. In version 1, the owner deletes old backups.

**Security**

- Only the first account has a password, so that the owner gets in when iam is down. It is stored only as a strong hash, and repeated failed logins are slowed down.
- In version 1 the app answers only on the Mac itself, not on the network.
- In version 2 it is reachable only from the home network and the VPN, always over HTTPS.
- The database is never reachable from outside the app.
- Passwords and keys are kept out of the repo and the container images.
- Uploads are limited in size and checked to be real images. Image decoding libraries are kept up to date, because harmful image files are a known way to attack them.

**Speed**

| | Version 1, MacBook M4 | Version 2, Raspberry Pi 5 |
|---|---|---|
| First scan | 1,000 photos in 10 minutes or less | 20,000 photos overnight, with the help of the MacBook |
| New photos | Within a minute for a single photo | 100 photos in 10 minutes or less |
| Search | Half a second or less | One second or less, with 20,000 photos |
| During a scan | The website stays responsive | The website stays responsive |

**Movies in version 3:** the Pi scans 10 hours of movies within two nights, without the help of the MacBook. Jumping to a moment takes two seconds or less on the home network. Both numbers are guesses until the first measurement on the Pi.

**Memory on the Pi:** the web app, scanner and Postgres together stay under 4 GB, leaving room for k3s and other uses.

**Accuracy,** for a person with at least five confirmed faces

- At least 95% of automatically added faces are correct.
- At least 90% of the person's clearly visible faces are either added or offered for review.
- Movies have the same two targets, for moments instead of faces. A moment counts when the face is clearly visible for at least two seconds. Version 3 starts with the matching limits for photos, and they are measured on the owner's movies after it is built.

**Storage:** about 300 MB of previews for 1,000 photos, or 6 GB for 20,000. The face data and database should stay well under 1 GB.

**Accessibility:** everything works with a keyboard and a screen reader, aiming for WCAG 2.2 AA.

**Browsers:** the current and previous major versions of Chrome, Edge and Safari. Version 2 adds Safari on iPhone and Chrome on Android for the phone features.

## 7. Technical direction

These are starting points for the design, not final choices, except for Python, TypeScript and Postgres.

### Parts

| Part | Job |
|---|---|
| **Web interface** | The pages people see, written in TypeScript, for example with React. |
| **Server** | Handles logins and searches, accepts uploads, and hands out photos to logged-in users. Python. |
| **Scanner** | Works through waiting photos: reads them, makes previews, finds faces, and compares them. Python. It is separate, so a heavy scan does not slow the website. |
| **Postgres with pgvector** | Holds accounts, people, faces, answers, photo details and the list of photos waiting to be scanned. |
| **File storage** | Holds uploaded originals and previews. The database stores only their paths. |

**Rules that keep version 2 possible**

- Photos are identified by their content, and paths are stored relative to the connected folder. This is what lets a library move from the Mac to the Pi.
- Each face records which model produced it. Changing the model means scanning again, but names and answers must be kept.
- All settings come from the environment, and containers keep no data of their own.
- The server and scanner report whether they are healthy, so k3s can restart them.
- Database changes run once, before a new version starts.

**Kept simple on purpose**

- The waiting list lives in Postgres, so no separate queue system is needed.
- 20,000 photos may hold around 50,000 faces. pgvector should be able to compare against all of them without a special index, which also gives exact results. The prototype checks this on the Pi.

### Building blocks

| Need | Starting point | Notes |
|---|---|---|
| Finding faces | YuNet | MIT licence. Handles faces from about 10 to 300 pixels, so large photos and close-ups need resizing first. |
| Telling people apart | SFace | Chosen over AuraFace. See below. |
| Running the models | ONNX Runtime, or OpenCV | OpenCV has built-in support for YuNet and SFace. AuraFace needs ONNX Runtime. |
| Reading HEIC | pillow-heif | BSD licence, built on libheif, which is LGPL. Use the latest release. The ready-made package also contains the GPL encoder x265, so we build it without that. |
| Reading movies | FFmpeg | LGPL without its GPL parts, so we build it ourselves, with only the few decoders that phone movies need. Ready-made packages such as PyAV contain the GPL encoders x264 and x265. |
| Place names | GeoNames city list | CC BY 4.0, so the app must credit GeoNames. |
| Coastlines, lakes and borders | Natural Earth | Public domain. The app credits it anyway. |

**Choosing the face model.** The same model must be used on the Mac and the Pi, because faces from different models cannot be compared. The Pi therefore decides.

| | SFace | AuraFace |
|---|---|---|
| Licence | Apache 2.0 | Apache 2.0 |
| Model size | 39 MB | 261 MB |
| Reported accuracy (LFW test) | 99.4% | 99.7% |
| Training data | Not stated | Described as commercial and public data |
| Fit for the Pi | Good | To be measured |

LFW is an easy test, so our own photos decide. SFace is the default unless AuraFace is clearly better, especially on children, and fast enough on the Pi.

**Decided on 2026-12-30: SFace.** On the owner's photos both were equally accurate, and SFace was much lighter. The matching limits start at 0.583 (add automatically) and 0.555 (ask). The accuracy targets in section 6 stay as they are. The sample was small, so the trial with 1,000 photos checks both again. See `docs/prototype-results.md`.

**ARM64:** checked on 2026-12-30. ONNX Runtime, OpenCV, pillow-heif, Pillow, NumPy and the Postgres driver all have native ARM64 builds for Python 3.14. So do the `python:3.14-slim-trixie` and `pgvector/pgvector:pg18-trixie` images. New libraries and images are checked before they are adopted.

**Models to avoid:** the ready-made InsightFace models, such as `buffalo_l`. Their code is MIT, but the models are for non-commercial research only. AuraFace's repository also contains a face detector (`scrfd_10g_bnkps.onnx`) that is reported to be one of these. Use only its recognition model, `glintr100.onnx`.

## 8. Hosting

| | Version 1 | Version 2 |
|---|---|---|
| **Machine** | MacBook M4 | Raspberry Pi 5, 8 or 16 GB, with an SSD |
| **Started with** | Docker Compose | k3s, with manifests in this repo |
| **Address** | `localhost` | A private web address through Traefik, which k3s includes, with HTTPS |
| **Photo folder** | A folder on the Mac, read-only | Synology folders shared over SMB, read-only |
| **Uploads** | A Docker volume | A separate, writable Synology folder |
| **Previews** | A Docker volume | The Pi's SSD, so browsing stays quick |
| **Database** | A Postgres container | One Postgres instance on the Pi's SSD |
| **Passwords and keys** | A local settings file that is not committed | Kubernetes Secrets |
| **Backups** | One command | Daily, to the NAS |

- **The database stays on the SSD, not the NAS.** Databases on network shares are slower and more easily damaged when the connection drops.
- **The scanner has processor and memory limits on the Pi,** so it cannot slow down everything else.
- **Docker on a Mac cannot use Apple's graphics chip,** so scanning uses only the processor. That is still far faster than the Pi.

### Getting photos in

| Where they are now | Version 1 | Version 2 |
|---|---|---|
| Folder on the Mac | Connect it directly | Copy it to the NAS |
| Apple Photos / iCloud | Export unmodified originals to a folder, which keeps dates and locations | Export to the NAS |
| Synology NAS | Copy a sample to the Mac | Connect it directly |

Exported originals do not include edits made in Apple Photos, such as crops or corrected dates.

## 9. Risks

| Risk | Effect | Response |
|---|---|---|
| Children change quickly, and face models are generally weaker on them. | One child appears as several people. | Merging (P2), several looks per person (P6), and a test set that includes children. |
| Commercially safe models may be less accurate than the restricted ones. | More wrong or missed matches. | Compare models in the prototype before building the interface. |
| The Pi is too slow or short of memory. | Scans take days, or the app is stopped for using too much memory. | Test on the Pi during the prototype, not at the end. Run large scans on the MacBook. |
| Some ARM software does not work with the Pi 5's default 16 KB memory pages. | A library or the database fails to start. | Start every part once on the Pi during the prototype. |
| The Pi's SSD fails. | Names and answers are lost. | Daily backup to the NAS (R7) and a tested restore (R3). |
| The NAS fails. | Original photos are lost. | The app does not back up the NAS. The owner needs a second copy of it elsewhere. |
| The same photos exist on the Mac, in iCloud and on the NAS. | Duplicates in search results. | Exact copies are merged (A7). Resized or converted copies are handled in version 2 (A13). |
| A model's licence allows commercial use, but its training data may not be cleared for it. | Legal doubt if the app is ever sold. | Record where each model and its data came from. Get advice before selling. |
| HEIC and many phone movies use HEVC compression, which is covered by patents. So is H.264. | Possible licence costs in a commercial product. | Acceptable for a free project. Revisit before selling. |
| Faces in movies are smaller and blurrier than in photos. | More wrong or missed matches in movies. Wrong answers about them could also affect photos. | Keep only the best picture of each moment. Measure on the owner's movies, and give movies their own limits if needed. That can mean scanning the movies again. |
| Harmful movie files can attack FFmpeg, which is large and complex. | Someone takes over the scanner. | Movies come only from the owner's folders. Build only the needed decoders, open each movie in a process without rights, and keep FFmpeg up to date. |
| Some browsers cannot play HEVC, which iPhones use. | Family members see still pictures instead of the movie. | The app says so and offers the download (`M10`). Converting stays an idea for later. |
| Place names come from the nearest listed town. | Wrong town or country near borders. | Show places as "near …". |

Face data is sensitive personal data in many countries. Private use within a household is generally treated more lightly than use by an organisation. Opening the app to people outside the family would need its own legal review.

## 10. How we will know it works

**Version 1**

- The accuracy targets in section 6 are met on a test set of real family photos, used with the consent of the people in them and never stored in the repo.
- With 1,000 photos loaded, the owner can find any photo of two named people together in under a minute.
- With all outgoing connections blocked, scanning and searching still work fully.
- Without a login, no page, photo or preview can be opened, even with its direct address. In version 2 this holds unless the owner lets visitors look (`U10`).
- A backup restored into an empty installation brings back every name and answer.

**Version 2**

- A new library on the Pi finds all photos in the folder on the NAS, with all its subfolders.
- A family member finds a photo of two named people on their phone, without help.
- The speed and memory targets are met on the Pi with 20,000 photos.
- The app cannot be reached from the internet without the VPN.
- Turning off the NAS does not remove anything from the library.

**Version 3**

- All phone movies in the folders on the NAS are in the library, or listed with the reason why not.
- A family member finds the moment when a named person appears in a movie, and plays it from there, without help.
- The accuracy targets are met on the owner's movies.
- The Pi still meets the speed and memory targets of version 2.

**Version 4**

- The owner looks through the first 50 groups, and at most 5 of them hold a photo that does not belong there.
- After the owner has deleted files from the report, Face still has every favourite.
- Searching and scanning are as quick as before.

## 11. Order of work

**Version 1**

1. **Prototype.** Run both face models on 100 to 200 real photos, on the MacBook and on the Pi. Measure speed, memory and accuracy, then choose the model and confirm the targets.
2. **Scan and name.** Docker Compose setup, owner login, connected folder and upload, scanning, groups, naming and corrections.
3. **Search and view.** People, example photo, date and place filters, and the photo viewer.
4. **Finish.** Review queue, backup and restore, accessibility and browser testing.

**Version 2**

5. **Pi and NAS.** k3s manifests, NAS folders, HTTPS, network policy, and daily backups.
6. **Family.** Accounts and rights, phone layout, duplicate copies, and testing with 20,000 photos.

**Version 3**

7. **Scan movies.** Read them, find the faces, join them into moments and recognise people.
8. **Show movies.** Lists, search, playing and correcting.
9. **Measure.** Accuracy, speed and memory with the owner's movies, on the Pi.

**Version 4**

10. **Similar photos.** Find the groups, choose favourites, and report the files.

## 12. Existing alternative

[Immich](https://github.com/immich-app/immich) is an open source, self-hosted photo app that already offers face recognition and grouping, search by face, several users, a map and phone apps. We decided to build Face anyway. Compared with Immich, Face aims to be a smaller tool with one job, under the MIT licence (Immich is AGPL), using only models cleared for commercial use.

Immich is useful for comparing ideas and results. Its code must not be copied into this repo, because the AGPL is not compatible with releasing Face under MIT alone.

## 13. Open questions

1. **Which photos will the prototype use?** *Suggestion:* 100 to 200 photos in a folder outside the repo, covering several people, group photos, poor light, and the same children at different ages.
2. **Which VPN, and how does HTTPS work on the home network?** Needed for version 2. *Suggestion:* Tailscale, which covers both. Otherwise WireGuard with a domain name you own.
3. **Which copy is the main collection in version 2?** *Suggestion:* the NAS, with the Mac folder and the Apple Photos export copied there once.
4. **Does the NAS have its own backup?** The app will not provide one.
5. **What is the product called?** *Suggestion:* keep "Face" until version 2.

## 14. Ideas for later

Naming people on phones, private albums, ZIP download, streets on the map, languages other than English and Polish, larger libraries, direct cloud imports and RAW. For movies: uploading, converting them so that they play everywhere, playing the movie half of Live Photos, and formats of older cameras.

## References

- [YuNet model page](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) and [SFace model page](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface), OpenCV Zoo
- [InsightFace model licence](https://github.com/deepinsight/insightface/blob/master/model_zoo/README.md)
- [AuraFace](https://huggingface.co/fal/AuraFace-v1) and the [third-party notes](https://huggingface.co/mudler/face-detect-gguf) on its bundled detector
- [pgvector](https://github.com/pgvector/pgvector)
- [pillow-heif](https://github.com/bigcat88/pillow_heif) and [libheif](https://github.com/strukturag/libheif)
- [GeoNames data](https://www.geonames.org/export/)
- k3s documentation: [storage](https://docs.k3s.io/add-ons/storage), [networking](https://docs.k3s.io/networking/networking-services) and [requirements](https://docs.k3s.io/installation/requirements)
