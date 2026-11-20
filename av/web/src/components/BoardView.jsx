// The Board view. A stub: one card for each task the filter leaves, in board order.
import { Card } from "./Card.jsx";

export function BoardView({ tasks, dispatch }) {
  return tasks.map((task) => <Card key={task.uid} task={task} dispatch={dispatch} />);
}
