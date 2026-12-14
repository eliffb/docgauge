import { execFileSync } from "node:child_process";
import path from "node:path";

/** Waits for the web app and creates the development account. */
export default async function setup() {
  const deadline = Date.now() + 60_000;
  while (!(await fetch("http://127.0.0.1:13000/login").catch(() => null))?.ok) {
    if (Date.now() > deadline) throw new Error("The docgauge-e2e stack is not running");
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  const root = path.resolve(__dirname, "../..");
  const files = ["docker-compose.yml", "docker-compose.e2e.yml"].flatMap((file) => ["-f", file]);
  execFileSync(
    "docker",
    ["compose", ...files, "exec", "-T", "api", "python", "-m", "app.cli", "seed-dev"],
    { cwd: root },
  );
}
