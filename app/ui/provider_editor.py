from PySide6.QtWidgets import QCheckBox, QComboBox, QInputDialog, QLineEdit, QSpinBox, QVBoxLayout, QWidget

from app import store as db
from app.provider_process import isolated_chat
from app.providers import Adapter, Cancelled, ENDPOINTS, ProviderError, adapter, check_cancel
from app.types import ProviderConfig
from app.ui.widgets import Worker, button, field, label, line, row


class ProviderEditor(QWidget):
    def __init__(self, store, credentials):
        super().__init__()
        self.store, self.credentials = store, credentials
        self.saved = store.data(db.providers, "A")
        self.jobs = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.provider = QComboBox()
        self.provider.addItems([*ENDPOINTS, "Offline demo"])
        self.provider.setCurrentText(self.saved.get("provider", "OpenAI"))
        field(layout, "Provider", self.provider)
        self.model = line(self.saved.get("model", ""), "Exact model ID")
        self.model.setAccessibleName("Model ID")
        self.discovery = button("Find models", self.discover)
        layout.addWidget(label("MODEL", "eyebrow"))
        layout.addLayout(row(self.model, self.discovery))
        self.key = line(placeholder="Enter an API key")
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        field(layout, "API key", self.key)
        self.session_only = QCheckBox("Keep the new key for this session only")
        layout.addWidget(self.session_only)
        self.advanced = QCheckBox("Advanced connection settings")
        layout.addWidget(self.advanced)
        connection = QWidget()
        options = QVBoxLayout(connection)
        options.setContentsMargins(0, 0, 0, 0)
        self.base = field(options, "Custom API base URL", line(self.saved.get("base_url", ""), "Provider default"))
        self.timeout = QSpinBox()
        self.timeout.setRange(5, 600)
        self.timeout.setValue(self.saved.get("timeout", 90))
        field(options, "Request deadline in seconds", self.timeout)
        self.tokens = QSpinBox()
        self.tokens.setRange(64, 128000)
        self.tokens.setValue(self.saved.get("output_tokens", 4000))
        field(options, "Maximum output tokens", self.tokens)
        connection.hide()
        self.advanced.toggled.connect(connection.setVisible)
        layout.addWidget(connection)
        self.feedback = label("", "muted", True)
        self.test = button("Test and save", self.connect_provider, "primary")
        layout.addLayout(row(self.test, None))
        layout.addWidget(self.feedback)
        self.provider.currentTextChanged.connect(self.provider_changed)
        self.base.textChanged.connect(self.refresh_hint)
        self.refresh_hint()

    def provider_changed(self, provider):
        self.key.clear()
        self.session_only.setChecked(False)
        self.base.setText(self.saved.get("base_url", "") if provider == self.saved.get("provider") else "")
        self.model.setText("scriptforge-demo" if provider == "Offline demo" else
                           self.saved.get("model", "") if provider == self.saved.get("provider") else "")
        self.refresh_hint()

    def identity(self):
        return self.provider.currentText(), self.base.text().strip()

    def saved_identity(self):
        return self.saved.get("provider"), self.saved.get("base_url", "")

    def refresh_hint(self):
        demo = self.provider.currentText() == "Offline demo"
        self.key.setEnabled(not demo)
        self.session_only.setEnabled(not demo)
        self.discovery.setEnabled(not demo)
        self.model.setReadOnly(demo)
        stored = self.identity() == self.saved_identity() and bool(self.credentials.get("A"))
        self.key.setPlaceholderText("Using your saved key" if stored else "Enter an API key")
        self.feedback.setText("Offline demo uses sample output." if demo else
                              "Testing sends a short connection check to this endpoint.")

    def config_and_key(self):
        provider, base = self.identity()
        previous = self.saved if self.identity() == self.saved_identity() else {}
        config = ProviderConfig.model_validate({
            **previous, "slot": "A", "provider": provider, "model": self.model.text().strip(),
            "base_url": base, "output_tokens": self.tokens.value(), "timeout": self.timeout.value(),
        })
        key = "" if provider == "Offline demo" else self.key.text().strip()
        if not key and provider != "Offline demo" and self.identity() == self.saved_identity():
            key = self.credentials.get("A")
        return config, key

    def perform(self, work, done, progress):
        self.setEnabled(False)
        self.feedback.setText(progress)
        Worker.start(self, work, done, self.feedback.setText, finished=lambda: self.setEnabled(True))

    def discover(self):
        try:
            config, key = self.config_and_key()
            client = adapter(config, key)
        except (ProviderError, ValueError) as error:
            self.feedback.setText(str(error))
            return

        def choose(models):
            if not models:
                self.feedback.setText("Enter a model ID. The provider returned no model list.")
                return
            name, ok = QInputDialog.getItem(self, "Available models", "Model", models, editable=True)
            if ok:
                self.model.setText(name)

        self.perform(lambda job: client.models(job.cancel), choose, "Finding models…")

    def connect_provider(self):
        try:
            config, key = self.config_and_key()
            if not config.model:
                raise ValueError("Enter a model ID or choose Find models.")
            client = adapter(config, key)
        except (ProviderError, ValueError) as error:
            self.feedback.setText(str(error))
            return
        entered = bool(self.key.text().strip())
        session_only = self.session_only.isChecked()

        def test(job):
            prompt = "Reply with the word Ready."
            try:
                if isinstance(client, Adapter):
                    return isolated_chat(client, prompt, "Connection test.", limit=min(config.output_tokens, 256),
                                         check_control=lambda: check_cancel(job.cancel), on_wait=None, attempts=1)
                return client.chat(prompt, "Connection test.", job.cancel)
            except Cancelled:
                return None

        def save(reply):
            if reply is None:
                return
            try:
                if entered:
                    self.credentials.save("A", key, session_only)
                elif self.identity() != self.saved_identity() and config.provider != "Offline demo":
                    # A credential from another endpoint must not follow the new configuration.
                    self.credentials.clear("A")
                self.saved = config.model_dump()
                self.store.save(db.providers, "A", self.saved)
                self.key.clear()
                self.feedback.setText("Provider connected and saved.")
            except ProviderError as error:
                self.feedback.setText(str(error))

        self.perform(test, save, "Testing connection…")
