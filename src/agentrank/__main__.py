# agentrank · https://sprek.dev
"""Dispatcher entry point for the `agentrank` binary.

- `agentrank` (no args) -> start the MCP server over stdio.
  This is what Claude Code / Codex invoke via ~/.claude/mcp.json.
- `agentrank init|status|uninstall` -> route to the CLI.
- `agentrank --help` / `-h` -> CLI help.
"""

import sys

CLI_COMMANDS = {"init", "status", "uninstall", "--help", "-h"}


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] in CLI_COMMANDS:
        from agentrank.cli import main as cli_main
        cli_main()
        return

    from agentrank.server import mcp
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
