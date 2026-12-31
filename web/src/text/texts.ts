import type { en } from "./en";

type Translated<T> = T extends string
  ? string
  : T extends (...given: infer Given) => infer Result
    ? (...given: Given) => Result extends string ? string : Result
    : T extends Partial<Record<string, string>>
      ? T
      : { [Key in keyof T]: Translated<T[Key]> };

/** What every language has to say. English decides what there is. */
export type Texts = Translated<typeof en>;

type Sentence = (...given: never[]) => unknown;
type CountOf<T extends Sentence> = Parameters<T>["length"];

/**
 * The names of texts that leave out a parameter which the English one has. TypeScript allows that
 * elsewhere, but here it would hide a name or a number from the reader.
 */
export type Incomplete<Given, Wanted = typeof en> = {
  [Key in keyof Given & keyof Wanted]: Given[Key] extends Sentence
    ? Wanted[Key] extends Sentence
      ? CountOf<Given[Key]> extends CountOf<Wanted[Key]>
        ? never
        : Key
      : Key
    : Given[Key] extends string
      ? never
      : Incomplete<Given[Key], Wanted[Key]>;
}[keyof Given & keyof Wanted];

/** An error that names whatever is given. */
export type Nothing<Given extends never> = Given;
