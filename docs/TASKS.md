# Tasks

Work in order, but tasks whose dependencies are done can run side by side. IDs such as `A7` refer to `docs/PRD.md`. **Owner** marks tasks that need the owner's photos, hardware or decision.

Every task also has to meet the rules in `AGENTS.md`: tests for each requirement, all checks passing, docs updated.

## Version 1

### Prototype

- [x] **T01 Model comparison tool**
  - Needs: nothing
  - Build: a command in `prototype/` that takes a photo folder and an output folder, both outside the repo. It finds faces with YuNet, saves face crops for the owner to sort into one folder per person, then measures SFace and AuraFace against that sorting.
  - Done when: it reports accuracy, suggested limits for matching, time per photo and peak memory for both models, as totals only. It runs on generated or openly licensed images without the owner's help.

- [x] **T02 Choose the face model** (**Owner**)
  - Needs: T01, and 100 to 200 photos sorted by the owner
  - Build: run T01 on the owner's photos. Write `docs/prototype-results.md` with totals only: no names, file names or pictures.
  - Done when: the owner has agreed on the model, the matching limits and the targets in section 6 of the PRD, and both documents say so.

- [ ] **T03 Check the Raspberry Pi** (**Owner**)
  - Needs: T01, and access to the Pi
  - Build: run T01 and start the Postgres image on the Pi 5. Record speed, memory and any problem with 16 KB memory pages.
  - Done when: the results are in `docs/prototype-results.md` and the version 2 targets are confirmed or changed.

### Foundation

- [x] **T04 Project setup**: `R1` `R2`
  - Needs: nothing
  - Build: the folders in `docs/ARCHITECTURE.md`, a server with a health check, an empty scanner, a web page that shows the server is reachable, Docker Compose, and one command that runs all checks. Add the same checks to GitHub Actions on ARM64 machines.
  - Done when: a fresh clone starts with one command, all images are ARM64, and the Commands section of `AGENTS.md` is filled in.

- [x] **T05 Database**: `R4`
  - Needs: T04
  - Build: the tables in `docs/ARCHITECTURE.md` and the step that applies database changes.
  - Done when: changes apply to an empty database and to one with data, and nothing is lost.

- [x] **T06 Owner login**: `U1` `U2` `U3`
  - Needs: T05
  - Build: first-time owner setup, login, logout, password change and slowed-down failed logins.
  - Done when: a test proves that every route except the listed exceptions refuses visitors who are not logged in.

- [x] **T07 Web interface base**
  - Needs: T04. Connects to T06 when that is ready.
  - Build: page layout, login page, a first Playwright test, a check that components contain no text, light and dark appearance, one place for all text, and shared parts such as the photo grid, dialogs and messages.
  - Done when: it works with a keyboard and a screen reader, and no text is written directly in components.

### Photos

- [x] **T08 Reading photos**: `A3` `A4` `A5`
  - Needs: T04
  - Build: decode each format, turn photos upright, read date and coordinates, make previews, and explain why a file was skipped.
  - Done when: tests cover each format, all eight stored rotations, damaged files, missing dates, and the video half of a Live Photo.

- [x] **T09 Connected folder**: `A1` `A6` `A7` `A8`
  - Needs: T05, T08
  - Build: go through the folder, notice new, changed, moved and missing files, and ask before removing anything.
  - Done when: tests cover each case, including a folder that is suddenly unavailable, and nothing is ever written to it.

- [x] **T10 Uploads**: `A2` `A9`
  - Needs: T06, T08
  - Build: upload and delete, on the server and in the web interface, with size and content checks.
  - Done when: deleting an upload also removes its preview and face data.

- [x] **T11 Place names**: part of `F5`
  - Needs: T05
  - Build: load the GeoNames list and turn coordinates into a town and country. Credit GeoNames in the interface.
  - Done when: lookups work without a network connection, and a photo at sea gets no town.

- [x] **T12 Scanner**: `S1` `S2` `S3` `S4`
  - Needs: T02, T05, T08
  - Build: the steps in the Scanning section of `docs/ARCHITECTURE.md`, plus progress for the web interface.
  - Done when: stopping it halfway and starting it again finishes the job without repeating or losing a photo.

### People

- [x] **T13 Grouping and matching**: `P4` `P5` `P6` `S5`
  - Needs: T12
  - Build: group unnamed faces, match new faces to people, and queue doubtful ones.
  - Done when: tests prove that no rescan or regrouping changes a person's answer, and the accuracy targets are met with the prototype's tool.

