import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import { FakePeople } from "../test-people";
import { text } from "../text";

let server: FakePeople;
beforeEach(() => {
  server = new FakePeople();
  server.add(1, "Anna", 3);
  server.add(2, "Tom", 2);
  server.add(3, null, 2);
});

async function open(id: number, title: string) {
  window.history.replaceState(null, "", `/people/${String(id)}`);
  render(<App />);
  return screen.findByRole("heading", { level: 1, name: title });
}

const button = (name: string) => screen.getByRole("button", { name });
const dialog = () => within(screen.getByRole("dialog"));
const face = (number: number) =>
  screen.getByRole("checkbox", {
    name: new RegExp(`^${text.faceNumber(number)}\\b`),
  });

function typeName(name: string) {
  const input = dialog().getByLabelText(text.name);
  fireEvent.change(input, { target: { value: name } });
  return input;
}

function send(input: HTMLElement) {
  const form = input.closest("form");
  if (form) fireEvent.submit(form);
}

test("opens time travel for this person", async () => {
  await open(1, "Anna");
  expect(screen.getByRole("link", { name: text.timeTravel })).toHaveAttribute(
    "href",
    "/people/1/time",
  );
});

test("shows all faces, and says which ones are confirmed", async () => {
  server.faces.set(101, { person: 1, confirmed: true });
  expect(await open(1, "Anna")).toHaveFocus();
  expect(screen.getAllByRole("checkbox")).toHaveLength(3);
  expect(face(2)).toHaveAccessibleName(
    `${text.faceNumber(2)} ${text.confirmed}`,
  );
  expect(face(1)).toHaveAccessibleName(text.faceNumber(1));
});

test("goes through the faces a page at a time, and keeps the choice", async () => {
  server.add(4, "Ewa", 70);
  await open(4, "Ewa");
  fireEvent.click(face(1));
  fireEvent.click(button(text.olderFaces));
  await screen.findByText(text.photoPage(2, 2));
  await vi.waitFor(() => {
    expect(screen.getAllByRole("checkbox")).toHaveLength(10);
  });
  fireEvent.click(face(61));
  expect(screen.getByText(text.chosenFaces(2))).toBeInTheDocument();
  fireEvent.click(button(text.confirmFaces));
  await screen.findByText(text.facesConfirmed(2));
  expect(server.changes[0]?.body).toEqual({ faces: [469, 409] });
});

test("P3: takes wrong faces away", async () => {
  await open(1, "Anna");
  fireEvent.click(button(text.takeFacesAway("Anna")));
  expect(server.changes).toEqual([]); // nothing was chosen
  fireEvent.click(face(1));
  fireEvent.click(button(text.takeFacesAway("Anna")));
  await screen.findByText(text.facesTakenAway(1));
  expect(server.changes[0]).toEqual({
    method: "POST",
    address: "/api/people/1/faces/remove",
    body: { faces: [102] },
  });
  await vi.waitFor(() => {
    expect(screen.getAllByRole("checkbox")).toHaveLength(2);
  });
});

test("P3: moves faces to someone from the list", async () => {
  await open(1, "Anna");
  fireEvent.click(face(1));
  fireEvent.click(button(text.moveFaces));
  const input = typeName("to");
  fireEvent.keyDown(input, { key: "ArrowDown" });
  fireEvent.keyDown(input, { key: "Enter" });
  await screen.findByText(text.facesMoved(1, "Tom"));
  expect(server.facesOf(2)).toHaveLength(3);
});

test("P3: moves faces to someone new, or to another person with that name", async () => {
  await open(1, "Anna");
  fireEvent.click(face(1));
  fireEvent.click(button(text.moveFaces));
  send(typeName("Ewa"));
  await screen.findByText(text.facesMoved(1, "Ewa"));

  fireEvent.click(face(1));
  fireEvent.click(button(text.moveFaces));
  send(typeName("Tom"));
  await screen.findByRole("heading", { name: text.sameNameTitle("Tom") });
  fireEvent.click(dialog().getByRole("button", { name: text.samePerson }));
  await screen.findByText(text.facesMoved(1, "Tom"));
  expect(server.facesOf(2)).toHaveLength(3);
});

test("P3: undoes a move, also from another page", async () => {
  await open(1, "Anna");
  fireEvent.click(face(1));
  fireEvent.click(button(text.moveFaces));
  const input = typeName("to");
  fireEvent.keyDown(input, { key: "ArrowDown" });
  fireEvent.keyDown(input, { key: "Enter" });
  await screen.findByText(text.facesMoved(1, "Tom"));
  fireEvent.click(screen.getByRole("link", { name: text.people }));
  await screen.findByRole("heading", { level: 1, name: text.people });
  fireEvent.click(await screen.findByRole("link", { name: /^Tom/ }));
  await screen.findByRole("heading", { level: 1, name: "Tom" });
  await vi.waitFor(() => {
    expect(screen.getAllByRole("checkbox")).toHaveLength(3);
  });

  server.refuse = 500;
  fireEvent.click(button(text.undo));
  await screen.findByText(text.serverProblem);
  fireEvent.click(button(text.undo)); // still there to try again
  expect(await screen.findByText(text.undone)).toHaveFocus();
  expect(screen.queryByRole("button", { name: text.undo })).toBeNull();
  await vi.waitFor(() => {
    expect(screen.getAllByRole("checkbox")).toHaveLength(2);
  });
  expect(server.facesOf(1)).toHaveLength(3);
});

