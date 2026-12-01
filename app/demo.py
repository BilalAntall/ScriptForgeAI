"""Offline preview for the document workspace."""

import json
import re

from app.providers import check_cancel
from app.types import Reply, Usage


class DemoAdapter:
    supports_grounding = False
    simulated = True

    def __init__(self, config):
        self.config = config

    def models(self, cancel):
        check_cancel(cancel)
        return ["scriptforge-demo"]

    def chat(self, system, user, cancel, *, limit=None, on_text=None, grounding=False, schema=None):
        check_cancel(cancel)
        if "FactList" in system:
            return Reply(text='{"facts":[]}')
        try:
            context = json.loads(user)
        except ValueError:
            return Reply(text="Ready")
        original = context.get("original")
        if original is not None:
            text = re.sub(r"\bin order to\b", lambda match: "To" if match[0][0].isupper() else "to",
                          original, flags=re.I)
            text = re.sub(r"\bdue to the fact that\b", "because", text, flags=re.I)
            text = re.sub(r"\bat this point in time\b", "now", text, flags=re.I)
        else:
            kind = context.get("document_type", "Document")
            text = (f"# {kind}\n\nThis offline example previews the writing workspace. "
                    "Connect a model in Settings to generate a draft from your chosen brief.")
        return Reply(text=text, usage=Usage(input=0, output=0))
