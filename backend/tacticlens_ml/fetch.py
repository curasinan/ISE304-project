"""Download open-data files once and keep them, compressed, in a local cache."""

import gzip
import json
import os
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import Any, BinaryIO

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


def cache_dir() -> Path:
    """Folder of the download cache; set TACTICLENS_DATA_DIR to move it."""
    return Path(os.environ.get("TACTICLENS_DATA_DIR", ".data"))


@lru_cache(maxsize=1)
def _session() -> requests.Session:
    session = requests.Session()
    retry = Retry(total=5, backoff_factor=0.5, status_forcelist=(429, 500, 502, 503, 504))
    session.mount("https://", HTTPAdapter(max_retries=retry, pool_maxsize=16))
    return session


def _download(url: str) -> Path:
    """The compressed copy of `url` in the cache; it is downloaded when it is not there yet."""
    path = cache_dir() / f"{sha256(url.encode()).hexdigest()[:32]}.gz"
    if path.exists():
        return path
    with _session().get(url, timeout=60, stream=True) as response:
        response.raise_for_status()
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write to a temporary name first, so an interrupted download never looks complete.
        partial = path.with_suffix(f".{os.getpid()}.{id(response)}.part")
        try:
            with gzip.open(partial, "wb", compresslevel=5) as file:
                for chunk in response.iter_content(1 << 20):
                    file.write(chunk)
            partial.replace(path)
        finally:
            partial.unlink(missing_ok=True)
    return path


def fetch_bytes(url: str) -> bytes:
    """Return the body of `url`, from the cache when it was downloaded before."""
    return gzip.decompress(_download(url).read_bytes())


def fetch_file(url: str) -> BinaryIO:
    """Like `fetch_bytes`, but as an open file: tracking files have up to 400 MB."""
    return gzip.open(_download(url), "rb")


def fetch_json(url: str) -> Any:
    return json.loads(fetch_bytes(url))


def prefetch(urls: list[str], workers: int = 16) -> None:
    """Download many files in parallel into the cache."""
    with ThreadPoolExecutor(workers) as pool:
        for _ in pool.map(lambda url: len(fetch_bytes(url)), urls):
            pass
