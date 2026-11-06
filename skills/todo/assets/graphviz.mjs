import { readFileSync } from "node:fs";
import { Graphviz } from "@hpcc-js/wasm-graphviz";

const graphviz = await Graphviz.load();
const graphs = JSON.parse(readFileSync(0, "utf8"));
const rendered = Object.fromEntries(
  Object.entries(graphs).map(([name, { dot, engine }]) => [
    name,
    graphviz.layout(dot, "svg", engine),
  ]),
);
process.stdout.write(JSON.stringify(rendered));
