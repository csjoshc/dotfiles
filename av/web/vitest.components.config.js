// How av/web/test-components.sh runs the client's component tests (a riddle note's page, the board):
// each src/**/*.test.jsx draws one view in a DOM that node holds, with no server and no browser.
// The checkout holds no node_modules, so every package comes from the runtime `dt up av-runtime`
// installs: the script names it in AV_WEB_RUNTIME, and this file is loaded as it is (--configLoader native).
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const web = dirname(fileURLToPath(import.meta.url));
const runtime = process.env.AV_WEB_RUNTIME;
if (!runtime) throw new Error("AV_WEB_RUNTIME is not set: run this config through av/web/test-components.sh");

// A static import is resolved from this file's folder, which has no packages.
const fromRuntime = createRequire(join(runtime, "package.json"));
const { default: react } = await import(pathToFileURL(fromRuntime.resolve("@vitejs/plugin-react")).href);

// A package named by a file of the checkout is looked for as if that file stood in the runtime.
// What a package itself imports is found beside it, as ever.
const packages = {
  name: "av-runtime-packages",
  enforce: "pre",
  resolveId(source, importer, options) {
    if (!importer || /^[./\0]|^node:/.test(source) || importer.includes("/node_modules/")) return null;
    return this.resolve(source, join(runtime, "index.js"), { ...options, skipSelf: true });
  },
};

export default {
  // av, so the views in web/ and the pure modules in client/ are both inside it and both measured.
  root: dirname(web),
  // Nothing is written into the checkout. No cache is kept at all (below), so this folder is never
  // made: it is named so that the default, a node_modules in the root, is not.
  cacheDir: join(tmpdir(), "av-web-vitest"),
  envDir: false,
  plugins: [react(), packages],
  // Vite refuses to read any path under a .git by default, and that is where test-impact keeps the
  // clone it runs a unit in. Nothing is denied: no server listens in a test run.
  server: { fs: { deny: [] } },
  test: {
    // av/web/test-components.sh names AV_WEB_INCLUDE when it is handed one file, so a single-file
    // run does not crawl web/src (and record every directory in it as that unit's input).
    include: process.env.AV_WEB_INCLUDE ? [process.env.AV_WEB_INCLUDE] : ["web/src/**/*.test.{js,jsx}"],
    environment: "happy-dom",
    globals: true,
    setupFiles: [join(web, "src/riddle/test-setup.js")],
    cache: false,
    fsModuleCache: false,
    // A spy on the page (`vi.spyOn`) or a global a test stood in for is put back before the next test.
    restoreMocks: true,
    unstubGlobals: true,
    coverage: {
      provider: "v8",
      // Every file of the page, run or not, so a view no test draws shows as 0. Not the entry: it
      // draws the whole page as it is imported, which the browser tests do.
      include: ["web/src/riddle/**/*.{js,jsx}", "client/riddle/**/*.js"],
      exclude: ["**/*.test.jsx", "web/src/riddle/main.jsx", "web/src/riddle/testing.jsx", "web/src/riddle/test-setup.js"],
      // Vitest can clean this directory: the script never points it at the caller's files.
      reportsDirectory: process.env.AV_WEB_COVERAGE,
      // The table of every file is written beside the numbers; the screen gets the totals.
      reporter: [["text", { file: "coverage.txt" }], "json-summary", "json", "text-summary"],
      reportOnFailure: true,
    },
  },
};