test("undoes taking faces away and confirming them", async () => {
  await open(1, "Anna");
  fireEvent.click(face(1));
  fireEvent.click(button(text.takeFacesAway("Anna")));
  await screen.findByText(text.facesTakenAway(1));
  fireEvent.click(button(text.undo));
  await screen.findByText(text.undone);
  expect(server.facesOf(1)).toHaveLength(3);

  fireEvent.click(face(1));
  fireEvent.click(button(text.confirmFaces));
  await screen.findByText(text.facesConfirmed(1));
  server.refuse = 404;
  fireEvent.click(button(text.undo));
  await screen.findByText(text.cannotUndo);
  expect(screen.queryByRole("button", { name: text.undo })).toBeNull();
});

const mainPicture = () => screen.getByRole("img", { name: text.mainPicture });

test("P9: a face becomes the main picture, everywhere", async () => {
  await open(1, "Anna");
  screen.getByText(text.mainPictureAutomatic);
  expect(mainPicture()).toHaveAttribute("src", "/api/faces/100/picture");
  expect(face(3)).toHaveAccessibleName(
    `${text.faceNumber(3)} ${text.isMainPicture}`,
  );
  fireEvent.click(face(1));
  button(text.useAsMainPicture).focus();
  fireEvent.click(button(text.useAsMainPicture));
  await screen.findByText(text.mainPictureChanged);
  expect(server.changes).toEqual([
    { method: "PUT", address: "/api/people/1/picture", body: { face: 102 } },
  ]);
  await screen.findByText(text.mainPictureChosen);
  expect(mainPicture()).toHaveAttribute("src", "/api/faces/102/picture");
  expect(face(1)).toHaveAccessibleName(
    `${text.faceNumber(1)} ${text.confirmed} ${text.isMainPicture}`,
  );
  expect(face(3)).toHaveAccessibleName(text.faceNumber(3));
  expect(face(1)).not.toBeChecked();
  expect(button(text.useAsMainPicture)).toHaveFocus();

  fireEvent.click(screen.getByRole("link", { name: text.people }));
  const anna = await screen.findByRole("link", { name: /^Anna/ });
  expect(anna.querySelector("img")).toHaveAttribute(
    "src",
    "/api/faces/102/picture",
  );
});

test("P9: goes back to the automatic main picture, and keeps the focus", async () => {
  server.pictures.set(1, 101);
  Object.assign(server.find(1) ?? {}, { face_id: 101, face_chosen: true });
  await open(1, "Anna");
  screen.getByText(text.mainPictureChosen);
  const back = button(text.pickAutomatically);
  back.focus();
  fireEvent.click(back);
  await screen.findByText(text.mainPictureAutomatic);
  expect(mainPicture()).toHaveAttribute("src", "/api/faces/100/picture");
  expect(button(text.pickAutomatically)).toHaveFocus();
  await vi.waitFor(() => {
    expect(back).toHaveAttribute("aria-disabled", "true");
  });
  fireEvent.click(back);
  expect(server.changes).toEqual([
    { method: "DELETE", address: "/api/people/1/picture", body: {} },
  ]);
});

test("P9: only one face can be the main picture", async () => {
  await open(1, "Anna");
  const use = button(text.useAsMainPicture);
  expect(use).toHaveAttribute("aria-disabled", "true");
  fireEvent.click(use);
  fireEvent.click(face(1));
  expect(use).toHaveAttribute("aria-disabled", "false");
  fireEvent.click(face(2));
  expect(use).toHaveAttribute("aria-disabled", "true");
  fireEvent.click(use);
  expect(server.changes).toEqual([]);
});

test("P9: says so when the face has gone to someone else", async () => {
  await open(1, "Anna");
  fireEvent.click(face(1));
  server.refuse = 404;
  fireEvent.click(button(text.useAsMainPicture));
  await screen.findByText(text.changedMeanwhile);
  screen.getByText(text.mainPictureAutomatic);
});

test("P7: renames a person, and offers to merge when the name is taken", async () => {
  await open(1, "Anna");
  fireEvent.click(button(text.rename));
  expect(dialog().getByLabelText(text.name)).toHaveValue("Anna");
  send(typeName("Ania"));
  expect(
    await screen.findByRole("heading", { level: 1, name: "Ania" }),
  ).toHaveFocus();

  fireEvent.click(button(text.rename));
  send(typeName("Tom"));
  await screen.findByRole("heading", { name: text.sameNameTitle("Tom") });
  fireEvent.click(dialog().getByRole("button", { name: text.samePerson }));
  await screen.findByRole("heading", { level: 1, name: "Tom" });
  expect(window.location.pathname).toBe("/people/2");
  expect(server.facesOf(2)).toHaveLength(5);
});

