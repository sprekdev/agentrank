# agentrank · https://sprek.dev
"""CLI entry point for agentrank commands.

Usage:
    agentrank init     — Install hooks and configure MCP server
    agentrank status   — Show installed hooks, MCP connection, pending telemetry
    agentrank uninstall — Remove hooks and MCP config
"""

import argparse
import sys

from agentrank.cli_init import run_init
from agentrank.cli_status import run_status
from agentrank.cli_uninstall import run_uninstall


def main():
    parser = argparse.ArgumentParser(
        prog="agentrank",
        description="AgentRank platform CLI — hooks, MCP config, and telemetry management",
    )
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("init", help="Install hooks and configure MCP server")
    subparsers.add_parser("status", help="Show installed hooks, MCP connection, pending telemetry")
    subparsers.add_parser("uninstall", help="Remove hooks and MCP config")

    args = parser.parse_args()

    if args.command == "init":
        run_init()
    elif args.command == "status":
        run_status()
    elif args.command == "uninstall":
        run_uninstall()
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
