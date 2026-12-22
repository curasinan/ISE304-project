"""Session-wide test setup."""

import os

from support.environment import scrub_provider_environment

# Runs when pytest loads this file, before any test module is imported and
# therefore before any provider SDK can read the environment.
scrub_provider_environment(os.environ)
