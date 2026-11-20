// What the task's agent asks leave for. A stub: the request's own words, as text.

export function PermissionCard({ task }) {
  return (
    <>
      <p>{task.request.wants}</p>
      <pre>{task.request.shown}</pre>
    </>
  );
}
