// The board client's entry: the layout and tokens every component reads, then App.
import { createRoot } from "react-dom/client";
import "./board.css";
import { App } from "./App.jsx";

// The shell page carries the board's one #board-root: the client mounts into it, never beside it.
createRoot(document.getElementById("board-root")).render(<App />);
