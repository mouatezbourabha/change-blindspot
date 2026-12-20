// Next.js falls back to a WebAssembly compiler when its native one cannot run, for instance when
// Windows Smart App Control blocks it. It then downloads a package into its own folder, which fails
// on Windows. The same official package is a dependency of this project: put it where Next.js looks.
import { cpSync, existsSync, readFileSync } from "node:fs";

const version = (path) => JSON.parse(readFileSync(path, "utf8")).version;
const source = "node_modules/@next/swc-wasm-nodejs";
const target = "node_modules/next/wasm/@next/swc-wasm-nodejs";
if (version(`${source}/package.json`) !== version("node_modules/next/package.json")) {
  throw new Error("next and @next/swc-wasm-nodejs must have the same version.");
}
if (!existsSync(`${target}/package.json`) || version(`${target}/package.json`) !== version(`${source}/package.json`)) {
  cpSync(source, target, { recursive: true });
}
