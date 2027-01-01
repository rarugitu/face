/** Talks to the server. */
export interface Account {
  name: string;
  role: "owner" | "family";
}

export interface SessionState {
  needs_setup: boolean;
  account: Account | null;
  /** The name of the login service on the internet, if there is one. */
  iam: string | null;
  /** Whether people can look at everything without a login. */
  visitors_may_look: boolean;
}

export interface GonePhoto {
  id: number;
  kind: PhotoKind;
  path: string | null;
  missing_since: string | null;
}

/** One of several photo folders, such as those of a NAS. */
export interface OneFolder {
  /** Empty until the scanner has seen it. */
  id: number | null;
  name: string;
  /** False when the owner has disconnected it, but its photos are still in the library. */
  connected: boolean;
  checking: boolean;
  checked_at: string | null;
  problem: "unavailable" | "empty" | null;
  files: number;
  /** How many of them are movies. */
  movies: number;
  waiting: number;
  /** Photos and movies that go when this folder is removed from the library. */
  only_here: number | null;
  only_here_movies: number | null;
}

/** The numbers are those of all connected folders together. */
export interface FolderState {
  connected: boolean;
  /** Several folders can be connected, as on a Raspberry Pi. */
  several: boolean;
  folders: OneFolder[];
  checking: boolean;
  checked_at: string | null;
  problem: "unavailable" | "empty" | null;
  files: number;
  /** How many of them are movies. */
  movies: number;
  waiting: number;
  /** How many of those are movies. They are scanned after all photos. */
  movies_waiting: number;
  per_minute: number | null;
  gone_count: number;
  gone_movies: number;
  gone: GonePhoto[];
  skipped_count: number;
  skipped: { path: string; reason: string }[];
}

export interface Upload {
  id: number;
  name: string;
  /** What the camera's clock showed. Known once the photo has been scanned. */
  taken_at: string | null;
  state: "waiting" | "done" | "skipped";
  /** Why it was skipped. */
  reason: string | null;
  /** Family members may delete only what nobody else has uploaded. */
  may_delete: boolean;
}

export interface Uploads {
  count: number;
  uploads: Upload[];
}

/** Counts files, so a photo that was added twice counts twice, except in `photos`. */
export interface ScanProgress {
  total: number;
  done: number;
  waiting: number;
  /** How many of those are movies. They are scanned after all photos. */
  movies_waiting: number;
  skipped: number;
  /** Photos the scan does now. Empty while there is none, or when it has just begun. */
  per_minute: number | null;
  /** The folder is being checked, so more photos may follow. */
  checking: boolean;
  /** Some photos may still turn out to be copies, which lists then hide. */
  comparing: boolean;
  problem: FolderState["problem"];
  /** The names of the folders with a problem, if there are several. */
  problem_folders: string[];
  /** With movies. */
  photos: number;
  movies: number;
  faces: number;
}

export type PhotoKind = "photo" | "movie";

/** A photo or movie in a list. Lists show each picture once. */
export interface ListedPhoto {
  id: number;
  taken_at: string | null;
  kind: PhotoKind;
  /** In thousandths of a second, like all times in a movie. Null for photos. */
  length_ms: number | null;
  /** How many other copies of the same picture the list leaves out. */
  copies: number;
}

export interface PhotoPage {
  photos: ListedPhoto[];
  has_older: boolean;
}

/** When a face can be seen in a movie, and when its best picture was. Null in photos. */
export interface Moment {
  seen_from_ms: number | null;
  seen_at_ms: number | null;
  seen_to_ms: number | null;
}

/** Why no town can find a photo: it has no coordinates, or no town is near them. */
export type NoTown = "none" | "no_town";

/** What every kind of search gives. */
export interface ResultPage {
  photos: PhotoPage["photos"];
  /** `after` in the address of the next page. Empty on the last one. */
  next: string | null;
  /** On all pages together, with movies. */
  total: number;
  /** How many of them are movies. */
  movies: number;
}

