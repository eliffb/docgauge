/**
 * Models write a little Markdown. Lists become bullets, bold marks and lone dashes go, and long
 * runs of empty lines get shorter. Source markers such as [S1] stay where they are.
 */
export function tidy(text: string) {
  return text
    .replace(/\*\*(.+?)\*\*/g, "$1")
    .replace(/^[ \t]*[*-][ \t]+/gm, "• ")
    .replace(/^[ \t]*-+[ \t]*$/gm, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}
