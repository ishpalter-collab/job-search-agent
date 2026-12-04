"""Deprecated compatibility stub.

This project publishes digests as private GitHub issue comments. It does not connect to Gmail,
use SMTP, or request an email password.
"""


def send_email(*args, **kwargs):
    raise RuntimeError(
        "Email delivery is disabled. This agent publishes its digest to a private GitHub issue; "
        "no Gmail credentials are needed."
    )