export interface SearchPage extends ResultPage {
  /** Photos that may fit, but lack a date or town. These values find them. */
  left_out: {
    date: "none" | null;
    place: NoTown | null;
    photos: number;
    /** How many of them are movies. */
    movies: number;
  }[];
}

/** The moment is that of the face. */
export interface SimilarPhoto extends ListedPhoto, Moment {
  /** The most similar face in this photo. */
  face_id: number;
  /** Empty if nobody has named that face. */
  person: { id: number; name: string } | null;
}

/** Photos with faces that look like an example, the most similar first. */
export interface SimilarPage extends ResultPage {
  photos: SimilarPhoto[];
  /** Photos left out because someone said that they show someone else. */
  ruled_out: number;
  ruled_out_movies: number;
}

/** For a face in the library: also which photo it is in, and when it can be seen there. */
export interface SimilarToFace extends SimilarPage, Moment {
  photo_id: number;
}

/** What a face looks like to one version of the software. Both belong together. */
export interface Example {
  model: string;
  vector: number[];
}

/** Where a face is in a photo, as fractions of the upright photo from 0 to 1. */
export interface FacePosition {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

/** A photo from outside the library. The server has forgotten it when this arrives. */
export interface ExamplePhoto {
  model: string;
  width: number;
  height: number;
  /** A JPEG, encoded as Base64. */
  preview: string;
  /** From left to right. */
  faces: (FacePosition & {
    vector: number[];
    /** Who the software takes it for. Empty if it is not sure, or the group has no name. */
    person: { id: number; name: string } | null;
  })[];
}

export interface CountryChoice {
  code: string;
  photos: number;
  towns: { id: number; name: string; photos: number }[];
}

/** What occurs in the library. Those with the most photos come first. */
export interface SearchChoices {
  /** With movies, like all numbers of photos here. */
  photos: number;
  movies: number;
  first_day: string | null;
  last_day: string | null;
  without_date: number;
  without_location: number;
  without_town: number;
  countries: CountryChoice[];
}

/** A part of the map, as fractions of its size. Across the date line, `right` is more than 1. */
export interface Area {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

/** Photos that were taken near each other. */
export interface Circle {
  /** Together with the zoom, these find its photos. */
  column: number;
  row: number;
  x: number;
  y: number;
  photos: number;
  /** How many of them are movies. */
  movies: number;
  /** The first in the list of its photos. */
  photo_id: number;
  /** The nearest one. Empty when none is near, such as at sea. */
  town: string | null;
}

export interface MapPart {
  /** The largest first. */
  circles: Circle[];
  /** The names to show on the map, the largest towns first. */
  towns: { id: number; name: string; x: number; y: number }[];
}

export interface CirclePage extends ResultPage {
  town: string | null;
  /** Of the circle on the map. Any square in it finds its photos. */
  column: number | null;
  row: number | null;
}

/** Everything with photos on the map. Those with the most photos come first. */
export interface MapPlaces {
  /** With a location, and with movies. */
  photos: number;
  movies: number;
  /** Holds all of them. */
  area: Area | null;
  without_location: number;
  movies_without_location: number;
  /** On the map, but in no country. */
  without_town: number;
  without_town_area: Area | null;
  countries: {
    code: string;
    photos: number;
    movies: number;
    area: Area;
    towns: {
      id: number;
      name: string;
      photos: number;
      movies: number;
      area: Area;
    }[];
  }[];
}

export type AnswerKind = "yes" | "no" | "not sure";

/** Is this face that person? */
export interface Question {
  face_id: number;
  person: { id: number; name: string };
  /** Confirmed faces of that person, the most similar first. */
  examples: number[];
}

/** The next questions, and how many are open in total. */
export interface Questions {
  open: number;
  questions: Question[];
}

export interface FaceDetails extends FacePosition, Moment {
  id: number;
  /** Without a name, this is a group of similar faces. */
  person: { id: number; name: string | null } | null;
}

/** The folder is null for uploads, and empty at the top. */
export interface PhotoFile {
  name: string;
  folder: string | null;
  missing: boolean;
}

/** The same picture in another size or format. */
export interface PhotoCopy {
  id: number;
  kind: PhotoKind;
  length_ms: number | null;
  width: number;
  height: number;
  /** In the lists. Of all copies of a picture, one is. */
  shown: boolean;
  files: PhotoFile[];
}

/** Someone said that another photo is not the same picture. */
export interface DifferentPhoto extends Doer {
  said: number;
  photo_id: number;
  may_undo: boolean;
}

export interface PhotoDetails {
  id: number;
  kind: PhotoKind;
  /** Null for photos. */
  length_ms: number | null;
  /** Of the upright photo, in full size. */
  width: number;
  height: number;
  taken_at: string | null;
  /** Where it is on the map. Can be there without a place, such as at sea. */
  spot: { x: number; y: number } | null;
  /** The nearest town, and its city when it is only a district. */
  place: { town: string; city: string | null; country: string } | null;
  /** All hold the same photo. */
  files: PhotoFile[];
  /** From left to right. */
  faces: FaceDetails[];
  /** False for a copy that lists leave out. */
  shown: boolean;
  /** All others of the same picture. The one that is shown comes first. */
  copies: PhotoCopy[];
  /** Always empty for visitors. */
  different: DifferentPhoto[];
}

export type OriginalProblem = "folder_off" | "no_access" | "changed" | "gone";

export class RequestFailed extends Error {
  constructor(
    /** The HTTP status, or 0 when there was no answer. */
    readonly status: number,
    /** Seconds to wait before trying again. */
    readonly wait = 0,
    /** What the server says about the reason. */
    readonly detail?: unknown,
  ) {
    super(`Request failed: ${String(status)}`);
  }
}

async function request(address: string, options?: RequestInit) {
  const response = await fetch(address, options).catch(() => {
    throw new RequestFailed(0);
  });
  if (!response.ok) {
    const wait = Number(response.headers.get("Retry-After"));
    const body = (await response.json().catch(() => null)) as {
      detail?: unknown;
    } | null;
    throw new RequestFailed(response.status, wait, body?.detail);
  }
  return response;
}

function post(address: string, body: unknown = {}) {
  return request(address, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function getSession(): Promise<SessionState> {
  const response = await request("/api/session");
  return (await response.json()) as SessionState;
}

export async function setUp(name: string, password: string): Promise<Account> {
  const response = await post("/api/setup", { name, password });
  return (await response.json()) as Account;
}

export async function logIn(name: string, password: string): Promise<Account> {
  const response = await post("/api/login", { name, password });
  return (await response.json()) as Account;
}

/** Gives the address that also ends the login at the login service, if that is needed. */
export async function logOut(): Promise<string | null> {
  const response = await post("/api/logout");
  return ((await response.json()) as { next: string | null }).next;
}

export async function changePassword(
  current: string,
  password: string,
): Promise<void> {
  await post("/api/password", { current, new: password });
}

export interface ListedAccount extends Account {
  id: number;
}

/** Everyone who has logged in. Only for the owner, as are the two below. */
export async function getAccounts(): Promise<ListedAccount[]> {
  const response = await request("/api/accounts");
  return ((await response.json()) as { accounts: ListedAccount[] }).accounts;
}

export async function letVisitorsLook(mayLook: boolean): Promise<void> {
  await request("/api/visitors", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ may_look: mayLook }),
  });
}

export async function removeAccount(id: number): Promise<void> {
  await request(`/api/accounts/${String(id)}`, { method: "DELETE" });
}

/** A command on another computer that may help with scanning. */
export interface Helper {
  id: number;
  started_at: string;
  expires_at: string;
}

export interface HelperList {
  helpers: Helper[];
  /** Whether this login came from the login service. A password is not enough to allow one. */
  may_allow: boolean;
}

export async function getHelpers(): Promise<HelperList> {
  const response = await request("/api/helpers");
  return (await response.json()) as HelperList;
}

export async function allowHelper(code: string): Promise<void> {
  await post("/api/helpers", { code });
}

export async function endHelper(id: number): Promise<void> {
  await request(`/api/helpers/${String(id)}`, { method: "DELETE" });
}

export async function getFolder(): Promise<FolderState> {
  const response = await request("/api/folder");
  return (await response.json()) as FolderState;
}

export async function checkFolder(): Promise<void> {
  await post("/api/folder/check");
}

/** Gives the number of photos that were removed. Photos that have come back are kept. */
export async function removePhotos(ids: number[]): Promise<number> {
  const response = await post("/api/folder/remove", { ids });
  return ((await response.json()) as { removed: number }).removed;
}

/** Removes the photos of a folder that is not connected any more, and gives their number. */
export async function forgetFolder(id: number): Promise<number> {
  const response = await post("/api/folder/forget", { id });
  return ((await response.json()) as { removed: number }).removed;
}

/** The nightly backups on the NAS, which not every installation has. */
export interface BackupState {
  nightly: boolean;
  /** Why the owner should look after them. Empty when all is well. */
  warning: "failed" | "old" | "never" | null;
  problem: "folder" | "no space" | "damaged" | "failed" | null;
  good_at: string | null;
  good_size: number | null;
}

export async function getBackup(): Promise<BackupState> {
  const response = await request("/api/backup");
  return (await response.json()) as BackupState;
}

/** In bytes. */
export interface Space {
  folder: number;
  uploads: number;
  /** Empty until the scanner has counted them. */
  previews: number | null;
  database: number;
}

export async function getSpace(): Promise<Space> {
  const response = await request("/api/space");
  return (await response.json()) as Space;
}

export async function getUploads(): Promise<Uploads> {
  const response = await request("/api/uploads");
  return (await response.json()) as Uploads;
}

export async function getProgress(): Promise<ScanProgress> {
  const response = await request("/api/scan");
  return (await response.json()) as ScanProgress;
}

/** The newest photos, or those that follow after the photo `before`. */
export async function getPhotos(before?: number): Promise<PhotoPage> {
  const query = before === undefined ? "" : `?before=${String(before)}`;
  const response = await request(`/api/photos${query}`);
  return (await response.json()) as PhotoPage;
}

export function previewAddress(id: number): string {
  return `/api/photos/${String(id)}/preview`;
}

export function fullSizeAddress(id: number): string {
  return `/api/photos/${String(id)}/full`;
}

export function originalAddress(id: number): string {
  return `/api/photos/${String(id)}/original`;
}

/** The original of a movie, which the browser asks for in parts. */
export function movieAddress(id: number): string {
  return `/api/photos/${String(id)}/movie`;
}

/** The picture of a movie in which a face is best seen, at its `seen_at_ms`. */
export function stillAddress(id: number, at: number): string {
  return `/api/photos/${String(id)}/stills/${String(at)}`;
}

export async function getPhoto(id: number): Promise<PhotoDetails> {
  const response = await request(`/api/photos/${String(id)}`);
  return (await response.json()) as PhotoDetails;
}

/** Says that a copy which lists leave out is another picture. From then on, they show it too. */
export async function notTheSamePicture(copy: number): Promise<void> {
  await post(`/api/photos/${String(copy)}/different`);
}

export async function undoDifferent(id: number, said: number): Promise<void> {
  const address = `/api/photos/${String(id)}/different/${String(said)}`;
  await request(address, { method: "DELETE" });
}

export type Neighbour = Pick<ListedPhoto, "id" | "kind" | "length_ms">;

/** What is next to this one in the list of all photos and movies. */
export async function getNeighbours(
  id: number,
): Promise<{ newer: Neighbour | null; older: Neighbour | null }> {
  const response = await request(`/api/photos/${String(id)}/neighbours`);
  return (await response.json()) as {
    newer: Neighbour | null;
    older: Neighbour | null;
  };
}

/** Why the original cannot be opened now, or null when it can. */
export async function getOriginalProblem(
  id: number,
): Promise<OriginalProblem | null> {
  const response = await request(`/api/photos/${String(id)}/original/state`);
  return ((await response.json()) as { problem: OriginalProblem | null })
    .problem;
}

/** `query` is what follows the question mark in the address of the search page. */
export async function findPhotos(query: string): Promise<SearchPage> {
  const response = await request(`/api/search?${query}`);
  return (await response.json()) as SearchPage;
}

/** `query` holds nothing but the page, such as `after=0.7_12`. */
export async function findSimilarToFace(
  face: number,
  query: string,
): Promise<SimilarToFace> {
  const page = query && `&${query}`;
  const response = await request(
    `/api/search/similar?face=${String(face)}${page}`,
  );
  return (await response.json()) as SimilarToFace;
}

/** For a face from outside. It goes into the body, because addresses end up in logs. */
export async function findSimilarToExample(
  example: Example,
  query: string,
): Promise<SimilarPage> {
  const after = new URLSearchParams(query).get("after");
  const response = await post("/api/search/similar", {
    ...example,
    ...(after !== null && { after }),
  });
  return (await response.json()) as SimilarPage;
}

/** Finds the faces in a photo, without adding it to the library. */
export async function lookAtExample(
  file: File,
  signal: AbortSignal,
): Promise<ExamplePhoto> {
  const response = await request("/api/search/example", {
    method: "POST",
    body: file,
    signal,
  });
  return (await response.json()) as ExamplePhoto;
}

export async function getSearchChoices(): Promise<SearchChoices> {
  const response = await request("/api/search/choices");
  return (await response.json()) as SearchChoices;
}

/** What the map shows there. The zoom is a whole number. */
export async function getMapPart(zoom: number, area: Area): Promise<MapPart> {
  const { left, top, right, bottom } = area;
  const query = new URLSearchParams(
    Object.entries({ zoom, left, top, right, bottom }).map(([name, value]) => [
      name,
      String(value),
    ]),
  );
  const response = await request(`/api/map?${query.toString()}`);
  return (await response.json()) as MapPart;
}

export async function getMapPlaces(): Promise<MapPlaces> {
  const response = await request("/api/map/places");
  return (await response.json()) as MapPlaces;
}

/** `query` says which circle, and which page of its photos. */
export async function findCirclePhotos(query: string): Promise<CirclePage> {
  const response = await request(`/api/map/photos?${query}`);
  return (await response.json()) as CirclePage;
}

/** Says whether the photo is new. False means that it was uploaded before. */
export async function uploadPhoto(file: File): Promise<boolean> {
  const address = `/api/uploads?name=${encodeURIComponent(file.name)}`;
  const response = await request(address, { method: "POST", body: file });
  return !((await response.json()) as { already_there: boolean }).already_there;
}

export async function deleteUpload(id: number): Promise<void> {
  await request(`/api/uploads/${String(id)}`, { method: "DELETE" });
}

export function faceAddress(id: number): string {
  return `/api/faces/${String(id)}/picture`;
}

/** A person, or a group of similar faces that nobody has named. */
export interface Person {
  id: number;
  name: string | null;
  hidden: boolean;
  faces: number;
  /** With movies. */
  photos: number;
  movies: number;
  /** The main picture. Empty when there are no faces. */
  face_id: number | null;
  /** Whether a person chose the main picture. */
  face_chosen: boolean;
}

/** After a change to someone's faces, with the numbers of the answers that it stored. */
export interface ChangedPerson extends Person {
  answers: number[];
}

/** One face, and who it is now. */
export interface OneFace extends Moment {
  id: number;
  photo_id: number;
  /** By a person, and not a guess. */
  confirmed: boolean;
  /** Without a name, this is a group of similar faces. */
  person: { id: number; name: string | null } | null;
}

export type PeopleKind = "named" | "unnamed" | "hidden";

export interface PeoplePage {
  /** On all pages. */
  total: number;
  people: Person[];
}

export interface FacePage {
  /** `confirmed` means by a person, and not a guess. */
  faces: ({ id: number; photo_id: number; confirmed: boolean } & Moment)[];
  has_older: boolean;
}

const MOST_PEOPLE = 200; // what the server gives at once

/** The first people of a kind, at least `most` if there are that many. */
export async function getPeople(
  kind: PeopleKind,
  most = Infinity,
): Promise<PeoplePage> {
  const people = new Map<number, Person>();
  for (let offset = 0; ; offset += MOST_PEOPLE) {
    const response = await request(
      `/api/people?show=${kind}&offset=${String(offset)}&limit=${String(MOST_PEOPLE)}`,
    );
    const page = (await response.json()) as PeoplePage;
    for (const person of page.people) people.set(person.id, person);
    if (people.size >= most || offset + MOST_PEOPLE >= page.total)
      return { total: page.total, people: [...people.values()] };
  }
}

const personAddress = (id: number) => `/api/people/${String(id)}`;

async function readPerson(response: Promise<Response>): Promise<Person> {
  return (await (await response).json()) as Person;
}

export function getPerson(id: number): Promise<Person> {
  return readPerson(request(personAddress(id)));
}

/** The newest faces of a person, or those that follow after the face `before`. */
export async function getFaces(id: number, before?: number): Promise<FacePage> {
  const query = before === undefined ? "" : `?before=${String(before)}`;
  const response = await request(`${personAddress(id)}/faces${query}`);
  return (await response.json()) as FacePage;
}

export async function getFace(id: number): Promise<OneFace> {
  const response = await request(`/api/faces/${String(id)}`);
  return (await response.json()) as OneFace;
}

/** `sameName` says that there really are two people with this name. Also in `newPerson`. */
export function namePerson(
  id: number,
  name: string,
  sameName = false,
): Promise<Person> {
  return readPerson(
    request(`${personAddress(id)}/name`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, same_name: sameName }),
    }),
  );
}

