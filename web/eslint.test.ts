// @vitest-environment node
import { ESLint } from "eslint";
import { expect, test } from "vitest";

const eslint = new ESLint({
  overrideConfigFile: true,
  overrideConfig: (await import("./eslint.config.js")).noTextInComponents,
});

async function problems(jsx: string) {
  const code = `export const Part = () => ${jsx};`;
  const [result] = await eslint.lintText(code, { filePath: "src/Part.tsx" });
  return result.messages.map((problem) => problem.ruleId);
}

test.each([
  "<p>Hello</p>",
  '<p>{"Hello"}</p>',
  "<p>{`Hello ${name}`}</p>",
  '<p>{busy ? "Wait" : null}</p>',
  '<p>{busy && "Wait"}</p>',
  '<img alt="Anna" />',
  '<button aria-label={"Close"} />',
  '<Page title="Photos" />',
])("refuses text in %s", async (jsx) => {
  expect(await problems(jsx)).toContain("no-restricted-syntax");
});

test.each([
  "<p>{text.hello}</p>",
  '<p className="quiet">{busy && <b className="x">{text.wait}</b>}</p>',
  '<img alt="" />',
  "<p>{first} · {second}</p>",
])("allows %s", async (jsx) => {
  expect(await problems(jsx)).toEqual([]);
});