- [x] **T14 Changing people**: `P1` `P2` `P3` `P7` `P8`
  - Needs: T13
  - Build: the server side of naming, merging, moving a face, renaming, deleting and hiding.
  - Done when: every action is kept after a rescan, and deleting a person leaves the photos in place.

- [x] **T15 People screens**: `P1` `P2` `P3` `P7` `P8`
  - Needs: T07, T14
  - Build: the list of people and groups, and a page for each person with the actions from T14.
  - Done when: a Playwright test names, merges and corrects people using only the keyboard.

- [x] **T16 "Is this Anna?" screen**: `P4`
  - Needs: T07, T13
  - Build: one question at a time with yes, no, not sure and undo.
  - Done when: answers can be given with single keys, and later matches take them into account.

- [x] **T24 Main picture of a person**: `P9` `P5`
  - Needs: T15, T21
  - Build: choose the face that represents a person, on the server and on the page of that person, and go back to the automatic choice.
  - Done when: the choice is kept after a rescan, a rebuild and a restore, tests cover moved faces, deleted photos and merged people, and it works with only the keyboard.

### Search

- [x] **T17 Search on the server**: `F1` `F2` `F4` `F5` `F6`
  - Needs: T11, T13
  - Build: search by people to include and leave out, by date and by place, together.
  - Done when: photos without a date or place are listed as such, and it meets the speed target with 1,000 photos.

- [x] **T18 Search with an example photo**: `F3`
  - Needs: T13
  - Build: search from a face in the library or a photo from outside it, on the server and in the web interface.
  - Done when: a test proves that the outside photo is not kept anywhere after the search.

- [x] **T19 Search screen**: `F1` `F2` `F4` `F5` `F6`
  - Needs: T07, T17
  - Build: choose people, dates and places, and show the results.
  - Done when: a search can be reopened from its web address, and empty results explain what to change.

- [x] **T20 Photo viewer**: `D1` `D2` `D3` `D4`
  - Needs: T07, T17
  - Build: large view with outlined faces, photo details, full size, download and keyboard control.
  - Done when: outlines sit correctly on rotated photos, and HEIC opens in both Chrome and Safari.

### Finish

- [x] **T21 Backup and restore**: `R3` `R4`
  - Needs: T14
  - Build: one command for each, and written steps.
  - Done when: an automated test restores into an empty installation and finds every name, answer and upload.

- [x] **T22 Privacy and security check**
  - Needs: T10, T18, T20
  - Build: a test that runs a full scan and search with outgoing connections blocked, and a review against section 6 of the PRD.
  - Done when: the test runs with the other checks, and everything found is fixed.

- [x] **T25 Corrections from the trial**: `P1` `P3` `P4`
  - Needs: T14, T18
  - Build: "Someone else" on the Questions page, for known and new people. Undo after moving, confirming or taking away faces. Naming a face on the page with similar faces, together with similar ones.
  - Done when: each works with only the keyboard, and undoing brings back exactly what was there before.

- [x] **T23 Version 1 trial** (**Owner**)
  - Needs: all tasks above except T03
  - Build: run the version 1 list in section 10 of the PRD with 1,000 real photos, in Chrome, Edge and Safari.
  - Done when: every item passes and the owner accepts version 1.
  - The owner accepted version 1 on 2026-12-31, after a trial with about 200 photos. Later that day, the owner reported that the trial with 1,000 photos passed too. The scan did 152 photos a minute, measured over 1,195 photos, so 1,000 take about 6.6 minutes and the speed target is met. The accuracy was not counted. The owner did not try it offline, but `make check-app` proves that part.

## Version 2

Only outlined for now. Split these into proper tasks, using what version 1 taught us.

This is on `main` since 2026-12-31, and runs on the owner's Pi.

- [x] **T30 k3s setup:** `R5`, HTTPS, network policy, memory and processor limits. `docs/PI.md` explains it, and `make check-k3s` tries it out on a k3s in Docker. Still needs the owner's hardware:
  - the first `make deploy` to the real Pi, with their addresses, certificates and iam
  - the real NAS over SMB, also turned off, and off while the Pi starts. T42 has tried this with another NAS program.
  - whether the Linux of the Pi has Landlock, and all that k3s needs for the network rules. `make deploy` says so.
  - speed and memory on the Pi, with large photos
