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
}

export interface Uploads {
  count: number;
  uploads: Upload[];
}

export class RequestFailed extends Error {
  constructor(
    /** The HTTP status, or 0 when there was no answer. */
    readonly status: number,
    /** Seconds to wait before trying again. */
    readonly wait = 0,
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
    throw new RequestFailed(response.status, wait);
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

/** Says whether the photo is new. False means that it was uploaded before. */
export async function uploadPhoto(file: File): Promise<boolean> {
  const address = `/api/uploads?name=${encodeURIComponent(file.name)}`;
  const response = await request(address, { method: "POST", body: file });
  return !((await response.json()) as { already_there: boolean }).already_there;
}

export async function deleteUpload(id: number): Promise<void> {
  await request(`/api/uploads/${String(id)}`, { method: "DELETE" });
}
