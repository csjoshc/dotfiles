// A stub that shows the toolchain works end to end; the board's app frame replaces it.
import { createRoot } from "react-dom/client";

createRoot(document.body.appendChild(document.createElement("div"))).render(<div id="board-root">Board</div>);
