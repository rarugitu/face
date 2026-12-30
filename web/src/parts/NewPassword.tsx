import { text } from "../text/en";
import { Field, FormProblem } from "./Form";

/** Asks twice, because a forgotten password cannot be recovered. */
export function NewPasswordFields(props: { label: string }) {
  const shared = {
    type: "password",
    autoComplete: "new-password",
    minLength: 10,
    maxLength: 200,
  } as const;
  return (
    <>
      <Field
        {...shared}
        name="password"
        label={props.label}
        hint={text.passwordHint}
      />
      <Field {...shared} name="repeated" label={text.repeatPassword} />
    </>
  );
}

export function readNewPassword(value: (field: string) => string): string {
  const password = value("password");
  if (password !== value("repeated"))
    throw new FormProblem(text.passwordsDiffer);
  return password;
}
