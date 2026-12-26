"""Evaluation of the analyst assistant with a real model (FR-39, UC-16).

promptfoo runs the question sets and shows the results. Everything that decides something
is here, in Python: how an answer is graded (``checks``), what a run may cost
(``budget``), how a question reaches the assistant (``host``), and whether a run passes
(``gate``). See evals/README.md.
"""
