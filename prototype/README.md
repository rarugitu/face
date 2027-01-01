# Measuring tool

Your photos and movies stay on your computer. The tool only prints totals, with no names, file names or pictures. It does two things:

- **Photos:** compares two face models, SFace and AuraFace, to choose one for Face (tasks T01 to T03). This is done.
- **Movies:** measures how well Face recognises people in movies (task T56). See "Movies" below.

## Photos

### Before you start

- Install [uv](https://docs.astral.sh/uv/), for example with `brew install uv`.
- Make a folder **outside this repo**, such as `~/face-photos`, and copy 100 to 200 photos into it. Include several people with at least 10 photos each, some group photos, poor light, and the same children at different ages.

### Steps

The tool uses two folders. The names are examples, and `~` means your home folder:

| Folder | Who makes it | What is in it |
|---|---|---|
| `~/face-photos` | You | Your photos. No need to sort them. The tool only reads them. |
| `~/face-work` | The tool, in step 2 | Small pictures of the faces it found. **You sort these**, in step 3. |

Run these commands in the `prototype` folder of this repo.

1. **Download the models** (about 300 MB, once):

   ```sh
   uv run face-compare get-models
   ```

2. **Find the faces** in your photos. This makes `~/face-work`:

   ```sh
   uv run face-compare find ~/face-photos ~/face-work
   ```

3. **Sort the pictures** in `~/face-work/faces/_unsorted`, for example in Finder:

   | Picture shows | Move it to |
   |---|---|
   | Someone you know | A folder with their name, next to `_unsorted`, such as `Anna` |
   | A child you know | The same, with `+child` at the end, such as `Tom+child` |
   | Someone you don't know | `_strangers` |
   | Not a face | `_not-faces` |

   Leave any you are unsure about. A person is only tested with 6 or more pictures. Don't rename the pictures.

4. **Compare the models:**

   ```sh
   uv run face-compare measure ~/face-work
   ```

   The result is also saved as `~/face-work/results.md`. It is safe to share.

To start again, delete `~/face-work` first. That also deletes your sorting.

Afterwards you can delete `~/face-work`. It contains pictures of faces. If `~/face-photos` holds only copies, you can delete that too.

### Reading the result

- **Added automatically and right:** the target is 95%.
- **Known people's faces added or offered:** the target is 90%. "Offered" means the app would ask "Is this Anna?".
- **New faces the user is asked about:** lower is less work.
- **Upper and lower limit:** where the app adds a face by itself, and where it stops asking.

Two things to keep in mind:

- Faces the tool did not find at all are not counted. Look through a few group photos to see whether any are missing.
- Many similar photos from the same day make both models look better than they are.

## Movies

Your sorting shows how often Face recognises people in movies, and which limits would suit movies best.

### Before you start

- Install [uv](https://docs.astral.sh/uv/), for example with `brew install uv`.
- Make a folder **outside this repo**, such as `~/face-movies`, and copy 20 to 40 movies from your phones into it. Include several people who are each in many movies, movies with groups, poor light, movement, and different phones.
- Use the original files, for example from the NAS. In the Photos app on the Mac, choose **File > Export > Export Unmodified Original**. Other ways can make the movies smaller.
- If you still have `~/face-work` with the faces you sorted for the photos, keep it. Step 4 uses it. Without it, leave out that part, or sort some photos again with steps 1 to 3 above.

### Steps

1. **Get the face models** (about 40 MB, once). Run this in the main folder of this repo:

   ```sh
   make face-models
   ```

   From here on, run everything in the `prototype` folder. The first command also downloads some Python packages. After that, you can switch off the internet.

2. **Find the people** in your movies. This makes `~/face-movies-work`, and only reads your movies:

   ```sh
   cd prototype
   uv run face-compare find-movies ~/face-movies ~/face-movies-work
   ```

3. **Sort the pictures** in `~/face-movies-work/faces/_unsorted`. Each one stands for a moment in which one face stays in view. Sort them as you did for photos:

   | Picture shows | Move it to |
   |---|---|
   | Someone you know | A folder with their name, next to `_unsorted`, such as `Anna` |
   | A child you know | The same, with `+child` at the end, such as `Tom+child` |
   | Someone you don't know | `_strangers` |
   | Not a face | `_not-faces` |

   Use the same names as in `~/face-work`. Leave any you are unsure about. Don't rename the pictures. A person needs 6 or more pictures from at least two movies, or 6 or more sorted photos.

4. **Measure:**

   ```sh
   uv run face-compare measure-movies ~/face-movies-work --photos ~/face-work
   ```

   Without sorted photos, leave out `--photos ~/face-work`. The result is also saved as `~/face-movies-work/results.md`. It is safe to share, and an agent can go on from there.

To start again, delete `~/face-movies-work` first. That also deletes your sorting. Afterwards, delete it in any case, because it contains pictures of faces. If `~/face-movies` holds only copies, you can delete that too.

### Reading the result

The columns say where the confirmed faces come from, which are the ones Face compares with. It is always 5 for each person: from **movies**, from **photos**, or 5 from each (**both**).

- **Added automatically and right:** the target is 95%.
- **Known people's moments added or offered:** the target is 90%. Only moments of two seconds or longer count here. "Also short moments" has all of them.
- **New moments the user is asked about:** lower is less work. **Questions at once** is lower still, because Face asks about one moment for each person and movie at a time.
- **Limits of today** are the ones Face uses now. The second table has the limits that suit these movies best, so its first and third row come out near the targets by design.
- **Suggested for movies** is a start, not a decision. With few strangers in the movies, the upper limit says little. If the suggestion makes Face ask about far more moments, the lower limit is too low.
- **Moments of one person in one movie, and the time between them:** many that overlap or are only seconds apart mean that Face loses faces it should follow.

Some things to keep in mind:

- When confirmed faces come from movies, only other movies are measured. Moments in the same movie are easier, so the app does a little better than this.
- Faces that the tool did not find are not counted. Neither are moments that mix two people, because you only see one picture of each. Look at a few movies in Face to check both.
- Pictures in `_not-faces` are counted, but left out of the percentages.
- Time and memory are those of this computer, without loading the models. The Pi is slower.

## For developers

Movies go through the app's own code, which this project uses from `server/`: `movies.py`, `movie_worker.py`, `moments.py` and `matching.py`. So changes there are measured too. Keep `av`, `numpy`, `opencv-python-headless` and `pillow` on the versions in `server/uv.lock`, because others can find slightly different faces. The tests need the face models, and `make check-prototype` downloads them.

```sh
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run pyright
```
