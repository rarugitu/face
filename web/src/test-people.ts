import { vi } from "vitest";
import type { Moment, Person } from "./api";

type Body = Record<string, unknown>;

const NO_MOMENT: Moment = {
  ...{ seen_from_ms: null, seen_at_ms: null, seen_to_ms: null },
};

/**
 * A small server for the tests of the people pages. It does what the real one does with names,
 * merging, hiding and faces, and remembers every change it was asked for.
 */
export class FakePeople {
  people: Person[] = [];
  /** The person and whether it is confirmed, for each face. */
  faces = new Map<number, { person: number; confirmed: boolean }>();
  /** When a face can be seen, if it is in a movie. */
  moments = new Map<number, Moment>();
  /** The main picture that was chosen for a person. */
  pictures = new Map<number, number>();
  /** What each answer changed: a face, and what it was before. */
  answers: [number, { person: number; confirmed: boolean } | undefined][] = [];
  changes: { method: string; address: string; body: Body }[] = [];
  /** Refuses the next change with this status. 0 means that there is no connection. */
  refuse: number | null = null;
  waiting = 0;
  photos = 10;
  role: "owner" | "family" = "owner";
  /** Nobody is logged in, and the owner lets everyone look. */
  isVisitor = false;
  private nextId = 1000;

  constructor() {
    window.history.replaceState(null, "", "/people");
    vi.stubGlobal(
      "fetch",
      vi.fn((address: string, options?: RequestInit) =>
        Promise.resolve().then(() => this.answer(address, options)),
      ),
    );
  }

  /** Adds someone with faces that have the numbers `id * 100`, `id * 100 + 1` and so on. */
  add(id: number, name: string | null, faces = 2, hidden = false): Person {
    const face_id = faces > 0 ? id * 100 : null;
    const person = {
      ...{ id, name, hidden, faces, photos: faces, movies: 0 },
      ...{ face_id, face_chosen: false },
    };
    this.people.push(person);
    for (let face = 0; face < faces; face++)
      this.faces.set(id * 100 + face, { person: id, confirmed: false });
    return person;
  }

  find(id: number) {
    return this.people.find((person) => person.id === id);
  }

  facesOf(id: number) {
    return [...this.faces].filter(([, face]) => face.person === id);
  }

  private count() {
    for (const person of this.people) {
      const faces = this.facesOf(person.id);
      person.faces = person.photos = faces.length;
      const chosen = this.pictures.get(person.id);
      person.face_chosen = faces.some(([face]) => face === chosen);
      person.face_id = person.face_chosen
        ? (chosen ?? null)
        : (faces[0]?.[0] ?? null);
    }
  }

  private list(show: string | null) {
    const people = this.people.filter((person) =>
      show === "hidden"
        ? person.hidden
        : !person.hidden && (person.name !== null) === (show === "named"),
    );
    if (show === "unnamed")
      return people
        .filter((person) => person.faces > 0)
        .sort((one, other) => other.faces - one.faces || one.id - other.id);
    return people.sort((one, other) =>
      (one.name ?? "").localeCompare(other.name ?? ""),
    );
  }

  private taken(body: Body, id?: number) {
    if (body.same_name || body.name === undefined) return undefined;
    const name = (body.name as string).toLowerCase();
    const people = this.people.filter(
      (person) => person.name?.toLowerCase() === name && person.id !== id,
    );
    if (people.length === 0) return undefined;
    return Response.json(
      { detail: { reason: "name taken", people } },
      { status: 409 },
    );
  }

