"""Session-wide test setup.

This file sits at the repository root so that it is loaded for every pytest run
inside the repository, whichever directory the tests are collected from.
"""

import os

from support.environment import scrub_provider_environment

# Runs when pytest loads this file, before any test module is imported and
# therefore before any provider SDK can read the environment.
scrub_provider_environment(os.environ)
