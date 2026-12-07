# Commenting and docstrings

**Python:**
- **Format:** Google style ([reference](https://google.github.io/styleguide/pyguide.html#38-comments-and-docstrings))
- **Required for:** public functions, classes and modules whose purpose is not obvious from the name.
- **Enforced:** not by a linter today. `pyproject.toml` selects `E4,E9,F,I,B`, and the edit ratchet adds `ANN001`, `ANN201`, `ANN202`, `PLR0913`, `UP` and `RUF100`; neither checks docstrings.
- **If adopting:** add `D` to `[tool.ruff.lint].select`, set `convention = "google"` in `[tool.ruff.lint.pydocstyle]`, fix the tree, then turn it on.

**JavaScript/TypeScript:**
- **Format:** JSDoc with TypeScript annotations, on exported functions, classes and types.
- **Enforced:** not today. The repo tracks no ESLint config; `av/web` is JS/JSX with no `scripts` key, and the `.ts` files have no `tsconfig.json`.
- **If adopting:** add ESLint with `eslint-plugin-jsdoc` to a pre-commit hook first, then keep only the guidance the rule cannot express.

**When to document:**
- Every public function/method (including test helpers) whose purpose is not obvious from the name
- Classes with non-trivial state
- Complex business logic
- API route handlers (brief summary + params)

**When to skip:**
- Private helpers under 5 lines
- Simple type aliases
- Test assertions (test names serve as documentation)
