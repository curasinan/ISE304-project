"""Runs one question set of the evaluation. See evals/README.md, or ``--help``.

uv run python evals/run_eval.py --split dev               # free: a scripted stand-in
uv run python evals/run_eval.py --split dev --live        # asks the real cheap model
"""

import sys

from evaluation.run import main

if __name__ == "__main__":
    sys.exit(main())
