import { useCallback, useEffect, useRef, useState } from "react";
import {
  type AnswerKind,
  answerQuestion,
  getQuestions,
  type Question,
  type Questions,
  RequestFailed,
  undoAnswer,
  undoAnswers,
} from "../api";
import { text } from "../text/en";
import { useMessage, useUndone } from "./useMessage";

interface View extends Questions {
  state: "loading" | "ready" | "problem";
  /** Something is on its way to the server, so more questions may follow. */
  busy: boolean;
  /** What happened just before this question. */
  last: AnswerKind | { name: string } | "undone" | "closed" | null;
  canUndo: boolean;
  /** A new number each time another question is shown, even if the same one returns. */
  turn: number;
}

interface Given {
  question: Question;
  /** Known once the server has stored the answer. */
  undo?: (first?: number) => Promise<Questions>;
}

/** One thing to do on the server. `given` is the answer that it stores or undoes. */
interface Step {
  given?: Given;
  undoes?: boolean;
  send: (first?: number) => Promise<Questions>;
}

const nothingYet: View = {
  state: "loading",
  busy: true,
  open: 0,
  questions: [],
  last: null,
  canUndo: false,
  turn: 0,
};

const hasStatus = (error: unknown, status: number) =>
  error instanceof RequestFailed && error.status === status;

const isSameQuestion = (one?: Question, other?: Question) =>
  one?.face_id === other?.face_id && one?.person.id === other?.person.id;

/**
 * The questions, of which the first one is shown.
 *
 * An answer shows the next question at once, and goes to the server in the background, strictly one
 * after another. The server replies with the questions that are open then. Those count once nothing
 * else is on its way, because until then they do not know the newest answers.
 */
export function useQuestions(
  onLoggedOut: () => void,
  onCount: (open: number) => void,
) {
  const [view, setView] = useState(nothingYet);
  const newest = useRef(nothingYet); // two keys can come before React draws the page again
  const steps = useRef<Step[]>([]);
  const working = useRef(false);
  const given = useRef<Given[]>([]);
  const showMessage = useMessage();
  const undone = useUndone();

  const show = useCallback((change: Partial<View>) => {
    newest.current = {
      ...newest.current,
      ...change,
      canUndo: given.current.length > 0,
    };
    setView(newest.current);
  }, []);

  const work = useCallback(async () => {
    if (working.current) return;
    working.current = true;
    let found: Questions | undefined;
    for (let step = steps.current[0]; step; step = steps.current[0]) {
      try {
        found = await step.send(newest.current.questions[0]?.face_id);
        steps.current.shift();
      } catch (error) {
        found = undefined;
        const dropped = steps.current.splice(0);
        if (hasStatus(error, 401)) {
          onLoggedOut();
          break;
        }
        const failed = step.given;
        if (!failed) {
          show({ state: "problem", busy: false, questions: [] });
          break;
        }
        // Forgets the answers that were not stored, and remembers those that were not undone.
        for (const { given: one, undoes } of dropped.reverse()) {
          if (!one) continue;
          if (!undoes) given.current = given.current.filter((g) => g !== one);
          else if (one.undo) given.current.push(one);
        }
        showMessage(text.answersNotSaved);
        show({ state: "loading", questions: [], last: null });
        const face = failed.question.face_id;
        steps.current.push({ send: () => getQuestions(face) });
      }
    }
    working.current = false;
    if (!found) return;

    const { questions, turn } = newest.current;
    const isOther = !isSameQuestion(questions[0], found.questions[0]);
    const isClosed = questions.length > 0 && isOther;
    show({
      state: "ready",
      busy: false,
      open: found.open,
      questions: found.questions,
      turn: isOther ? turn + 1 : turn,
      ...(isClosed && { last: "closed" }),
    });
    onCount(found.open);
  }, [onCount, onLoggedOut, show, showMessage]);

  const add = useCallback(
    (step: Step) => {
      steps.current.push(step);
      void work();
    },
    [work],
  );

  const look = useCallback(() => {
    show({ state: "loading", busy: true });
    add({ send: getQuestions });
  }, [add, show]);
  useEffect(() => {
    // A promise, so that nothing changes while React is still drawing the page.
    void Promise.resolve().then(look);
  }, [look, undone]);

  /** The photo was deleted or two people were merged, for example. */
  function goOnWithout(gone: Given, first?: number) {
    given.current = given.current.filter((one) => one !== gone);
    showMessage(text.faceGone);
    return getQuestions(first);
  }

  /** Does nothing when the question of that turn has just been replaced by another one. */
  function answer(kind: AnswerKind, answeredTurn: number) {
    const { questions, open, turn } = newest.current;
    const [question, ...others] = questions;
    if (!question || turn !== answeredTurn) return;
    const one: Given = { question };
    given.current.push(one);
    show({
      busy: true,
      questions: others,
      open: Math.max(0, open - 1),
      last: kind,
      turn: turn + 1,
    });
    add({
      given: one,
      send: async (first) => {
        try {
          const stored = await answerQuestion(question, kind, first);
          one.undo = (next) => undoAnswer(stored.answer_id, next);
          return stored;
        } catch (error) {
          if (!hasStatus(error, 404)) throw error;
          return goOnWithout(one, first);
        }
      },
    });
  }

  /** Someone said who the face of this question really is. The server knows that already. */
  function named(question: Question, name: string, answers: number[]) {
    const { questions, open, turn } = newest.current;
    const undoIt = async (first?: number) => {
      await undoAnswers(answers);
      return getQuestions(first);
    };
    given.current.push({ question, undo: undoIt });
    show({
      busy: true,
      questions: questions.filter((one) => one.face_id !== question.face_id),
      open: Math.max(0, open - 1),
      last: { name },
      turn: isSameQuestion(questions[0], question) ? turn + 1 : turn,
    });
    add({ send: getQuestions });
  }

  function undo() {
    const { state, questions, open, turn } = newest.current;
    if (state !== "ready") return;
    const one = given.current.pop();
    if (!one) return;
    const { question } = one;
    show({
      busy: true,
      questions: [
        question,
        ...questions.filter((other) => other.face_id !== question.face_id),
      ],
      open: open + 1,
      last: "undone",
      turn: turn + 1,
    });
    add({
      given: one,
      undoes: true,
      send: async (first) => {
        // Its answer found nothing to be about, so there is nothing to undo.
        if (!one.undo) return getQuestions(first);
        try {
          return await one.undo(first);
        } catch (error) {
          if (!hasStatus(error, 404)) throw error;
          return goOnWithout(one, first);
        }
      },
    });
  }

  return { view, answer, named, undo, look };
}