- [ ] **T31 NAS folders:** `A10` `A11` `A12` `D6`. Built. It connects them as T42 describes, and still needs the owner's NAS.
- **T32 Moving a library to the Pi:** dropped by the owner on 2026-12-31. The Pi starts with a new scan of the folder on the NAS.
- [x] **T42 Several NAS folders, with one NAS user:** `A1` `A7` `A8` `A11` `A12` `D6`. Each folder is connected over SMB, checked and scanned for itself. `docs/PI.md` explains `face-nas`, which connects them.
  - Tried in a virtual ARM64 computer with Debian 13 and Samba on the same machine: connecting, names, rights, links, times, and the NAS going off and coming back.
  - Not tried: a real Synology NAS, the Linux of the Pi with k3s and SMB together, and the time a check of all photos takes over the real network. T30 and T37 do that.
- [x] **T33 Daily backups:** `R7` `R8`, and deleting old ones on a schedule. Only the database, because photos and uploads are on the NAS already, and previews can be made again. `docs/PI.md` explains it, and `make check-k3s` tries it out with a disk in place of the NAS. Not tested yet:
  - a real NAS, also one that is turned off during a backup
  - the start at 7:30 by itself, and catching up after the Pi was off
  - time and memory with 20,000 photos, also for making all previews again
- [x] **T43 Quiet hours:** `A11`. Face does not look for new photos between 21:00 and 7:00, or at other hours from the settings. The daily backup runs at 7:30, after that.
- [x] **T34 Family accounts:** `U4` `U5` `U6` `U7` `U8`
- [x] **T35 Phone layout:** `D5`. Tested with the screens and touches of phones, but not yet on real ones. T37 does that.
- [x] **T41 Uploads named after their date:** `A12`. Such as `2026/03/202603121122.jpg`: year, month, day, hour and minute when the photo was taken, as the camera's clock showed it. After T40, and before the first real upload on the Pi.
  - More photos from the same minute get `-2`, `-3` and so on. Nothing is ever overwritten.
  - A photo without a date keeps its name, in the folder of the month of its upload.
  - The database keeps the original name. The content of the file never changes.
  - Only uploads. Files in the connected folder are never renamed.
- [x] **T40 The Mac helps with scanning:** `S6`. Not yet tried with a real Mac, Pi and iam. T37 does that.
- [x] **T36 Resized and converted copies:** `A13`. Not yet tried with real photos. T37 does that.
  - Decided by the owner: Face shows such a picture once, and says at the photo which copies there are. "Not the same picture" separates one.
  - It can be wrong now and then, such as with closed eyes on a small face. "The same picture" in `ARCHITECTURE.md` has the numbers.
- [x] **T38 Photos on a map:** `F7`. The page "Location". Its touches have not been tried on real phones yet. T37 does that.
- [x] **T39 Logging in through iam, and visitors:** `U9` `U10` `U4`. Replaces the family passwords of T34. T30 has to set `FACE_ADDRESS`, `FACE_IAM_ADDRESS` and the way to iam in the network policy.
- [x] **T45 The owner's name from iam:** `U9`. The owner sees both names, such as `anna (Owner)`. Family members have only their name from iam.
- [x] **T49 From a photo to the map:** `F7` `D2`. The place next to an open photo opens the map there.
- [x] **T47 Smooth swiping:** `D5`. The next photo comes in beside the open one and follows the finger, as in the gallery of a phone. Not yet tried on real phones. T37 does that.
- [x] **T48 Polish:** the language row of the PRD. The website is in Polish and English. It follows the browser, and everyone can change it at the bottom of each page.
- [x] **T50 Images on GitHub:** `R2` `R5`. After the checks pass on `main`, GitHub builds the images of `make deploy` and stores them on `ghcr.io`. `make deploy` can use them with `FROM=ghcr`.
- [ ] **T37 Trial with 20,000 photos and the family** (**Owner**)

## Version 3

People in movies. The owner decided on 2027-01-01 to start with this while T31 and T37 are still open. "Movies" in `docs/ARCHITECTURE.md` has the plan.

- [x] **T51 Reading movies**: `M2`
  - Needs: nothing
  - Build: FFmpeg and PyAV without GPL parts in the image. A process without rights that reads a movie: upright pictures in normal colours, about one for each second, with length, date and coordinates, or the reason why it was skipped.
  - Done when: tests cover H.264, HEVC, HDR, all four rotations, movies without a date, damaged and unsupported ones. The licences are in the image, and `make check-updates` covers FFmpeg.

