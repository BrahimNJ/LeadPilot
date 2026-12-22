"""The states of a delivery, in one place."""

from typing import Final

PENDING: Final = "pending"
DELIVERED: Final = "delivered"
FAILED: Final = "failed"
# Done with: nothing will be sent for these any more, so they can be pruned.
FINISHED: Final = (DELIVERED, FAILED)