async function readChanged(
  response: Promise<Response>,
): Promise<ChangedPerson> {
  return (await (await response).json()) as ChangedPerson;
}

/**
 * Moves faces to someone who is not in the library yet. `insteadOf` is the person that the software
 * asked about. Also in `moveFaces`.
 */
export function newPerson(
  faces: number[],
  name: string,
  more: { sameName?: boolean; insteadOf?: number | undefined } = {},
): Promise<ChangedPerson> {
  const { sameName = false, insteadOf } = more;
  return readChanged(
    post("/api/people", {
      ...{ faces, name, same_name: sameName },
      instead_of: insteadOf,
    }),
  );
}

/** Joins the others into the person `id`. */
export function mergePeople(id: number, others: number[]): Promise<Person> {
  return readPerson(post(`${personAddress(id)}/merge`, { others }));
}

/** Confirms the faces that are this person already. */
export function moveFaces(
  id: number,
  faces: number[],
  insteadOf?: number,
): Promise<ChangedPerson> {
  return readChanged(
    post(`${personAddress(id)}/faces`, { faces, instead_of: insteadOf }),
  );
}

export function takeFacesAway(
  id: number,
  faces: number[],
): Promise<ChangedPerson> {
  return readChanged(post(`${personAddress(id)}/faces/remove`, { faces }));
}

