# -*- coding: utf-8 -*-
"""FilterMate Cloud for the benches of the agent: the session of an account opened on a local server, and what that
server answers and reads besides the model. No model is called, no account is real.

Its functions need ``filter_mate`` on the path.
"""
import json
import time

TOKEN = "bench-session-do-not-log-0123456789"


def open_session(origin, token=TOKEN):
    """Sign in to ``origin``, as the Cloud account tab of the settings does; where the session is stored."""
    from filter_mate.adapters.agent.settings import set_cloud_ref, store_key
    from filter_mate.core.agent.cloud_session import Session
    from qgis.core import QgsApplication
    manager = QgsApplication.authManager()
    if not manager.masterPasswordIsSet():
        manager.setMasterPassword("bench-profile-only", True)
    issuer = origin + "/realms/filtermate"
    session = Session(origin, issuer, issuer + "/protocol/openid-connect/token", "filtermate-qgis", token,
                      "bench-refresh", time.time() + 3000)
    authcfg = store_key(session.serialize())
    set_cloud_ref(origin, authcfg)
    return authcfg


def composed(raw):
    """A request to the model (bytes) as the service composes it: the texts of the plugin where the request only names
    them (core/agent/served.py)."""
    from filter_mate.core.agent import served
    return json.loads(served.expand(raw.decode("utf-8"), served.local_texts(), in_json=True))


def usage(request_id):
    """What ``GET /v1/usage`` answers once the request of the user ``request_id`` is counted: 1.3 units, 87 left."""
    return json.dumps({"limit_micro_usd": 1_000_000, "remaining_micro_usd": 870_000, "requests": [
        {"id": request_id, "charged_amount": 13_000, "state": "settled", "usage_confirmed": True}]}).encode()
