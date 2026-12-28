"""Evaluates the assistant with the real tools. See evals/README.md, or ``--help``.

docker compose up --build --detach                   # with a DEMO_PASSWORD in backend/.env
uv run python evals/run_real_tools.py                # free: a scripted stand-in
uv run python evals/run_real_tools.py --live         # asks the real cheap model
"""

import sys

from evaluation.real_tools import main

if __name__ == "__main__":
    sys.exit(main())
