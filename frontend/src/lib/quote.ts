/**
 * Finds a quote in the text pieces of a PDF page, to mark it.
 *
 * pdf.js gives a page as pieces, which may end in the middle of a word or a sentence. The
 * comparison is close to the server's check (backend/app/core/text.py) and more forgiving:
 * spaces and hyphens are left out entirely, because the pieces do not say where they were.
 */

// Quote marks become one, since OCR confuses them; dashes are left out with the hyphens.
const SAME: Record<string, string> = {
  "‘": "'",
  "’": "'",
  "“": "'",
  "”": "'",
  '"': "'",
};
const LEFT_OUT = /[\s\-­–—]/u; // ­: soft hyphen
const ELLIPSIS = /\.\.\.|…/;

function canonical(char: string): string {
  if (LEFT_OUT.test(char)) return "";
  // Turkish first: "I".toLowerCase() would give "i" instead of "ı".
  if (char === "İ") return "i";
  if (char === "I") return "ı";
  return (SAME[char] ?? char).toLowerCase();
}

/** The indexes of the pieces that hold the quote, or null if it is not on the page. */
export function findQuote(pieces: string[], quote: string): number[] | null {
  const units: string[] = [];
  const owners: number[] = [];
  pieces.forEach((piece, index) => {
    for (const char of piece.normalize("NFC")) {
      for (const unit of canonical(char)) {
        units.push(unit);
        owners.push(index);
      }
    }
  });
  const page = units.join("");
  // "..." stands for left-out words: the parts must come in this order.
  const parts = quote
    .split(ELLIPSIS)
    .map((part) => Array.from(part.normalize("NFC"), canonical).join(""))
    .filter(Boolean);
  if (parts.length === 0) return null;

  const found = new Set<number>();
  let position = 0;
  for (const part of parts) {
    const start = page.indexOf(part, position);
    if (start < 0) return null;
    for (let index = start; index < start + part.length; index++) found.add(owners[index]);
    position = start + part.length;
  }
  return [...found].sort((a, b) => a - b);
}