- [x] **T52 Scanning movies**: `M1` `M3` `M4` `M5`
  - Needs: T51
  - Build: the database change, movies in the folder check, finding faces, joining them into moments, saving still pictures, and progress.
  - Done when: tests cover new, changed, moved and missing movies, a scanner that stops halfway, and photos that go first. The movie half of a Live Photo is still skipped.

- [x] **T53 Recognising people in movies**: `M6` `P4` `P5`
  - Needs: T52
  - Build: the three changes under "Matching" in the plan.
  - Done when: tests prove that one person can be in many moments, that there is one question at a time for each person and movie, and that no rescan changes an answer.

- [x] **T54 Movies in lists and search**: `M7` `M8`
  - Needs: T52
  - Build: the mark and the length in every grid, on the pages of people and on the map, and the choice between photos and movies in the search. All texts that count photos.
  - Done when: a movie appears once everywhere, and a search can be reopened from its web address.

- [x] **T55 Playing movies**: `M9` `M10` `M11` `M12`
  - Needs: T52
  - Build: sending parts of the original, and the viewer for movies: playing, moments, still pictures, corrections and the download.
  - Done when: it works with only the keyboard and on phones, in Chromium and WebKit, also when the browser cannot play the movie or the folder is off.

- [ ] **T56 Accuracy in movies** (**Owner**)
  - Needs: T53, and 20 to 40 movies of the owner
  - Build: let the prototype's tool sort and measure the moments of movies. The owner sorts the faces, and agents see only totals.
  - Ready: the tool is built and tested with made-up movies. What is left is for the owner: the steps under "Movies" in `prototype/README.md`, and then the limits (`movies` in `RULES`).
  - Done when: `docs/prototype-results.md` has the results, and the owner has agreed on the limits for movies.

- [ ] **T57 Version 3 trial** (**Owner**)
  - Needs: T54, T55, T56
  - Build: run the version 3 list in section 10 of the PRD on the Pi, and measure speed and memory.
  - Done when: every item passes and the owner accepts version 3.

## Version 4

Groups of photos that look alike. The owner approved the plan on 2027-01-01. "Similar photos" in `docs/ARCHITECTURE.md` explains it.

- [x] **T58 Plan**: `G1` to `G8`
  - Needs: T36
  - Build: the requirements, the tables and the addresses.
  - Done when: the owner has agreed to the plan.

- [x] **T59 Finding groups**: `G1`
  - Needs: T58
  - Build: comparing previews in the scanner, after all other work, and joining photos into groups.
  - Done when: tests with made-up pictures cover bursts, copies, small photos and different pictures, and a library from before gets its groups without a new scan.

- [x] **T60 Choices**: `G4` `G5` `G6` `P5`
  - Needs: T58
  - Build: the favourite, keeping more photos, taking both back, and the states of a group.
  - Done when: tests prove that nothing the scanner does changes a choice, and that a new photo opens a group again.

- [x] **T61 The page "Similar"**: `G2` `G3` `G4` `G5` `D5`
  - Needs: T59, T60
  - Build: the list of groups, the page of a group, and choosing in the viewer.
  - Done when: it works with only the keyboard and on phones, in both languages, in Chromium and WebKit.

- [x] **T62 The report**: `G7` `G8`
  - Needs: T60
  - Build: the table with all files, and the CSV file.
  - Done when: tests cover undecided groups, uploads, several folders, and file names that a spreadsheet would take for a formula.

- [ ] **T63 Version 4 trial** (**Owner**)
  - Needs: T59 to T62
  - Build: look through the first 50 groups, count those with a photo that does not belong there, and say roughly how many bursts are missing. Only numbers, no pictures.
  - Done when: the owner accepts the limits in `alike.py`, and version 4.

- [x] **T64 Installing as an app**: `D7`
  - Needs: T61
  - Build: the file that describes the app to browsers, icons in the sizes they need, and a page for when there is no connection.
  - Done when: Chromium finds nothing that prevents installing, every icon can be loaded before logging in, and the page without a connection works in both languages and stores nothing.

- [ ] **T65 Trying the app on phones** (**Owner**)
  - Needs: T64
  - Build: install Face on an iPhone, log in through iam, go back without the buttons of a browser, and download an original and the report.
  - Done when: all of that works, or what does not is written down as a task.

- [x] **T66 Time travel**: `P11`
  - Needs: T15, T17
  - Build: a Time travel button on the page of a person. It opens a gallery of that person's photos and movies, newest first, with a way to show the oldest first. Photos without a date stay at the end. The order is in the address.
  - Done when: tests cover both orders and the pages, and the order can be changed with the keyboard.
