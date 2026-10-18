"""
╔══════════════════════════════════════════════════════════════════════╗
║                                                                      ║
║     ███╗   ███╗ ██████╗  ██████╗██╗  ██╗    ███╗   ███╗ ██████╗    ║
║     ████╗ ████║██╔═══██╗██╔════╝██║ ██╔╝    ████╗ ████║██╔═══██╗   ║
║     ██╔████╔██║██║   ██║██║     █████╔╝     ██╔████╔██║██║   ██║   ║
║     ██║╚██╔╝██║██║   ██║██║     ██╔═██╗     ██║╚██╔╝██║██║   ██║   ║
║     ██║ ╚═╝ ██║╚██████╔╝╚██████╗██║  ██╗    ██║ ╚═╝ ██║╚██████╔╝   ║
║     ╚═╝     ╚═╝ ╚═════╝  ╚═════╝╚═╝  ╚═╝    ╚═╝     ╚═╝ ╚═════╝    ║
║                                                                      ║
║   ⚠️   ⚠️   ⚠️   THIS IS THE ONLY FLAG YOU NEED TO CARE ABOUT   ⚠️    ║
║                                                                      ║
║        MOCK_MODE = True    →  fake data, NO AWS / NO boto3           ║
║        MOCK_MODE = False   →  real DynamoDB tables                   ║
║                                                                      ║
║   Override without editing this file:                                ║
║        export MOCK_MODE=false      (before running v1/v2)            ║
║                                                                      ║
║   serverless.yml SHOULD explicitly set:  MOCK_MODE: "false"          ║
║                                                                      ║
╚══════════════════════════════════════════════════════════════════════╝
"""

import logging
import os

# ─────────────────────────────────────────────────────────────────────
#  ⚠️  THE SWITCH — defaults to True for local dev. Override with env.
# ─────────────────────────────────────────────────────────────────────
MOCK_MODE: bool = os.getenv("MOCK_MODE", "true").strip().lower() in (
    "1", "true", "yes", "on",
)

_log = logging.getLogger("transit_core.config")

if MOCK_MODE:
    _log.warning(
        "⚠️  transit_core is in MOCK_MODE — returning fake data. "
        "No DynamoDB calls will be made. "
        "Set MOCK_MODE=false to hit real tables."
    )
else:
    _log.info("transit_core is using real DynamoDB tables.")