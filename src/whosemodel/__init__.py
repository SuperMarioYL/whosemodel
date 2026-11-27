"""WhoseModel: fingerprint a relay endpoint's claimed model identity.

The package compares a target endpoint against a profile calibrated on an
official endpoint across four independent probe families: tokenizer slope,
control-token marginal cost, thinking/stream shape and behaviour similarity.
The verdict is printed as a run-scoped card, never as a claim about a vendor.
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("whosemodel")
except PackageNotFoundError:  # running from a source tree without install metadata
    __version__ = "0.1.0"

__all__ = ["__version__"]
