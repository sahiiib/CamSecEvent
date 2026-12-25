"""Conservative local execution window anchored to PostgreSQL's event deadline."""
import time
from alibabacloud_tea_util.models import RuntimeOptions

# FC worker deployment timeout is 150s. Leave time to persist outcome/outbox.
WORKER_PROCESSING_SECONDS = 130
FINALIZE_RESERVE_SECONDS = 10
REQUEST_SECONDS = 5


class BudgetExpired(RuntimeError):
    def __init__(self, reason='processing_deadline_exceeded'):
        super().__init__(reason)
        self.reason = reason


class ExecutionBudget:
    def __init__(self, event_seconds, started=None):
        now = time.monotonic()
        self.worker_end = (now if started is None else started) + WORKER_PROCESSING_SECONDS
        self.event_end = (now if started is None else started) + max(0, event_seconds) - FINALIZE_RESERVE_SECONDS

    def remaining(self):
        return min(self.worker_end, self.event_end) - time.monotonic()

    def check(self, required=0):
        if self.remaining() <= required:
            reason = ('worker_budget_exhausted' if self.worker_end < self.event_end
                      else 'processing_deadline_exceeded')
            raise BudgetExpired(reason)

    def constrain(self, event_seconds, sampled_at=None):
        # A later DB sample can shorten the budget, never refresh/extend it.
        sampled_at = time.monotonic() if sampled_at is None else sampled_at
        self.event_end = min(self.event_end, sampled_at + event_seconds - FINALIZE_RESERVE_SECONDS)
        self.check()

    def options(self):
        self.check(REQUEST_SECONDS)
        return RuntimeOptions(autoretry=False, max_attempts=1,
                              connect_timeout=1000, read_timeout=4000)


class BoundedEDS:
    """One SDK attempt per operation; a mutation timeout is not safe to retry."""
    def __init__(self, client, budget):
        self.client, self.budget = client, budget

    def describe_desktops(self, request):
        return self.client.describe_desktops_with_options(request, self.budget.options())

    def stop_desktops(self, request):
        return self.client.stop_desktops_with_options(request, self.budget.options())
