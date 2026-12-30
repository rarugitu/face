# Model comparison tool

Compares two face models, SFace and AuraFace, on real photos, to choose one for Face (tasks T01 to T03). Your photos stay on your computer. The tool only prints totals, with no names, file names or pictures.

## Before you start

- Install [uv](https://docs.astral.sh/uv/), for example with `brew install uv`.
- Make a folder **outside this repo**, such as `~/face-photos`, and copy 100 to 200 photos into it. Include several people with at least 10 photos each, some group photos, poor light, and the same children at different ages.

## Steps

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

## Reading the result

- **Added automatically and right:** the target is 95%.
- **Known people's faces added or offered:** the target is 90%. "Offered" means the app would ask "Is this Anna?".
- **New faces the user is asked about:** lower is less work.
- **Upper and lower limit:** where the app adds a face by itself, and where it stops asking.

Two things to keep in mind:

- Faces the tool did not find at all are not counted. Look through a few group photos to see whether any are missing.
- Many similar photos from the same day make both models look better than they are.

## For developers

```sh
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run pyright
```
