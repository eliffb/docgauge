import assert from "node:assert/strict";
import { test } from "node:test";
import { findQuote } from "./quote.ts";

test("a quote across pieces marks every piece it touches", () => {
  const pieces = [
    "Kanunun amacı kişisel",
    " verileri korumaktır. Kurul",
    " dokuz üyeden",
    " oluşur.",
  ];

  assert.deepEqual(findQuote(pieces, "Kurul dokuz üyeden oluşur"), [1, 2, 3]);
});

test("line breaks, hyphens, case and quote marks do not matter", () => {
  const pieces = ["Veri sorumlusu gerek-", "li önlemleri “derhal”", "ALIR."];

  assert.deepEqual(findQuote(pieces, 'gerekli önlemleri "derhal" alır'), [0, 1, 2]);
});

test("Turkish dotted and dotless I are told apart", () => {
  assert.deepEqual(findQuote(["İSTANBUL'DA IŞIK"], "istanbul'da ışık"), [0]);
  assert.equal(findQuote(["ISTANBUL"], "istanbul"), null);
});

test("an ellipsis stands for left-out words, in order", () => {
  const pieces = ["Kurul dokuz üyeden oluşur.", "Üyeler dört yıl için seçilir."];

  assert.deepEqual(findQuote(pieces, "Kurul dokuz ... dört yıl"), [0, 1]);
  assert.equal(findQuote(pieces, "dört yıl ... Kurul dokuz"), null);
});

test("a quote that is not on the page is not marked", () => {
  assert.equal(findQuote(["Kurul dokuz üyeden oluşur."], "Kurul yedi üyeden oluşur"), null);
  assert.equal(findQuote(["Kurul"], "..."), null);
  assert.equal(findQuote([], "Kurul"), null);
});

test("letters written in two parts match the one-part form", () => {
  const decomposed = "şart"; // "ş" as s and a cedilla
  assert.deepEqual(findQuote([decomposed], "şart"), [0]);
});
