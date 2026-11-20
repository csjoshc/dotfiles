// What the server refused. A stub: each refusal the store holds, in the server's words.

export function Toasts({ state }) {
  return (
    <ul id="toasts">
      {state.refusals.map((refusal, at) => (
        <li key={at}>{refusal.said}</li>
      ))}
    </ul>
  );
}