test("P2: merges with someone, after asking", async () => {
  await open(1, "Anna");
  fireEvent.click(button(text.merge));
  send(typeName("Nobody"));
  expect(dialog().getByRole("alert")).toHaveTextContent(
    text.nobodyWithThatName,
  );
  send(typeName("tom"));
  await screen.findByRole("heading", { name: text.mergeSure("Anna", "Tom") });
  expect(server.changes).toEqual([]);
  fireEvent.click(dialog().getByRole("button", { name: text.samePerson }));
  await screen.findByText(text.merged("Anna"));
  expect(server.changes[0]).toEqual({
    method: "POST",
    address: "/api/people/1/merge",
    body: { others: [2] },
  });
  await vi.waitFor(() => {
    expect(screen.getAllByRole("checkbox")).toHaveLength(5);
  });
});

test("P7: deletes a person after explaining that the photos stay", async () => {
  await open(1, "Anna");
  fireEvent.click(button(text.deletePerson));
  dialog().getByText(text.deletePersonExplanation("Anna"));
  fireEvent.click(dialog().getByRole("button", { name: text.deletePerson }));
  await screen.findByRole("heading", { level: 1, name: text.people });
  expect(screen.getByText(text.personDeleted("Anna"))).toBeInTheDocument();
  expect(server.find(1)).toBeUndefined();
});

test("U7: a family member can merge a person, but not delete them", async () => {
  server.role = "family";
  await open(1, "Anna");
  expect(button(text.merge)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: text.deletePerson })).toBeNull();
});

test("P8: hides a person and shows them again without asking", async () => {
  await open(1, "Anna");
  fireEvent.click(button(text.hide));
  await screen.findByRole("button", { name: text.showAgain });
  expect(server.find(1)?.hidden).toBe(true);
  fireEvent.click(button(text.showAgain));
  await screen.findByRole("button", { name: text.hide });
  expect(server.find(1)?.hidden).toBe(false);
});

test("P1: names a group on its own page", async () => {
  await open(3, text.groupWithoutName);
  expect(
    screen.queryByRole("button", { name: text.deletePerson }),
  ).not.toBeInTheDocument();
  const input = screen.getByLabelText(text.whoIsThis);
  fireEvent.change(input, { target: { value: "Ewa" } });
  send(input);
  await screen.findByRole("heading", { level: 1, name: "Ewa" });
  expect(server.find(3)?.name).toBe("Ewa");
});

test("says why a group cannot lose all its faces", async () => {
  await open(3, text.groupWithoutName);
  fireEvent.click(button(text.chooseAllFaces));
  server.refuse = 409;
  fireEvent.click(button(text.takeOutOfGroup));
  await screen.findByText(text.groupCannotBeEmpty);
  expect(screen.getByText(text.chosenFaces(2))).toBeInTheDocument();
});

test("says so when the person has disappeared", async () => {
  await open(1, "Anna");
  server.people = [];
  fireEvent.click(button(text.hide));
  expect(
    await screen.findByRole("heading", { level: 1, name: text.personGone }),
  ).toHaveFocus();
  screen.getByRole("link", { name: text.toPeople });
});

test("an address without a person", async () => {
  await open(99, text.personGone);
  act(() => {
    window.history.pushState(null, "", "/people/anna");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  await screen.findByRole("heading", { level: 1, name: text.notFoundTitle });
});

test.each([
  [1, "Anna"],
  [3, text.groupWithoutName],
])(
  "U10: visitors see person %i, but have nothing to change",
  async (id, name) => {
    server.isVisitor = true;
    await open(id, name);
    await screen.findByRole("link", { name: text.photoOfFace(1) });
    screen.getByRole("img", { name: text.faceNumber(1) });
    const main = within(screen.getByRole("main"));
    for (const role of ["button", "combobox", "checkbox"])
      expect(main.queryAllByRole(role)).toEqual([]);
  },
);
test("M7: a face from a movie says its time, and leads to that moment", async () => {
  const moment = {
    ...{ seen_from_ms: 12_400, seen_at_ms: 13_000, seen_to_ms: 15_000 },
  };
  server.moments.set(101, moment);
  await open(1, "Anna");
  const ofMovie = screen.getByRole("link", {
    name: "Movie, from 0:12, with face 2",
  });
  expect(ofMovie).toHaveTextContent("Movie, from 0:12");
  expect(ofMovie).toHaveAttribute("href", "/photos/101?at=12400&face=101");
  expect(
    screen.getByRole("link", { name: text.photoOfFace(1) }),
  ).toHaveAttribute("href", "/photos/102");
});
