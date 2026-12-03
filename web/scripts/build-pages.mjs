import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const webDir = path.resolve(import.meta.dirname, "..");
const repoRoot = path.resolve(webDir, "..");
const outDir = path.join(webDir, "out");
const docsDir = path.join(repoRoot, "docs");
const nextBin = path.join(webDir, "node_modules", "next", "dist", "bin", "next");

const basePath = process.env.NEXT_PUBLIC_BASE_PATH ?? "/bio-alpha-terminal";

console.log(`Building Next.js static export with NEXT_PUBLIC_BASE_PATH=${basePath}...`);
execFileSync(process.execPath, [nextBin, "build"], {
  cwd: webDir,
  stdio: "inherit",
  env: { ...process.env, NEXT_PUBLIC_BASE_PATH: basePath },
});

if (fs.existsSync(docsDir)) {
  fs.rmSync(docsDir, { recursive: true, force: true });
}
fs.cpSync(outDir, docsDir, { recursive: true });
fs.writeFileSync(path.join(docsDir, ".nojekyll"), "", "utf8");
console.log(`Exported static GitHub Pages bundle -> ${docsDir}`);
