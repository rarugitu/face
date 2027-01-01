import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { describePhoto } from "./parts/describePhoto";
import { countryName, dayName } from "./parts/searchAddress";
import { language, languageOfBrowser, showIn, text } from "./text";
import { en } from "./text/en";
import { pl } from "./text/pl";

const SETTING = "face-language";

/** The page as it is when someone opens it anew. */
async function open(...languages: string[]) {
  vi.stubGlobal("navigator", { languages });
  vi.resetModules();
  const page = await import("./text");
  return { language: page.language, text: page.text };
}

function serverAnswers(account: object | null, needs_setup = false) {
  const others = { iam: "iam.example", visitors_may_look: false };
  const answers: Record<string, object> = {
    "/api/session": { needs_setup, account, ...others },
    "/api/questions?limit=0": { open: 2, questions: [] },
  };
  vi.stubGlobal(
    "fetch",
    vi.fn((address: string) =>
      Promise.resolve(
        address in answers
          ? Response.json(answers[address])
          : new Response(null, { status: 500 }),
      ),
    ),
  );
}

const choose = (name: string) => {
  fireEvent.click(screen.getByRole("button", { name }));
};

beforeEach(() => {
  localStorage.clear();
  window.history.replaceState(null, "", "/");
});
afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

test.each([
  [["pl"], "pl"],
  [["pl-PL", "en-US"], "pl"],
  [["de-DE", "PL-pl", "en"], "pl"],
  [["en-GB", "pl"], "en"],
  [["de", "fr-CA"], "en"],
  [["plx", "constructor"], "en"],
  [[], "en"],
])("a browser that wants %j gets %s", (wanted, expected) => {
  expect(languageOfBrowser(wanted)).toBe(expected);
});

test("a page opens in the language of the browser", async () => {
  const page = await open("pl-PL", "en");
  expect(page.language).toBe("pl");
  expect(page.text.photos).toBe(pl.photos);
  expect(document.documentElement).toHaveAttribute("lang", "pl");
  expect((await open("de")).text.photos).toBe(en.photos);
  expect(document.documentElement).toHaveAttribute("lang", "en");
});

test("what someone chose counts more than the browser", async () => {
  localStorage.setItem(SETTING, "en");
  expect((await open("pl")).language).toBe("en");
  localStorage.setItem(SETTING, "something else");
  expect((await open("pl")).language).toBe("pl");
});

test("works in a browser that remembers nothing", async () => {
  const refuse = () => {
    throw new DOMException("Not allowed", "SecurityError");
  };
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(refuse);
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(refuse);
  expect((await open("pl")).language).toBe("pl");
  serverAnswers(null);
  render(<App />);
  await screen.findByRole("heading", { name: en.loginTitle });
  choose("Polski");
  await screen.findByRole("heading", { name: pl.loginTitle });
});

test("the login page changes at once, and keeps what was typed", async () => {
  serverAnswers(null);
  render(<App />);
  await screen.findByRole("heading", { name: en.loginTitle });
  fireEvent.change(screen.getByLabelText(en.name), {
    target: { value: "Anna" },
  });
  fireEvent.change(screen.getByLabelText(en.password), {
    target: { value: "a long password" },
  });
  fireEvent.click(screen.getByRole("button", { name: en.loginButton }));
  expect(await screen.findByRole("alert")).toHaveTextContent(en.serverProblem);

  const button = screen.getByRole("button", { name: "Polski" });
  expect(button).toHaveAttribute("lang", "pl");
  button.focus();
  fireEvent.click(button);
  expect(
    screen.getByRole("heading", { name: pl.loginTitle }),
  ).toBeInTheDocument();
  expect(screen.getByLabelText(pl.name)).toHaveValue("Anna");
  expect(screen.getByRole("alert")).toHaveTextContent(pl.serverProblem);
  expect(document.title).toBe(pl.pageTitle(pl.loginTitle));
  expect(document.documentElement).toHaveAttribute("lang", "pl");
  expect(button).toHaveFocus();
  expect(button).toHaveAttribute("aria-current", "true");
  expect(localStorage.getItem(SETTING)).toBe("pl");

  choose("English");
  expect(
    screen.getByRole("heading", { name: en.loginTitle }),
  ).toBeInTheDocument();
  expect(localStorage.getItem(SETTING)).toBe("en");
});

test("why a login through iam failed is said in the new language", async () => {
  window.history.replaceState(null, "", "/login?problem=no_role");
  serverAnswers(null);
  render(<App />);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    en.iamProblems.no_role ?? "",
  );
  choose("Polski");
  expect(screen.getByRole("alert")).toHaveTextContent(
    pl.iamProblems.no_role ?? "",
  );
});

test("the first page of all has the choice too", async () => {
  serverAnswers(null, true);
  render(<App />);
  await screen.findByRole("heading", { name: en.setupTitle });
  choose("Polski");
  expect(
    screen.getByRole("heading", { name: pl.setupTitle }),
  ).toBeInTheDocument();
});

test("the menu and the page inside it change together", async () => {
  window.history.replaceState(null, "", "/nothing/here");
  serverAnswers({ name: "Eve", role: "family" });
  render(<App />);
  await screen.findByRole("heading", { name: en.notFoundTitle });
  await screen.findByRole("link", { name: en.questionsLink(2) });
  choose("Polski");
  expect(
    screen.getByRole("heading", { name: pl.notFoundTitle }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("link", { name: pl.questionsLink(2) }),
  ).toBeInTheDocument();
  await waitFor(() => {
    expect(document.title).toBe(pl.pageTitle(pl.notFoundTitle));
  });
  expect(screen.queryByText(en.notFound)).not.toBeInTheDocument();
});

test("dates and countries follow the language", () => {
  const said = () => [
    describePhoto({ taken_at: "2023-07-01T13:05:00", kind: "photo" }),
    describePhoto({ taken_at: "2023-07-01T13:05:00", kind: "movie" }),
    dayName("2023-07-01"),
    countryName("DE"),
  ];
  expect(said()).toEqual([
    "Photo from July 1, 2023",
    "Movie from July 1, 2023",
    "July 1, 2023",
    "Germany",
  ]);
  showIn("pl");
  expect(language).toBe("pl");
  expect(text).toBe(pl);
  expect(said()).toEqual([
    "Zdjęcie z 1 lipca 2023",
    "Film z 1 lipca 2023",
    "1 lipca 2023",
    "Niemcy",
  ]);
});