/** Takes back one of the three changes above. */
export async function undoAnswers(answers: number[]): Promise<void> {
  await post("/api/faces/undo", { answers });
}

/** Makes one of their faces the main picture. This also confirms it. */
export function choosePicture(id: number, face: number): Promise<Person> {
  return readPerson(
    request(`${personAddress(id)}/picture`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ face }),
    }),
  );
}

/** Goes back to the main picture that is picked automatically. */
export function forgetPicture(id: number): Promise<Person> {
  return readPerson(
    request(`${personAddress(id)}/picture`, { method: "DELETE" }),
  );
}

export async function hidePeople(
  people: number[],
  hidden: boolean,
): Promise<void> {
  await post("/api/people/hide", { people, hidden });
}

export async function deletePerson(id: number): Promise<void> {
  await request(personAddress(id), { method: "DELETE" });
}

/** The people who have the name already, if that is why naming someone was refused. */
export function peopleWithThatName(error: unknown): Person[] | undefined {
  if (!(error instanceof RequestFailed)) return undefined;
  const detail = error.detail as
    { reason?: string; people?: Person[] } | string | null | undefined;
  if (typeof detail !== "object" || detail?.reason !== "name taken")
    return undefined;
  return detail.people;
}

/** `first` is the face to begin with, if its question is still open. Also in the two below. */
export async function getQuestions(first?: number): Promise<Questions> {
  const query = first === undefined ? "" : `?first=${String(first)}`;
  const response = await request(`/api/questions${query}`);
  return (await response.json()) as Questions;
}

