/** The line a failed turn shows when the server answered: its status, and the id its 500 carried. */
export function failedLine(status, ref, kept) {
  const named = ref ? ` (ref ${ref})` : "";
  return `the server answered ${status}${named}. ${kept}; send again.`;
}
