import assert from "node:assert/strict";
import { test } from "node:test";
import { tidy } from "./tidy.ts";

test("lists become bullets and markers stay", () => {
  assert.equal(
    tidy("Uses:\n\n* FastAPI [S2]\n- Postgres [S1]"),
    "Uses:\n\n• FastAPI [S2]\n• Postgres [S1]",
  );
});

test("bold marks, lone dashes and empty lines go", () => {
  assert.equal(tidy("**Answer** here [S1]\n\n\n\n-\n"), "Answer here [S1]");
});

test("dashes inside a line stay", () => {
  assert.equal(tidy("pages 1-2 and a - b"), "pages 1-2 and a - b");
});
