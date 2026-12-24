"""A step worker for the chaos test: the real Procrastinate worker with the fixture steps loaded."""

from athena.orchestration.queue import STEPS_QUEUE, app
from tests import fixture_pipeline  # noqa: F401  (registers the fixture steps)

if __name__ == "__main__":
    app.run_worker(queues=[STEPS_QUEUE], concurrency=2, wait=True)