export async function countQuestions(): Promise<number> {
  const response = await request("/api/questions?limit=0");
  return ((await response.json()) as Questions).open;
}

/** Also gives the questions that follow, because an answer can change them. */
export async function answerQuestion(
  question: Question,
  answer: AnswerKind,
  first?: number,
): Promise<Questions & { answer_id: number }> {
  const response = await post("/api/questions/answers", {
    face_id: question.face_id,
    person_id: question.person.id,
    answer,
    first,
  });
  return (await response.json()) as Questions & { answer_id: number };
}

export async function undoAnswer(
  id: number,
  first?: number,
): Promise<Questions> {
  const address = `/api/questions/answers/${String(id)}/undo`;
  const response = await post(address, { first });
  return (await response.json()) as Questions;
}

/** Who did something. The name is empty when that account was removed. */
export interface Doer {
  by: string | null;
  by_you: boolean;
  at: string;
}

/** What someone said about a face at one moment. Moving it says "no" and "yes" at once. */
export interface HistoryAction extends Doer {
  said: {
    answer_id: number;
    person: { id: number; name: string | null };
    answer: AnswerKind;
  }[];
  undone: Doer | null;
  /** Not undone, and no newer answer has taken its place. */
  counts: boolean;
  may_undo: boolean;
}

export interface FaceHistory {
  /** Who the face is now, and whether a person confirmed that. */
  person: { id: number; name: string | null } | null;
  confirmed: boolean;
  /** The newest first. */
  actions: HistoryAction[];
}

