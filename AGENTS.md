# FleetMind development instructions

Prioritize pilot deployment readiness in all development decisions.

## Architecture and conventions

- Preserve the existing Python, Flask, SQLite, HTML, CSS, and Jinja architecture.
- Follow the existing coding conventions, naming patterns, and file structure.
- Keep database queries and business logic in `logic_mods/` and Flask routes in `web/routes/`.
- Continue using raw SQLite queries with parameterized values.
- Preserve the existing visual layout and styling.

## Scope and approvals

- Avoid unnecessary dependencies, refactoring, and new features.
- Never delete existing database records without explicit approval.
- Request and obtain approval before making major architectural changes.

## Verification and reporting

- Test all changes.
- Provide a concise summary of the files modified and the test results.
