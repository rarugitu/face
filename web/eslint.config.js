import js from "@eslint/js";
import jsxA11y from "eslint-plugin-jsx-a11y";
import reactHooks from "eslint-plugin-react-hooks";
import { defineConfig, globalIgnores } from "eslint/config";
import tseslint from "typescript-eslint";

const letters = String.raw`/\p{L}/u`;
const shownAttribute =
  "JSXAttribute[name.name=/^(alt|title|label|hint|button|placeholder|aria-label|aria-description)$/]";
const places = [
  "JSXExpressionContainer",
  "JSXExpressionContainer > ConditionalExpression",
  "JSXExpressionContainer > LogicalExpression",
].flatMap((place) => [
  `:matches(JSXElement, JSXFragment) > ${place}`,
  `${shownAttribute} > ${place}`,
]);

/** All text people see belongs in src/text, so that it can be translated. */
export const noTextInComponents = defineConfig({
  files: ["src/**/*.tsx"],
  ignores: ["**/*.test.tsx"],
  languageOptions: { parser: tseslint.parser },
  rules: {
    "no-restricted-syntax": [
      "error",
      ...[
        `JSXText[value=${letters}]`,
        `${shownAttribute} > Literal[value=${letters}]`,
        ...places.flatMap((place) => [
          `${place} > Literal[value=${letters}]`,
          `${place} > TemplateLiteral:has(TemplateElement[value.raw=${letters}])`,
        ]),
      ].map((selector) => ({
        selector,
        message: "Put text that people see in src/text/, in every language.",
      })),
    ],
  },
});

export default defineConfig(
  globalIgnores(["dist", "test-results", "playwright-report"]),
  js.configs.recommended,
  {
    files: ["**/*.{ts,tsx}"],
    extends: [
      tseslint.configs.strictTypeChecked,
      reactHooks.configs.flat.recommended,
      jsxA11y.flatConfigs.strict,
    ],
    languageOptions: { parserOptions: { projectService: true } },
  },
  noTextInComponents,
  {
    files: ["journeys/**"],
    ignores: ["journeys/offline.ts"],
    rules: {
      "no-restricted-imports": [
        "error",
        {
          name: "@playwright/test",
          importNames: ["test"],
          message:
            'Import it from "./offline", which notices requests to outside the app.',
        },
      ],
    },
  },
);