const historyAddress = (face: number) => `/api/faces/${String(face)}/history`;

export async function getHistory(face: number): Promise<FaceHistory> {
  const response = await request(historyAddress(face));
  return (await response.json()) as FaceHistory;
}

export async function undoAction(
  face: number,
  action: HistoryAction,
): Promise<FaceHistory> {
  const answers = action.said.map((said) => said.answer_id);
  const response = await post(`${historyAddress(face)}/undo`, { answers });
  return (await response.json()) as FaceHistory;
}

/**
 * Nobody has decided about a group that is open, or it has changed since. In a decided one, there
 * is one favourite, and someone has seen all the others.
 */
export type LookalikeState = "open" | "decided" | "kept";

/** Photos that look alike. Any photo in the group can stand for it in an address. */
export interface LookalikeGroup {
  /** The one to show for the whole group. */
  photo_id: number;
  /** Without those that are kept as well. */
  files: number;
  photos: number;
  state: LookalikeState;
  /** In bytes. */
  size: number;
  taken_at: string | null;
}

export interface LookalikePage {
  /** How many groups there are of each state. */
  open: number;
  decided: number;
  kept: number;
  /** Photos that still have to be compared. */
  left: number;
  page: number;
  pages: number;
  groups: LookalikeGroup[];
}

