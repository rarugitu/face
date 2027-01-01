import { expect, test } from "vitest";
import { en } from "./en";
import type { Kinds } from "./kinds";
import { pl } from "./pl";
import type { Texts } from "./texts";

/** What to try each text with. TypeScript asks for a line when there is a new one. */
type Samples<T> = {
  [
    Key in keyof T as T[Key] extends string | Partial<Record<string, string>>
      ? never
      : Key
  ]: T[Key] extends (...given: infer Given) => unknown
    ? Given[]
    : Samples<T[Key]>;
};

const NUMBERS = [0, 1, 2, 5, 12, 22, 25, 112, 1234];
const numbers = NUMBERS.map((count): [number] => [count]);
const ofTotal = NUMBERS.map((count): [number, number] => [count, count + 1]);
const KINDS: Kinds[] = ["photos", "movies", "both"];
const kinds = KINDS.map((one): [Kinds] => [one]);
/** Each number as only photos, as only movies, and as both. */
const withMovies = NUMBERS.flatMap((count): [number, number][] =>
  [...new Set([0, Math.min(1, count), Math.floor(count / 2), count])].map(
    (movies) => [count, movies],
  ),
);
const NAME = "Łucja Nowak";
const OTHER = "Tom";
const TIME = "2023-07-01T13:05:00";
const name: [string][] = [[NAME]];
const nameAndNumber: [string, number][] = [[NAME, 3]];
const names: [string[]][] = [[[NAME]], [[NAME, OTHER]], [[NAME, OTHER, "Ewa"]]];
const you = { by: null, by_you: true };
const someone = { by: NAME, by_you: false };
const nobody = { by: null, by_you: false };
const lacks = [
  { date: "none", place: null },
  { date: null, place: "none" },
  { date: null, place: "no_town" },
  { date: "none", place: "none" },
  { date: "none", place: "no_town" },
] as const;

