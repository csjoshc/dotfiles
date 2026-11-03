# Layer ownership

Use the project's actual boundaries; this is a possible split, not a required layout.
Keep a boundary pure when the project or the behavior requires it.

## Domain Layer
- **Purpose:** Business rules and domain behavior.
- **Dependencies:** Follow the project's boundary; isolate effects when purity or testability requires it.
- **Examples:** Validation and business calculations.

## Service Layer
- **Purpose:** Orchestration, business workflows
- **Dependencies:** Domain layer + infrastructure (DB, HTTP, files)
- **Responsibilities:** Transaction management, error handling, logging
- **Examples:** A workflow that coordinates domain behavior and external services.

## Application Layer (if used)
- **Purpose:** Adapters for external interfaces
- **Dependencies:** Service layer + frameworks
- **Responsibilities:** HTTP handlers, CLI commands, message queue consumers
- **Examples:** FastAPI route handlers, CLI commands

## Infrastructure Layer
- **Purpose:** External system adapters
- **Dependencies:** Frameworks, drivers, SDKs
- **Responsibilities:** Database access, HTTP clients, file operations
- **Examples:** Database repositories and external service clients.
