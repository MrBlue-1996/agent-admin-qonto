# Contributing

Thanks for your interest. This project is small and opinionated — contributions are welcome, but please keep the scope tight.

## Before opening an issue

- Search existing issues first.
- For bugs: include the command you ran, the expected behavior, and the actual behavior (with the error message, redacted of any credentials or client data).
- For feature requests: describe the workflow you're trying to accomplish before proposing an implementation.

## Before opening a pull request

1. Open an issue first if the change is non-trivial (> a dozen lines). This avoids wasted work on something that doesn't fit the project's direction.
2. Keep changes focused: one feature or fix per PR.
3. Match the project's style (Python, FastAPI). **Before any Python commit**, run `ruff format src/ tests/` then `ruff check --fix src/ tests/` — CI checks the formatting and fails the Lint job otherwise.
4. Add tests under `tests/` for any new behavior.
5. Update `CHANGELOG.md` under `[Unreleased]`.

## What will not be accepted

- Storing a client's Qonto API key on the central server. It must never leave the client's proxy — this is the project's main security boundary.
- Logging or persisting credentials or client data in clear text.
- Bypassing the confirmation step before a Qonto write. Every mutation goes through a resolve → summarize → confirm → execute cycle.
- Adding a runtime dependency without strong justification.

## Security

If you discover a security issue (credential leak, unsafe payload handling, etc.), do not open a public issue. Contact the maintainer via the GitHub profile instead.
