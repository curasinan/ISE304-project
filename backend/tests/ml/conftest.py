"""Tests of tacticlens_ml. Those that download open data only run with `-m network`."""


def pytest_configure(config):
    config.addinivalue_line("markers", "network: downloads open data; run with -m network")


def pytest_collection_modifyitems(config, items):
    if config.option.markexpr:
        return
    network = [item for item in items if item.get_closest_marker("network")]
    if network:
        config.hook.pytest_deselected(items=network)
        items[:] = [item for item in items if item not in network]