  private answer(address: string, options?: RequestInit): Response {
    const url = new URL(address, "http://face.test");
    const method = options?.method ?? "GET";
    const [, api, kind, id, action, more] = url.pathname.split("/");
    if (api === "api" && kind === "session")
      return Response.json({
        needs_setup: false,
        account: this.isVisitor ? null : { name: "Owner", role: this.role },
        iam: null,
        visitors_may_look: this.isVisitor,
      });
    if (kind === "questions") return Response.json({ open: 0, questions: [] });
    if (kind === "scan")
      return Response.json({
        total: this.photos,
        done: this.photos - this.waiting,
        waiting: this.waiting,
        skipped: 0,
        checking: false,
        comparing: false,
        problem: null,
        photos: this.photos - this.waiting,
        faces: this.faces.size,
      });
    if (kind === "faces" && id === "undo") {
      const body = JSON.parse(options?.body as string) as { answers: number[] };
      this.changes.push({ method, address: url.pathname, body });
      const refuse = this.refuse;
      this.refuse = null;
      if (refuse) return new Response(null, { status: refuse });
      for (const number of body.answers) {
        const [face, before] = this.answers[number] ?? [0, undefined];
        if (before) this.faces.set(face, before);
      }
      this.count();
      return new Response(null, { status: 204 });
    }
    if (kind === "faces") {
      const face = this.faces.get(Number(id));
      if (!face) return new Response(null, { status: 404 });
      const { id: person, name } = this.find(face.person) ?? { id: 0 };
      return Response.json({
        ...{ id: Number(id), photo_id: Number(id), confirmed: face.confirmed },
        person: person ? { id: person, name } : null,
      });
    }
    if (kind !== "people") return new Response(null, { status: 500 });

    const body = JSON.parse(
      typeof options?.body === "string" ? options.body : "{}",
    ) as Body;
    if (method !== "GET") {
      this.changes.push({ method, address: url.pathname, body });
      const refuse = this.refuse;
      this.refuse = null;
      if (refuse === 0) throw new TypeError("Failed to fetch");
      if (refuse) return new Response(null, { status: refuse });
    }
    if (!id && method === "GET") {
      const people = this.list(url.searchParams.get("show"));
      const offset = Number(url.searchParams.get("offset"));
      const limit = Number(url.searchParams.get("limit"));
      return Response.json({
        total: people.length,
        people: people.slice(offset, offset + limit),
      });
    }
    if (!id) {
      const refused = this.taken(body);
      if (refused) return refused;
      const person = this.add(this.nextId++, body.name as string, 0);
      return this.move(body.faces as number[], person);
    }
    if (id === "hide") {
      for (const one of body.people as number[]) {
        const person = this.find(one);
        if (person) person.hidden = body.hidden as boolean;
      }
      return new Response(null, { status: 204 });
    }
    const person = this.find(Number(id));
    if (!person) return new Response(null, { status: 404 });
    if (method === "DELETE" && !action) {
      this.remove(person);
      return new Response(null, { status: 204 });
    }
    if (action === "name") {
      const refused = this.taken(body, person.id);
      if (refused) return refused;
      person.name = body.name as string;
    }
    if (action === "picture") {
      if (method === "DELETE") this.pictures.delete(person.id);
      else {
        this.pictures.set(person.id, body.face as number);
        return this.move([body.face as number], person);
      }
      this.count();
      return Response.json(person);
    }
    if (action === "merge") {
      for (const other of body.others as number[]) {
        for (const [, face] of this.facesOf(other)) face.person = person.id;
        const gone = this.find(other);
        if (gone) this.remove(gone);
      }
      this.count();
    }
    if (action === "faces" && method === "GET") {
      const before = Number(url.searchParams.get("before") ?? Infinity);
      const faces = this.facesOf(person.id)
        .filter(([face]) => face < before)
        .sort(([one], [other]) => other - one);
      return Response.json({
        faces: faces.slice(0, 60).map(([face, { confirmed }]) => ({
          id: face,
          photo_id: face,
          ...(this.moments.get(face) ?? NO_MOMENT),
          confirmed,
        })),
        has_older: faces.length > 60,
      });
    }
    if (action === "faces" && more === "remove") {
      const answers = this.remember(body.faces as number[]);
      for (const face of body.faces as number[]) this.faces.delete(face);
      this.count();
      return Response.json({ ...person, answers });
    } else if (action === "faces") {
      return this.move(body.faces as number[], person);
    }
    return Response.json(person);
  }

  /** Gives the numbers of the answers. */
  private remember(faces: number[]) {
    return faces.map(
      (face) => this.answers.push([face, this.faces.get(face)]) - 1,
    );
  }

  private move(faces: number[], person: Person) {
    const answers = this.remember(faces);
    for (const face of faces)
      this.faces.set(face, { person: person.id, confirmed: true });
    this.count();
    return Response.json({ ...person, answers });
  }

  private remove(person: Person) {
    this.people = this.people.filter((one) => one !== person);
  }
}
