// A stub that shows the toolchain works end to end; the board's app frame replaces it.
import { createRoot } from "react-dom/client";

// The shell page carries the board's one #board-root: the client mounts into it, never beside it.
createRoot(document.getElementById("board-root")).render(<div>Board</div>);
