import { type ReactNode, useState } from "react";
import {
  type ChangedPerson,
  moveFaces,
  newPerson,
  peopleWithThatName,
  type Person,
} from "../api";
import { text } from "../text/en";
import { SamePerson, type SamePersonQuestion } from "./SamePerson";
import type { useChange } from "./useChange";

/**
 * Gives two functions that say who some faces are: someone we know, or a name. If someone has that
 * name already, it asks first. Show `question` on the page for that.
 */
export function useGiveFaces(
  change: ReturnType<typeof useChange>["change"],
  onGiven: (person: ChangedPerson, faces: number[]) => void,
  /** The person that the software asked about. */
  insteadOf?: number,
) {
  const [asked, setAsked] = useState<SamePersonQuestion>();

  function giveTo(person: Pick<Person, "id">, faces: number[]) {
    void change(async () => {
      onGiven(await moveFaces(person.id, faces, insteadOf), faces);
      return undefined;
    });
  }

  function giveToName(name: string, faces: number[], sameName = false) {
    void change(async () => {
      try {
        onGiven(await newPerson(faces, name, { sameName, insteadOf }), faces);
      } catch (error) {
        const people = peopleWithThatName(error);
        if (!people) throw error;
        setAsked({
          title: text.sameNameTitle(name),
          explanation: text.sameNameExplanation(name),
          face: faces[0] ?? null,
          people,
          onSame: (person) => {
            giveTo(person, faces);
          },
          other: {
            button: text.otherPerson(name),
            onChoose: () => {
              giveToName(name, faces, true);
            },
          },
        });
      }
      return undefined;
    });
  }

  const question: ReactNode = asked && (
    <SamePerson
      question={asked}
      onClose={() => {
        setAsked(undefined);
      }}
    />
  );
  return { giveTo, giveToName, question };
}
