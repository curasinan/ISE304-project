"""Smoke test: the project is installed into the environment and importable."""

from importlib.metadata import version


def test_installed_version_matches_package_version() -> None:
    import tacticlens_ai

    assert tacticlens_ai.__version__ == version("tacticlens-ai")
