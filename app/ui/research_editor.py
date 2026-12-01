from PySide6.QtWidgets import QCheckBox, QComboBox, QLineEdit, QSpinBox, QVBoxLayout, QWidget

from app import store as db
from app.providers import ProviderError, adapter
from app.research import (KEY_ACCOUNTS, NATIVE, TAVILY, GROUNDING_PROMPT, TEST_QUERY, ResearchConfig,
                          SearchAPI, SearchReply, availability, native_order, usage_text, usage_totals)
from app.types import ProviderConfig
from app.ui.widgets import Worker, button, field, label, line, row


class ResearchEditor(QWidget):
    def __init__(self, store, credentials):
        super().__init__()
        self.store, self.credentials = store, credentials
        self.jobs = []
        saved = ResearchConfig.load(store)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        self.enabled = QCheckBox("Enable internet research")
        self.enabled.setChecked(saved.enabled)
        layout.addWidget(self.enabled)
        self.provider = QComboBox()
        self.provider.addItems([TAVILY, NATIVE, *[item for item in KEY_ACCOUNTS if item != TAVILY]])
        self.provider.setCurrentText(saved.provider)
        field(layout, "Search provider", self.provider)

        self.key = line(placeholder="Enter a search API key")
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        field(layout, "Search API key", self.key)
        self.session_only = QCheckBox("Keep this key for this session only")
        layout.addWidget(self.session_only)
        self.save_key = button("Save key", self.save_credential)
        self.clear_key = button("Remove key", self.remove_credential, "ghost")
        layout.addLayout(row(self.save_key, self.clear_key, None))

        self.maximum = QSpinBox()
        self.maximum.setRange(1, 30)
        self.maximum.setValue(saved.max_searches)
        field(layout, "Maximum live searches per project", self.maximum)
        layout.addWidget(label("Drafts can use public research when requested. Cached results use no new search credits.",
                               "muted", True))
        self.test = button("Test connection", self.test_connection)
        layout.addLayout(row(self.test, None))
        self.status = label("", "muted", True)
        self.usage = label("", "muted", True)
        layout.addWidget(self.status)
        layout.addWidget(label("WORKSPACE SEARCH USAGE", "eyebrow"))
        layout.addWidget(self.usage)
        layout.addWidget(label("Testing sends a public example query and may use your provider allowance.", "muted", True))

        self.enabled.toggled.connect(self.save_settings)
        self.provider.currentTextChanged.connect(self.provider_changed)
        self.maximum.valueChanged.connect(self.save_settings)
        self.refresh()

    def configs(self):
        saved = self.store.data(db.providers, "A")
        return [ProviderConfig.model_validate(saved)] if saved else []

    def account(self):
        return KEY_ACCOUNTS.get(self.provider.currentText())

    def provider_changed(self):
        self.key.clear()
        self.session_only.setChecked(False)
        self.save_settings()

    def save_settings(self, *_):
        config = ResearchConfig(enabled=self.enabled.isChecked(), provider=self.provider.currentText(),
                                max_searches=self.maximum.value())
        self.store.save(db.settings, "research", config.model_dump())
        self.refresh()

    def refresh(self):
        account = self.account()
        stored = self.credentials.get(account) if account else ""
        self.key.setEnabled(bool(account))
        self.save_key.setEnabled(bool(account))
        self.clear_key.setEnabled(bool(stored))
        self.session_only.setEnabled(bool(account))
        self.key.setPlaceholderText("Stored key available" if stored else "Enter a search API key" if account
                                    else "Uses the connected model’s credentials")
        message = (availability(self.provider.currentText(), self.configs(), stored) if self.enabled.isChecked()
                   else "Internet research is off. Writing and revision remain available.")
        self.status.setText(message)
        self.usage.setText(usage_text(usage_totals(self.store)))

    def save_credential(self):
        account, key = self.account(), self.key.text().strip()
        if not account or not key:
            self.status.setText("Enter a search API key to save it.")
            return
        try:
            self.credentials.save(account, key, self.session_only.isChecked())
        except ProviderError as error:
            self.status.setText(str(error))
            return
        self.key.clear()
        self.refresh()
        self.status.setText("Search key saved for this session." if self.session_only.isChecked() else
                            "Search key saved in the system credential manager.")

    def remove_credential(self):
        if account := self.account():
            try:
                self.credentials.clear(account)
                self.refresh()
            except ProviderError as error:
                self.status.setText(str(error))

    def test_connection(self):
        provider = self.provider.currentText()
        account = self.account()
        try:
            if account:
                key = self.key.text().strip() or self.credentials.get(account)
                if not key:
                    self.status.setText(availability(provider, [], ""))
                    return
                client = SearchAPI(provider, key)
                retrieve = lambda cancel: client.search(TEST_QUERY, cancel, test=True)
            else:
                configs = self.configs()
                agents = native_order(configs)
                if not agents:
                    self.status.setText(availability(provider, configs, ""))
                    return
                config = agents[0]
                client = adapter(config, self.credentials.get("A"))

                def retrieve(cancel):
                    reply = client.chat(GROUNDING_PROMPT, TEST_QUERY, cancel, limit=min(700, config.output_tokens),
                                        grounding=True)
                    return SearchReply(sources=reply.sources, native_queries=len(reply.search_queries) or None)
        except ProviderError as error:
            self.status.setText(str(error))
            return
        self.setEnabled(False)
        self.status.setText(f"Testing {provider}…")

        def work(job):
            ident = self.store.add(db.search_usage, project=None, charged=True,
                                   data={"provider": provider, "outcome": "started"})
            outcome = {"provider": provider, "outcome": "failed"}
            try:
                reply = retrieve(job.cancel)
                outcome.update(outcome="complete", credits=reply.credits, native_queries=reply.native_queries)
                return reply
            finally:
                self.store.update(db.search_usage, ident, data=outcome)

        def done(reply):
            if provider == NATIVE and not reply.sources:
                self.status.setText("The model responded without grounded sources. Check its grounding support and quota.")
            else:
                self.status.setText(f"Connection succeeded · {len(reply.sources)} source(s) returned.")

        def ready():
            self.setEnabled(True)
            self.usage.setText(usage_text(usage_totals(self.store)))

        Worker.start(self, work, done, self.status.setText, finished=ready)
