"""Optional live checks. No credentials are read unless explicitly opted in."""

import json
import os
from hashlib import sha256
from threading import Event

import pytest

from app import store as db
from app.content import context_package
from app.providers import Credentials, ProviderError, adapter
from app.research import TAVILY, SearchAPI
from app.types import ProviderConfig
from app.writing import write_document


pytestmark = [pytest.mark.live, pytest.mark.skipif(
    os.getenv("SCRIPTFORGE_RUN_LIVE") != "1", reason="Live provider calls are opt-in",
)]


@pytest.fixture
def configured_workspace():
    directory = os.getenv("SCRIPTFORGE_LIVE_DATA_DIR")
    if not directory:
        pytest.skip("Set SCRIPTFORGE_LIVE_DATA_DIR to a workspace with configured test providers.")
    workspace = db.Store(directory)
    namespace = sha256(str(workspace.root.resolve()).encode()).hexdigest()[:16]
    return workspace, Credentials(namespace)


def test_live_single_provider(tmp_path, configured_workspace):
    workspace, credentials = configured_workspace
    try:
        budget = float(os.getenv("SCRIPTFORGE_LIVE_MAX_USD", "0"))
    except ValueError:
        pytest.fail("Set SCRIPTFORGE_LIVE_MAX_USD to a number above zero and at most 0.05.")
    if not 0 < budget <= .05:
        pytest.skip("Approve a live test budget with SCRIPTFORGE_LIVE_MAX_USD (maximum 0.05).")
    saved = workspace.data(db.providers, "A")
    if not saved.get("model") or saved["provider"] == "Offline demo":
        pytest.skip("Configure a live model in the test workspace.")
    config = ProviderConfig.model_validate(saved).model_copy(update={"output_tokens": 800, "timeout": 30})
    if config.input_per_million is None or config.output_per_million is None:
        pytest.skip("Set provider input and output prices before an opted-in live test.")
    upper_cost = (5000 * config.input_per_million + 800 * config.output_per_million) / 1_000_000
    if upper_cost > budget:
        pytest.skip("The estimated live check would exceed the approved budget.")
    try:
        client = adapter(config, credentials.get("A"))
    except ProviderError:
        pytest.fail("The configured live models lack a usable key or endpoint.")
    store = db.Store(tmp_path)
    project = store.create_project("Custom document", "Synthetic integration brief",
                                   {"word_limit": "150", "instructions": "Use an explicitly fictional lighthouse example."})
    context = json.loads(context_package(store, project, {}))
    try:
        result = write_document(store, project, client, context, Event(),
                                original="I checked the lamp twice in order to confirm that it worked.")
    except ProviderError:
        pytest.fail("The live provider pipeline returned an error. See the sanitized status in the test workspace.")
    assert result.text


def test_live_tavily(configured_workspace):
    if os.getenv("SCRIPTFORGE_LIVE_TAVILY") != "1":
        pytest.skip("The Tavily check requires separate consent to one basic search credit.")
    _, credentials = configured_workspace
    key = credentials.get("tavily")
    if not key:
        pytest.skip("Configure a Tavily test key in the test workspace.")
    try:
        reply = SearchAPI(TAVILY, key).search("Python standard library documentation python.org", Event(), test=True)
    except ProviderError:
        pytest.fail("The live Tavily request failed.")
    assert reply.sources