const samples: Samples<Texts> = {
  playFrom: [["0:12"]],
  playMoment: [[NAME, "0:12 – 0:40"]],
  pictureOfMoment: [[NAME, "0:12 – 0:40"]],
  stillOf: [[NAME, "0:13"]],
  noFile: [["photo"], ["movie"]],
  pageTitle: name,
  tooManyAttempts: [[1], [2], [5], [22], [60], [90], [240], [900]],
  iamExplanation: name,
  accountList: numbers,
  addAccountSteps: name,
  removeAccountOf: name,
  removeAccountTitle: name,
  removeAccountExplanation: name,
  accountRemoved: name,
  helpers: numbers,
  helperTimes: [[TIME, TIME]],
  helperEndOf: [[TIME]],
  faceIsNow: [
    [null, false],
    [{ name: null }, false],
    [{ name: NAME }, false],
    [{ name: NAME }, true],
  ],
  whatWasSaid: [you, someone, nobody].flatMap(
    (who): [typeof who, string[], string[], string[]][] => [
      [who, [NAME], [], []],
      [who, [NAME], [OTHER], []],
      [who, [NAME], [OTHER, "Ewa"], []],
      [who, [], [NAME], []],
      [who, [], [NAME, OTHER], []],
      [who, [], [], [NAME]],
    ],
  ),
  undoneBy: [
    [you, TIME],
    [someone, TIME],
    [nobody, TIME],
  ],
  undoWhat: name,
  scanned: ofTotal,
  scanSpeed: [
    [0.5, 3],
    [1, 1],
    [2, 1],
    [1, 2],
    [22, 1234],
    [2, 7000],
    [90, 6000],
  ],
  moviesWaiting: [
    [1, true],
    [2, false],
  ],
  found: [
    [1, 2],
    [5, 0, 2],
    [5, 3, 5],
  ],
  scannedPhotos: kinds,
  skippedPhotos: numbers,
  photoPage: ofTotal,
  uploading: ofTotal,
  uploaded: [[0, 0], [1, 0], [0, 1], ...ofTotal],
  notUploaded: numbers,
  uploadedPhotos: numbers,
  onlyNewest: numbers,
  skippedBecause: [["Damaged"]],
  deletePhoto: name,
  deleteExplanation: name,
  deleted: name,
  photoFrom: name,
  movieFrom: name,
  withLength: [1, 2, 5, 60, 65, 3600, 3930, 7325].map((seconds) => [
    NAME,
    seconds,
  ]),
  photoAndFaces: [
    [NAME, [], 0],
    [NAME, [OTHER], 0],
    ...NUMBERS.map((count): [string, string[], number] => [
      NAME,
      [OTHER],
      count,
    ]),
  ],
  near: [[[NAME, OTHER]]],
  inFolder: name,
  moreCopies: numbers,
  shownOnce: numbers,
  openCopy: name,
  notTheSameAs: name,
  saidDifferent: [
    [you, TIME],
    [someone, TIME],
    [nobody, TIME],
  ],
  pixels: [[4032, 3024]],
  faces: numbers,
  aboutPerson: name,
  unnamedFace: numbers,
  searchedFor: [
    ...names,
    ...KINDS.flatMap((one): [string[], Kinds][] => [
      [[NAME], one],
      [[], one],
    ]),
  ],
  peopleInPhoto: kinds,
  peopleNotInPhoto: kinds,
  chosenPeople: [
    [NAME, []],
    [NAME, [OTHER]],
    [NAME, [OTHER, "Ewa"]],
  ],
  peopleFound: numbers,
  personChosen: name,
  withPhotos: nameAndNumber,
  photoDates: KINDS.map((one) => [NAME, OTHER, one]),
  noDate: numbers,
  noTown: { none: numbers, no_town: numbers },
  photosFound: [...withMovies, [0, 0, "movies"], [0, 0, "both"]],
  nothingFound: kinds,
  leftOut: lacks.flatMap((lack) =>
    withMovies.map(([count, movies]): [number, typeof lack, number] => [
      count,
      lack,
      movies,
    ]),
  ),
  showLeftOut: lacks.flatMap((lack) =>
    KINDS.map((one): [typeof lack, Kinds] => [lack, one]),
  ),
  removeCondition: [[NAME], ...nameAndNumber, [NAME, 0, 0, "both"]],
  conditions: {
    with: name,
    without: name,
    from: name,
    to: name,
    days: [[NAME, OTHER]],
    place: name,
  },
  peopleGone: numbers,
  withAndWithout: names,
  onlyWith: names,
  onlyWithout: names,
  notUnderstood: names,
  numberOnMap: numbers,
  map: kinds,
  noPhotosOnMap: kinds,
  showNotOnMap: kinds,
  photosHere: withMovies,
  photosNear: [
    [3, NAME],
    [3, null, 2],
  ],
  photosIn: [
    [3, NAME],
    [3, "", 2],
  ],
  notOnMap: withMovies,
  townsIn: nameAndNumber,
  similarFound: withMovies,
  movieOfExample: name,
  similarFoundFor: [[NAME, OTHER]],
  ruledOut: withMovies,
  whoIsExample: [
    [null, false],
    [undefined, false],
    [NAME, false],
    [NAME, true],
  ],
  thisIs: name,
  alsoChosen: numbers,
  similarFace: [
    [NAME, OTHER],
    [undefined, OTHER],
  ],
  probably: [[NAME], ...nameAndNumber],
  facesInExample: [[1, NAME], ...numbers],
  lastBackup: name,
  backupSize: name,
  size: [[0], [1], [1e6], [2e6], [999_500_000], [2.345e9], [1.2e12]],
  folderChecked: name,
  problemFolders: names,
  oneFolderFiles: [
    [5, 0],
    [5, 2, 3],
    [5, 0, 5],
  ],
  onlyHere: withMovies,
  removeFolder: name,
  removeFolderTitle: name,
  removeFolderExplanation: withMovies,
  folderFiles: [
    [0, 0],
    [5, 0],
    [5, 2, 3],
    [5, 0, 5],
  ],
  gonePhotos: withMovies,
  removePhoto: name,
  removeExplanation: withMovies,
  removed: NUMBERS.flatMap((count) =>
    KINDS.map((one): [number, Kinds] => [count, one]),
  ),
  skippedFiles: numbers,
  onlyFirst: numbers,
  photoCount: withMovies,
  groups: numbers,
  groupsForVisitors: numbers,
  whoIsGroup: numbers,
  facesOfGroup: numbers,
  groupNumber: numbers,
  chooseGroup: numbers,
  hideChosen: numbers,
  named: name,
  groupsHidden: numbers,
  hiddenPeople: numbers,
  showAgainWho: name,
  sameNameTitle: name,
  sameNameExplanation: name,
  samePersonWith: name,
  otherPerson: name,
  faceOf: name,
  renameTitle: name,
  mergeTitle: name,
  mergeHint: name,
  mergeSure: [[NAME, OTHER]],
  mergeExplanation: name,
  merged: name,
  deletePersonTitle: name,
  deletePersonExplanation: name,
  personDeleted: name,
  faceNumber: numbers,
  photoOfFace: numbers,
  movieAt: name,
  movieOfFace: [[3, NAME]],
  fromTime: name,
  allPhotosOf: KINDS.map((one) => [NAME, one]),
  allPhotosOfGroup: kinds,
  timeTravelOf: name,
  chosenFaces: numbers,
  takeFacesAway: name,
  facesConfirmed: numbers,
  facesMoved: NUMBERS.map((count): [number, string] => [count, NAME]),
  facesTakenAway: numbers,
  questionsLink: numbers,
  isThis: name,
  maybe: name,
  confirmedFaces: name,
  confirmedFace: nameAndNumber,
  yourAnswerWas: name,
  openQuestions: numbers,
  lookalikes: {
    show: { open: numbers, decided: numbers, kept: numbers },
    left: numbers,
    filesIn: ofTotal,
    toReport: numbers,
    photoNumber: numbers,
    faces: numbers,
    buttonFor: nameAndNumber,
    chosenBy: [[NAME], [null]],
    said: { favourite: numbers, kept: numbers, notKept: numbers },
    totals: NUMBERS.map((count) => [count, count + 1, count, "5 MB"]),
    uploadsAmongThem: numbers,
    checked: name,
    openFile: name,
  },
};

