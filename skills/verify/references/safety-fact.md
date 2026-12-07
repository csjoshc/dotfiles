# The one safety fact

Most changes are safe because of a single fact, such as "this call only drops entries already marked dead".
Name that fact, then rank its proof and say where it stopped:

1. Asserted.
2. A real `file:line`, or the dependency's own source.
3. The failure walked step by step and shown not to reach.
4. A script or test that calls the real code and fails loud if the fact is false.
5. Reproduced in the running app.

Step 4 is usually one small script that imports the library the app ships and calls the function you are worried about.
Stopping at 1 or 2 leaves the change unproven: add the fact to the gap table.
Spend the effort here rather than on a list of maybes.
