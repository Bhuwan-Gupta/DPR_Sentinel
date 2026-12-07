import { cpSync, existsSync, mkdirSync, readFileSync } from "node:fs";

const distribution = new URL("./node_modules/pdfjs-dist/", import.meta.url);
const { version } = JSON.parse(readFileSync(new URL("package.json", distribution), "utf8"));
const destination = new URL(`./public/pdfjs/${version}/`, import.meta.url);

if (!existsSync(new URL(".complete", destination))) {
  mkdirSync(destination, { recursive: true });
  for (const asset of ["cmaps", "iccs", "standard_fonts", "wasm"]) {
    cpSync(new URL(asset, distribution), new URL(asset, destination), { recursive: true });
  }
  mkdirSync(new URL(".complete", destination));
}
