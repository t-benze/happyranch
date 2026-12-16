# HappyRanch

HappyRanch is a local runtime for solo founders who want to run an organization of AI agents on their own computer. Give a team a goal, and its manager breaks the work into tasks, assigns them, and reports back. You can follow progress and make key decisions without coordinating every handoff yourself.

## What you can do

- **Delegate to teams.** Give agents roles, let managers divide up the work, and use threads to coordinate across teams.
- **Stay in the loop.** Discuss ideas in threads and track work in tasks. The dashboard shows recent activity and decisions waiting for you.
- **Review code before it ships.** A reviewer and a quality assurance (QA) agent can check a change before the manager merges it.
- **Keep context between tasks.** Each agent keeps its own workspace and memory. Teams share decisions and procedures in a common knowledge base.
- **Choose tools per agent.** Run agents with Claude Code, Codex, opencode, or Pi.
- **Follow long-running work.** Agents can run commands as background jobs. You can check job output and see token usage by agent or task.
- **Run multiple organizations.** Each has its own agents, conversations, and workspaces in the same runtime.

## A typical day

Suppose customers keep asking for a way to download their invoices.

1. **Describe the goal.** Use [`happyranch web`](docs/manual/pages/04-reference/01-commands.md#threads) to open the web app and discuss the request with your engineering manager in a thread. If you already know what you want, start a task directly from the command line (CLI).
2. **Follow the work.** The manager plans the change and assigns a developer to build it. Watch the task in the web app or stream updates in the CLI.
3. **Make a decision.** If the manager escalates a question about who should be able to download invoices, you answer it on the task.
4. **Check the result.** A reviewer reads the pull request and a QA agent tests the download. Once the checks pass, the authorized manager merges the change and reports back with the result.

## Get started

- [Install HappyRanch](docs/manual/pages/01-getting-started/01-requirements-install.md), [start the daemon](docs/manual/pages/01-getting-started/02-start-the-daemon.md), and [create your first organization](docs/manual/pages/01-getting-started/03-create-runtime-and-org.md).
- [Connect an agent CLI](docs/manual/pages/01-getting-started/04-connect-an-agentic-cli.md) and [run your first task](docs/manual/pages/01-getting-started/05-run-your-first-task.md).
- Explore the [Hong Kong and Macau tourism example](examples/orgs/hk-macau-tourism/README.md) or [try a task with its content team](docs/manual/pages/01-getting-started/05-run-your-first-task.md#try-the-tourism-example).

## Documentation

- [User manual](docs/manual/pages/index.md) · [Commands](docs/manual/pages/04-reference/01-commands.md) · [Configuration](docs/manual/pages/04-reference/02-configuration.md)
- [Documentation map](docs/README.md) · [Operations](docs/operations/README.md) · [Contributor guide](AGENTS.md)

## License

Licensed under the Apache License, Version 2.0. See [LICENSE](LICENSE).
