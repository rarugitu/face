/** Talks to the server. */
export interface Account {
  name: string;
  role: "owner" | "family";
}

export interface SessionState {
  needs_setup: boolean;
  account: Account | null;
}

export interface GonePhoto {
  id: number;
  path: string | null;
  missing_since: string | null;
}

export interface FolderState {
  connected: boolean;
  checking: boolean;
  checked_at: string | null;
  problem: "unavailable" | "empty" | null;
  files: number;
  waiting: number;
  gone_count: number;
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
  skipped: number;
  /** The folder is being checked, so more photos may follow. */
  checking: boolean;
  problem: FolderState["problem"];
  photos: number;
  faces: number;
}

export interface PhotoPage {
  photos: { id: number; taken_at: string | null }[];
  has_older: boolean;
}

export interface PersonSummary {
  id: number;
  /** Empty for a group that nobody has named. */
  name: string | null;
  hidden: boolean;
  faces: number;
  photos: number;
  /** One to show. Empty when there are no faces. */
  face_id: number | null;
}

/** Why no town can find a photo: it has no coordinates, or no town is near them. */
export type NoTown = "none" | "no_town";

export interface SearchPage {
  photos: PhotoPage["photos"];
  /** `after` in the address of the next page. Empty on the last one. */
  next: string | null;
  /** On all pages together. */
  total: number;
  /** Photos that may fit, but lack a date or town. These values find them. */
  left_out: { date: "none" | null; place: NoTown | null; photos: number }[];
}

export interface CountryChoice {
  code: string;
  photos: number;
  towns: { id: number; name: string; photos: number }[];
}

/** What occurs in the library. Those with the most photos come first. */
export interface SearchChoices {
  photos: number;
  first_day: string | null;
  last_day: string | null;
  without_date: number;
  without_location: number;
  without_town: number;
  countries: CountryChoice[];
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

export interface FaceDetails {
  id: number;
  /** Fractions of the upright photo, from 0 to 1. */
  left: number;
  top: number;
  right: number;
  bottom: number;
  /** Without a name, this is a group of similar faces. */
  person: { id: number; name: string | null } | null;
}

export interface PhotoDetails {
  id: number;
  /** Of the upright photo, in full size. */
  width: number;
  height: number;
  taken_at: string | null;
  /** Can be true without a place, such as at sea. */
  has_location: boolean;
  /** The nearest town, and its city when it is only a district. */
  place: { town: string; city: string | null; country: string } | null;
  /** All hold the same photo. The folder is null for uploads, and empty at the top. */
  files: { name: string; folder: string | null; missing: boolean }[];
  /** From left to right. */
  faces: FaceDetails[];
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

export async function logOut(): Promise<void> {
  await post("/api/logout");
}

export async function changePassword(
  current: string,
  password: string,
): Promise<void> {
  await post("/api/password", { current, new: password });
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

export async function getPhoto(id: number): Promise<PhotoDetails> {
  const response = await request(`/api/photos/${String(id)}`);
  return (await response.json()) as PhotoDetails;
}

/** The photos next to this one in the list of all photos. */
export async function getNeighbours(
  id: number,
): Promise<{ newer: number | null; older: number | null }> {
  const response = await request(`/api/photos/${String(id)}/neighbours`);
  return (await response.json()) as {
    newer: number | null;
    older: number | null;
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

export async function getSearchChoices(): Promise<SearchChoices> {
  const response = await request("/api/search/choices");
  return (await response.json()) as SearchChoices;
}

/** Everyone who has a name and is not hidden, in the order of their names. */
export async function getNamedPeople(): Promise<PersonSummary[]> {
  const people: PersonSummary[] = [];
  for (;;) {
    const offset = String(people.length);
    const response = await request(`/api/people?limit=200&offset=${offset}`);
    const page = (await response.json()) as {
      total: number;
      people: PersonSummary[];
    };
    people.push(...page.people);
    if (page.people.length === 0 || people.length >= page.total) return people;
  }
}

export async function getPerson(id: number): Promise<PersonSummary> {
  const response = await request(`/api/people/${String(id)}`);
  return (await response.json()) as PersonSummary;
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
