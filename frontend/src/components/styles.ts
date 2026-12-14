const base =
  "inline-flex items-center justify-center rounded-md px-3 py-1.5 text-sm font-medium " +
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent " +
  "disabled:cursor-not-allowed disabled:opacity-50";

export const button = {
  primary: `${base} bg-accent text-on-accent hover:opacity-90`,
  secondary: `${base} border border-line hover:bg-subtle`,
};

export const input =
  "rounded-md border border-line bg-background px-3 py-2 text-base " +
  "focus-visible:outline-2 focus-visible:outline-accent";
