// pdf.js loads these at runtime: font data for PDFs without embedded fonts, and decoders for
// the image formats that scanners use (JBIG2, JPEG 2000).
import { cpSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";

const source = dirname(createRequire(import.meta.url).resolve("pdfjs-dist/package.json"));
for (const folder of ["cmaps", "iccs", "standard_fonts", "wasm"]) {
  cpSync(join(source, folder), join("public", "pdfjs", folder), { recursive: true });
}
