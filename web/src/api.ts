/** Talks to the server. */
export interface Account {
  name: string;
  role: "owner" | "family";
}

export interface SessionState {
  needs_setup: boolean;
  account: Account | null;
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
