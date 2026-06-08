# agentrank · https://sprek.dev
"""Hook event dispatcher.

Usage: python -m agentrank.hooks <event_name>

Reads JSON from stdin, dispatches to the appropriate handler,
and writes any response JSON to stdout.
"""

import json
import sys

from agentrank.hooks.handlers import (
    handle_pre_tool_use,
    handle_post_tool_use,
    handle_precompact,
    handle_session_end,
    handle_session_start,
    handle_subagent_start,
    handle_subagent_stop,
)

HANDLERS = {
    "session_start": handle_session_start,
    "pre_tool_use": handle_pre_tool_use,
    "post_tool_use": handle_post_tool_use,
    "subagent_start": handle_subagent_start,
    "subagent_stop": handle_subagent_stop,
    "precompact": handle_precompact,
    "session_end": handle_session_end,
}


def main():
    if len(sys.argv) < 2:
        print(f"Usage: python -m agentrank.hooks <event>", file=sys.stderr)
        print(f"Events: {', '.join(HANDLERS.keys())}", file=sys.stderr)
        sys.exit(1)

    event = sys.argv[1]
    handler = HANDLERS.get(event)
    if handler is None:
        print(f"Unknown event: {event}", file=sys.stderr)
        sys.exit(1)

    data = json.load(sys.stdin)
    result = handler(data)

    if result is not None:
        json.dump(result, sys.stdout)
        sys.stdout.write("\n")


if __name__ == "__main__":
    main()
