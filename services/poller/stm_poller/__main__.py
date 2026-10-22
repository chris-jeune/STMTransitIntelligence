"""Entry point: python -m stm_poller (configuration from environment variables / .env)."""

import logging
import os
import signal
import time

from dotenv import load_dotenv

from .poller import Config, Poller, make_sink


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    config = Config.from_env()
    stop = {"now": False}

    def handle(signum, frame):  # docker stop sends SIGTERM: flush and exit
        stop["now"] = True

    signal.signal(signal.SIGTERM, handle)
    signal.signal(signal.SIGINT, handle)
    # optional time limit for development runs (Windows can't deliver SIGTERM to stop it cleanly)
    deadline = time.time() + float(os.environ["MAX_RUNTIME_S"]) if os.environ.get("MAX_RUNTIME_S") else None
    Poller(config, make_sink(config)).run(
        should_stop=lambda: stop["now"] or (deadline is not None and time.time() >= deadline))


if __name__ == "__main__":
    main()
