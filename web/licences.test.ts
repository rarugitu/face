// @vitest-environment node
import { expect, test } from "vitest";
import { mapLicence, withoutText } from "./licences";

test("names the packages without a licence text", () => {
  const list = [
    "# Licenses\n\nThe app bundles these:\n",
    "## empty - 1.0.0 (MIT)\n",
    "## good - 2.0.0 (MIT)\n\nMIT License\n\nCopyright someone\n",
    "## last - 3.0.0\n",
  ].join("\n");
  expect(withoutText(list)).toEqual(["empty - 1.0.0 (MIT)", "last - 3.0.0"]);
});

test("accepts a list in which every package has one", () => {
  expect(withoutText("# Licenses\n\n## good - 2.0.0\n\nMIT\n")).toEqual([]);
});

test("the map comes with its licence", () => {
  const list = `# Licenses\n${mapLicence()}`;
  expect(list).toContain("Natural Earth");
  expect(list).toContain("Copyright 2013-2019 Michael Bostock");
  expect(withoutText(list)).toEqual([]);
});
