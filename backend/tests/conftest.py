"""
Pytest session configuration for isolated test runs.
Supplies ephemeral non-hardcoded test secrets when running in non-production
test environments without a local .env file.
"""

import os
import secrets
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from app.core.config import settings

if not settings.is_production:
    if not settings.JWT_SECRET.strip():
        settings.JWT_SECRET = secrets.token_urlsafe(48)
    if not settings.INITIAL_ADMIN_PASSWORD.strip():
        settings.INITIAL_ADMIN_PASSWORD = f"{secrets.token_urlsafe(16)}!A1a"
