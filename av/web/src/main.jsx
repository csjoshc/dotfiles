// The board client's entry: the board's layout, then App. The tokens every component reads are the shell's.
import { createRoot } from "react-dom/client";
import "./board.css";
import { App } from "./App.jsx";

// The shell page carries the board's one #board-root: the client mounts into it, never beside it.
createRoot(document.getElementById("board-root")).render(<App />);