export interface LookalikeFile {
  id: number;
  path: string;
  uploaded: boolean;
  size: number;
  /** Of the files of a favourite, one does. */
  stays: boolean;
}

export interface LookalikePhoto extends ListedPhoto {
  width: number;
  height: number;
  faces: number;
  /** `other` means that someone saw it when they chose the favourite. Null means that nobody did. */
  choice: "favourite" | "other" | "kept" | null;
  /** Of a favourite: it has more files than when someone chose it. */
  new_files: boolean;
  /** Who chose. Empty when that account was removed. */
  by: string | null;
  files: LookalikeFile[];
}

export interface Lookalikes {
  photo_id: number;
  state: LookalikeState;
  size: number;
  /** A photo in the group before this one, whatever its state. */
  previous: number | null;
  /** A photo in the next group that is open. */
  next: number | null;
  photos: LookalikePhoto[];
}

export interface ReportedFile {
  id: number;
  photo_id: number;
  path: string;
  uploaded: boolean;
  size: number;
  width: number;
  height: number;
  taken_at: string | null;
  /** This file stays. The others of the same photo do not have it. */
  favourite: boolean;
}

export interface LookalikeReport {
  /** The numbers are those of all pages. */
  groups: number;
  files: number;
  /** Files that do not stay. */
  others: number;
  others_size: number;
  /** How many of those are uploads. */
  uploads: number;
  page: number;
  pages: number;
  /** When the photo folders were last checked. */
  checked_at: string | null;
  items: { photo_id: number; files: ReportedFile[] }[];
}

