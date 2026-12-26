"""Console logging."""

import logging


def set_up_logging(level: str) -> None:
    """Send logs to the console and quieten chatty libraries."""
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for noisy in ("httpx", "jax", "camel", "openai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