/** Everything that the functions say, with their names. */
function sayAll(texts: object, given: object): [string, string][] {
  return Object.entries(texts).flatMap(([key, value]: [string, unknown]) => {
    const own = (given as Record<string, unknown>)[key];
    if (typeof value === "function")
      return (own as unknown[][]).flatMap((one) =>
        [(value as (...given: unknown[]) => unknown)(...one)]
          .flat()
          .map((said): [string, string] => [key, String(said)]),
      );
    if (typeof value === "string") return [[key, value]];
    return sayAll(value as object, own ?? {});
  });
}

test.each([
  ["English", en],
  ["Polish", pl],
])("every text in %s can be read", (_, texts) => {
  const said = sayAll(texts, samples);
  expect(said.length).toBeGreaterThan(900);
  for (const [key, sentence] of said) {
    expect(sentence, key).toMatch(/\S/);
    expect(sentence, key).not.toMatch(/undefined|NaN|null|\[object|\$\{/);
    expect(sentence, key).not.toMatch(/ {2}| [,.]|\.\.|^\s|\s$/);
  }
});

test("Polish leaves nothing in English", () => {
  const same = Object.entries(pl).filter(
    ([key, value]) =>
      typeof value === "string" && value === en[key as keyof typeof en],
  );
  // Names, which are the same everywhere.
  expect(same.map(([key]) => key)).toEqual([
    "appName",
    "geoNames",
    "placeNamesLicence",
    "naturalEarth",
  ]);
});

test("Polish never changes the name of a person", () => {
  for (const [key, sentence] of sayAll(pl, samples))
    if (/Łucj|Nowak/.test(sentence)) expect(sentence, key).toContain(NAME);
});

test.each([
  [0, "0 zdjęć"],
  [1, "1 zdjęcie"],
  [2, "2 zdjęcia"],
  [5, "5 zdjęć"],
  [12, "12 zdjęć"],
  [22, "22 zdjęcia"],
  [25, "25 zdjęć"],
  [112, "112 zdjęć"],
])("Polish counts %i photos as %s", (count, photos) => {
  expect(pl.photosFound(count)).toBe(photos);
  expect(pl.removed(count)).toBe(`Usunięto ${photos}.`);
});

test.each([
  [1, "1 film"],
  [2, "2 filmy"],
  [5, "5 filmów"],
  [12, "12 filmów"],
  [22, "22 filmy"],
  [25, "25 filmów"],
  [112, "112 filmów"],
])("Polish counts %i movies as %s", (count, movies) => {
  expect(pl.photosFound(count, count)).toBe(movies);
  expect(pl.photosFound(count + 5, count)).toBe(`5 zdjęć i ${movies}`);
  expect(pl.removed(count, "movies")).toBe(`Usunięto ${movies}.`);
});

test("photos and movies are counted apart", () => {
  expect(en.photosFound(12, 3)).toBe("9 photos and 3 movies");
  expect(en.photosFound(2, 1)).toBe("1 photo and 1 movie");
  expect(en.photosFound(0, 0, "movies")).toBe("0 movies");
  expect(pl.photosFound(0, 0, "both")).toBe("0 zdjęć i filmów");
  // The verb fits what comes right after it, or both.
  expect(pl.removeExplanation(7, 2)).toContain("zniknie 5 zdjęć i 2 filmy");
  expect(pl.leftOut(4, lacks[0], 1)).toContain(
    "Mogą pasować jeszcze 3 zdjęcia",
  );
  expect(pl.leftOut(5, lacks[0], 5)).toContain("Może pasować jeszcze 5 filmów");
  expect(pl.notOnMap(6, 1)).toContain("5 zdjęć i 1 film nie mają lokalizacji");
});

test("the length of a movie is said in words", () => {
  expect(en.withLength("Movie", 3661)).toBe(
    "Movie, 1 hour, 1 minute, and 1 second long",
  );
  expect(pl.withLength("Film", 65)).toBe("Film, długość: 1 minuta i 5 sekund");
  expect(pl.withLength("Film", 7322)).toBe(
    "Film, długość: 2 godziny, 2 minuty i 2 sekundy",
  );
});

test.each([
  [1, "Może pasować", "nie ma lokalizacji", "Jest jeszcze 1 inna kopia."],
  [2, "Mogą pasować", "nie mają lokalizacji", "Są jeszcze 2 inne kopie."],
  [5, "Może pasować", "nie ma lokalizacji", "Jest jeszcze 5 innych kopii."],
  [12, "Może pasować", "nie ma lokalizacji", "Jest jeszcze 12 innych kopii."],
  [22, "Mogą pasować", "nie mają lokalizacji", "Są jeszcze 22 inne kopie."],
])("Polish verbs and adjectives fit %i", (count, fit, lack, copies) => {
  expect(pl.leftOut(count, lacks[0])).toContain(fit);
  expect(pl.notOnMap(count)).toContain(lack);
  expect(pl.shownOnce(count)).toContain(copies);
});

test("Polish counts other things", () => {
  const all = <T>(say: (count: number) => T) => [1, 2, 5, 22].map(say);
  expect(all(pl.peopleFound)).toEqual([
    "Znaleziono 1 imię.",
    "Znaleziono 2 imiona.",
    "Znaleziono 5 imion.",
    "Znaleziono 22 imiona.",
  ]);
  expect(all(pl.groupsHidden)).toEqual([
    "Ukryto 1 grupę.",
    "Ukryto 2 grupy.",
    "Ukryto 5 grup.",
    "Ukryto 22 grupy.",
  ]);
  expect(all(pl.tooManyAttempts).map((said) => said.split(" za ")[1])).toEqual([
    "1 sekundę.",
    "2 sekundy.",
    "5 sekund.",
    "22 sekundy.",
  ]);
  expect(pl.scanSpeed(2, 10)).toBe(
    "Około 2 zdjęć na minutę, zostało około 5 minut.",
  );
  expect(pl.scanSpeed(1, 120)).toBe(
    "Około 1 zdjęcia na minutę, zostało około 2 godzin.",
  );
});

test("the report counts groups and files", () => {
  expect(en.lookalikes.totals(1, 2, 1, "5 MB")).toBe(
    "1 group, 2 files. Without a tick: 1 file, 5 MB.",
  );
  expect(pl.lookalikes.totals(22, 112, 5, "5 MB")).toBe(
    "22 grupy, 112 plików. Niezaznaczone: 5 plików, 5 MB.",
  );
});

test.each([
  ["English", en],
  ["Polish", pl],
])("no two keys of a page are the same in %s", (_, { keys, lookalikes }) => {
  for (const letters of [Object.values(keys), Object.values(lookalikes.keys)]) {
    // Letters such as Ł need Alt on a Polish keyboard, and useKeys ignores that.
    for (const letter of letters) expect(letter).toMatch(/^[A-Z]$/);
    expect(new Set(letters).size).toBe(letters.length);
  }
  for (const letter of Object.values(lookalikes.keys))
    expect(lookalikes.useKeys).toContain(`${letter} `);
});