const lookalikeAddress = (photo: number) => `/api/lookalikes/${String(photo)}`;

export async function getLookalikes(
  show: LookalikeState,
  page: number,
): Promise<LookalikePage> {
  const response = await request(
    `/api/lookalikes?show=${show}&page=${String(page)}`,
  );
  return (await response.json()) as LookalikePage;
}

export async function getLookalikeGroup(photo: number): Promise<Lookalikes> {
  const response = await request(lookalikeAddress(photo));
  return (await response.json()) as Lookalikes;
}

/** `seen` are all photos on the screen. `file` is the one that stays, if the photo has several. */
export async function chooseFavourite(
  photo: number,
  seen: number[],
  file?: number,
): Promise<void> {
  await request(`${lookalikeAddress(photo)}/favourite`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ seen, file_id: file }),
  });
}

/** Refused with 409 if someone has chosen another one meanwhile. */
export async function forgetFavourite(photo: number): Promise<void> {
  await request(`${lookalikeAddress(photo)}/favourite`, { method: "DELETE" });
}

export async function keepPhoto(photo: number, kept: boolean): Promise<void> {
  await request(`${lookalikeAddress(photo)}/kept`, {
    method: kept ? "PUT" : "DELETE",
  });
}

/** Keeps all photos on the screen, or takes that back. */
export async function keepAllPhotos(
  photo: number,
  seen: number[],
  kept: boolean,
): Promise<void> {
  await request(`${lookalikeAddress(photo)}/all-kept`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ seen, kept }),
  });
}

export async function getLookalikeReport(
  page: number,
): Promise<LookalikeReport> {
  const response = await request(`/api/lookalikes/report?page=${String(page)}`);
  return (await response.json()) as LookalikeReport;
}

/** The whole report as a file. Excel expects semicolons where numbers have a comma. */
export const reportAddress = (language: string) =>
  language === "pl"
    ? "/api/lookalikes/report.csv?separator=semicolon"
    : "/api/lookalikes/report.csv";
