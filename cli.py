#!/usr/bin/env python3
"""
Interactive CLI to run the payment agent.
Usage:
  python cli.py            # normal mode
  python cli.py --debug    # shows tool calls and raw API results
"""

import sys
from agent import Agent


def main():
    debug = "--debug" in sys.argv

    print("=" * 60)
    print("  Payment Collection Agent")
    if debug:
        print("  [DEBUG MODE ON — tool calls will be printed]")
    print("  type 'quit' to exit")
    print("=" * 60)

    agent = Agent(debug=debug)
    opening = agent.next("Hello")
    print(f"\nAgent: {opening['message']}\n")

    while True:
        try:
            user_input = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            break

        if not user_input:
            continue
        if user_input.lower() in ("quit", "exit", "bye"):
            print("Agent: Thank you for using our service. Goodbye!")
            break

        response = agent.next(user_input)
        print(f"\nAgent: {response['message']}\n")

        if "session has ended" in response["message"].lower():
            break


if __name__ == "__main__":
    main()
