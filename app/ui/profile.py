from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QListWidget, QTabWidget, QVBoxLayout, QWidget

from app import store as db
from app.content import refresh_style
from app.knowledge import supersede_profile_copy
from app.ui.library import DocumentLibrary, current, list_item, text_area
from app.ui.widgets import button, confirm, field, label, line, row, scroll, warning


DEGREE_FIELDS = (
    ("school", "University or institution"), ("degree", "Degree and field"), ("graduation", "Graduation year"),
    ("gpa", "CGPA and grading scale"), ("courses", "Relevant courses"), ("awards", "Scholarships or awards"),
    ("project", "Final-year project"), ("research", "Research interests and publications"),
    ("challenges", "Academic challenges and accomplishments"),
)
EXPERIENCE_FIELDS = (
    ("kind", "Type of experience"), ("title", "Role or project title"), ("organization", "Organisation or team"),
    ("dates", "Dates"), ("details", "What did you do and what changed?"),
)
SKILL_FIELDS = (
    ("languages", "Programming languages", "Python, R, SQL"),
    ("tools", "Tools and frameworks", "PyTorch, Git, QGIS"),
    ("methods", "Other relevant skills", "Lab methods, interviews, technical writing"),
)
SAMPLE_PROMPTS = (
    "Describe an academic challenge and how you approached it.",
    "Explain what made you interested in your field.",
    "Describe an experience that changed how you think.",
    "Describe your next goal in your own words.",
)


def profile_available(store):
    return bool(any(store.data(db.profiles, "main").values()) or
                store.data(db.styles, "current").get("explicit_preferences") or
                any(store.data(db.settings, f"sample-origin-{item['id']}").get("origin") == "user"
                    for item in store.rows(db.samples)) or any(
        store.rows(table, profile="main")
        for table in (db.degrees, db.experiences, db.research_projects, db.achievements, db.skills)
    ))


def use_profile_by_default(store):
    return store.data(db.settings, "profile_sharing").get("drafts", True)


class ProfileDialog(QDialog):
    def __init__(self, parent, store, credentials, *, startup=False):
        super().__init__(parent)
        self.store, self.credentials, self.startup = store, credentials, startup
        self.saved = store.data(db.profiles, "main")
        self.progress = store.data(db.settings, "onboarding")
        self.fields = {}
        self.skill_fields = {}
        self.setWindowTitle("Set up your writing profile" if startup else "Writing profile")
        self.resize(760, 650)
        outer = QVBoxLayout(self)
        outer.addWidget(label("Make ScriptForge yours" if startup else "Writing profile", "heading"))
        outer.addWidget(label("Answer the questions you want to use across drafts. You can return and add details anytime.",
                              "muted", True))
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)
        for title, build in (("About you", self.about), ("Education", self.education), ("Experience", self.experience),
                             ("Documents", self.documents), ("Writing style", self.style)):
            page = QWidget()
            body = QVBoxLayout(page)
            body.setSpacing(10)
            build(body)
            body.addStretch()
            self.tabs.addTab(scroll(page), title)
        self.share = QCheckBox("Use my saved profile by default when drafting")
        self.share.setChecked(use_profile_by_default(store))
        outer.addWidget(self.share)
        outer.addWidget(label("You can change what you share for each draft. Humanize uses the document and voice material you provide.",
                              "muted", True))
        self.back_button = button("Back", lambda: self.step(-1), "ghost")
        self.next_button = button("Next", lambda: self.step(1))
        self.save_button = button("Save profile", self.finish, "primary")
        controls = [self.back_button, self.next_button, None, self.save_button]
        if startup:
            controls.insert(0, button("Skip for now", self.skip, "ghost"))
        outer.addLayout(row(*controls))
        self.tabs.currentChanged.connect(self.update_navigation)
        if startup:
            self.tabs.setCurrentIndex(min(4, self.progress.get("profile_step", 0)))
        self.update_navigation()

    def answer(self, layout, key, question, hint="", *, multiline=False):
        value = str(self.saved.get(key) or "")
        widget = text_area(value, hint, height=72) if multiline else line(value, hint)
        self.fields[key] = field(layout, question, widget)

    def about(self, layout):
        layout.addWidget(label("Tell us a little about yourself", "heading"))
        for key, title, hint in (
            ("name", "What should we call you?", "Full name"), ("country", "Country", "Optional"),
            ("city", "Current city", "Optional"),
            ("discipline", "What do you study or work in?", "E.g. Computer science"),
        ):
            self.answer(layout, key, title, hint)
        role = QComboBox()
        role.addItems(["", "Student", "Recent graduate", "Working professional", "Researcher", "Changing careers", "Other"])
        role.setEditable(True)
        role.setCurrentText(str(self.saved.get("role") or ""))
        self.fields["role"] = field(layout, "Where are you starting from?", role)
        self.answer(layout, "goals", "What are you working toward?", "Career goals or a programme you want to pursue.",
                    multiline=True)
        self.answer(layout, "background", "Anything else you’d like to add?", "Relevant background", multiline=True)

    def education(self, layout):
        layout.addWidget(label("What have you studied?", "heading"))
        self.entries(layout, db.degrees, DEGREE_FIELDS, "degree", "Degree")
        self.entries(layout, db.achievements, (("title", "Award or achievement"), ("details", "Details and date")),
                     "title", "Achievement")

    def experience(self, layout):
        layout.addWidget(label("What have you worked on?", "heading"))
        self.entries(layout, db.experiences, EXPERIENCE_FIELDS, "title", "Experience")
        self.entries(layout, db.research_projects, EXPERIENCE_FIELDS, "title", "Research project")
        layout.addWidget(label("What tools or methods do you know?", "heading"))
        for key, title, hint in SKILL_FIELDS:
            value = self.store.data(db.skills, f"profile-{key}").get("skills", "")
            self.skill_fields[key] = field(layout, title, line(value, hint))

    def entries(self, layout, table, fields, title_key, noun):
        layout.addWidget(label("Degrees" if noun == "Degree" else noun + "s", "eyebrow"))
        items = QListWidget()
        items.setMinimumHeight(84)
        items.setMaximumHeight(130)
        layout.addWidget(items)

        def refresh(chosen=None):
            items.clear()
            for record in self.store.rows(table, profile="main"):
                data = record["data"]
                caption = data.get(title_key) or data.get("name") or noun
                subtitle = data.get("school") or data.get("organization") or data.get("kind")
                item = list_item(items, f"{caption} · {subtitle}" if subtitle else str(caption), record)
                if record["id"] == chosen:
                    items.setCurrentItem(item)
            if items.count() and not items.currentItem():
                items.setCurrentRow(0)
            update_actions()

        def edit(record=None):
            dialog = QDialog(self)
            dialog.setWindowTitle(f"{'Edit' if record else 'Add'} {noun.lower()}")
            dialog.resize(570, 520)
            shell = QVBoxLayout(dialog)
            page = QWidget()
            form = QVBoxLayout(page)
            saved = record["data"] if record else {}
            fields_ui = {}
            for key, title in fields:
                value = str(saved.get(key) or "")
                widget = text_area(value, height=62) if key in {"details", "research", "challenges", "awards"} else line(value)
                fields_ui[key] = field(form, title, widget)
            shell.addWidget(scroll(page), 1)
            result = []

            def save():
                data = {**saved, **{key: self.read(widget) for key, widget in fields_ui.items()}}
                if not data[title_key]:
                    warning(dialog, f"Name this {noun.lower()} before saving it.")
                    return
                self.ensure_profile()
                if record:
                    ident = record["id"]
                    self.store.update(table, ident, data=data)
                    if data != saved:
                        supersede_profile_copy(self.store, ident)
                else:
                    ident = self.store.add(table, profile="main", data=data)
                if table is db.degrees and data.get("courses") != saved.get("courses", ""):
                    existing = {entry["title"]: entry["id"] for entry in self.store.rows(db.courses, degree=ident)}
                    courses = {name.strip() for name in data["courses"].replace("\n", ",").split(",") if name.strip()}
                    for name in existing.keys() - courses:
                        self.store.remove(db.courses, existing[name])
                    for name in sorted(courses - existing.keys()):
                        self.store.add(db.courses, degree=ident, title=name)
                result.append(ident)
                dialog.accept()

            shell.addLayout(row(button("Cancel", dialog.reject, "ghost"), None, button("Save entry", save, "primary")))
            if dialog.exec():
                refresh(result[0])

        def remove():
            record = current(items)
            if record and confirm(self, f"Remove this {noun.lower()}?", "This removes the entry from your saved profile."):
                self.store.remove(table, record["id"])
                for knowledge in self.store.rows(db.knowledge):
                    if knowledge["data"].get("imported_from") == record["id"]:
                        self.store.remove(db.knowledge, knowledge["id"])
                refresh()

        edit_button = button("Edit", lambda: edit(current(items)), "ghost")
        remove_button = button("Remove", remove, "ghost")
        layout.addLayout(row(button(f"Add {noun.lower()}", lambda: edit()), None, edit_button, remove_button))

        def update_actions(*_):
            enabled = current(items) is not None
            edit_button.setEnabled(enabled)
            remove_button.setEnabled(enabled)

        items.currentItemChanged.connect(update_actions)
        items.itemActivated.connect(lambda _: edit(current(items)))
        refresh()

    def documents(self, layout):
        layout.addWidget(label("Which documents may help your drafts?", "heading"))
        layout.addWidget(label("Add a CV, transcript, prior draft, or another supporting file. "
                               "Choose which files to include when drafting.", "muted", True))
        layout.addWidget(DocumentLibrary(self.store, self.credentials))

    def style(self, layout):
        layout.addWidget(label("How should your writing sound?", "heading"))
        self.answer(layout, "language", "Preferred writing language", "E.g. English")
        dialect = QComboBox()
        dialect.addItems(["", "British English", "American English", "Canadian English", "No preference"])
        dialect.setEditable(True)
        dialect.setCurrentText(str(self.saved.get("dialect") or ""))
        self.fields["dialect"] = field(layout, "English spelling preference", dialect)
        current_style = self.store.data(db.styles, "current")
        self.preferences = field(layout, "Writing preferences", line(current_style.get("explicit_preferences", ""),
                                                                    "E.g. direct prose and short introductions."))
        self.prompt_index = 0
        self.prompt = label(SAMPLE_PROMPTS[self.prompt_index], "muted", True)

        def other_prompt():
            self.prompt_index = (self.prompt_index + 1) % len(SAMPLE_PROMPTS)
            self.prompt.setText(SAMPLE_PROMPTS[self.prompt_index])

        layout.addLayout(row(self.prompt, None, button("Another prompt", other_prompt, "ghost")))
        self.sample = field(layout, "Optional writing sample", text_area(placeholder="Paste or write in your own voice.", height=114))
        self.authorship = QComboBox()
        for title, value in (("I wrote it", "user"), ("AI-assisted", "ai"), ("Unsure", "unknown")):
            self.authorship.addItem(title, value)
        layout.addLayout(row(self.authorship, button("Save sample", self.save_sample), None))
        self.sample_status = label(f"{len(self.store.rows(db.samples))} saved writing sample(s)", "muted")
        layout.addWidget(self.sample_status)

    @staticmethod
    def read(widget):
        if isinstance(widget, QComboBox):
            return widget.currentText().strip()
        return (widget.toPlainText() if hasattr(widget, "toPlainText") else widget.text()).strip()

    def ensure_profile(self):
        if not self.store.get(db.profiles, "main"):
            self.store.save(db.profiles, "main", {})

    def save_sample(self):
        if text := self.sample.toPlainText().strip():
            ident = self.store.add(db.samples, text=text)
            self.store.save(db.settings, f"sample-origin-{ident}", {"origin": self.authorship.currentData()})
            self.sample.clear()
            refresh_style(self.store, self.preferences.text().strip())
            self.sample_status.setText(f"{len(self.store.rows(db.samples))} saved writing sample(s)")

    def persist(self, *, complete=False):
        previous = self.store.data(db.profiles, "main")
        profile = {**previous,
                   **{key: self.read(widget) for key, widget in self.fields.items()}}
        self.store.save(db.profiles, "main", profile)
        for key in ("discipline", "goals", "background", "role"):
            if profile.get(key, "") != previous.get(key, ""):
                supersede_profile_copy(self.store, f"profile-{key}")
        for key, widget in self.skill_fields.items():
            ident = f"profile-{key}"
            value = widget.text().strip()
            existing = self.store.get(db.skills, ident)
            if existing and value:
                self.store.update(db.skills, ident, data={**existing["data"], "skills": value})
                if value != existing["data"].get("skills"):
                    supersede_profile_copy(self.store, ident)
            elif existing:
                self.store.remove(db.skills, ident)
                for record in self.store.rows(db.knowledge):
                    if record["data"].get("imported_from") == ident:
                        self.store.remove(db.knowledge, record["id"])
            elif value:
                self.store.add(db.skills, id=ident, profile="main", data={"category": key, "skills": value})
        self.store.save(db.settings, "profile_sharing", {"drafts": self.share.isChecked()})
        preferences = self.preferences.text().strip()
        if preferences != self.store.data(db.styles, "current").get("explicit_preferences", ""):
            refresh_style(self.store, preferences)
        state = {**self.progress, "profile_step": self.tabs.currentIndex()}
        if complete:
            state["complete"] = True
        self.store.save(db.settings, "onboarding", state)
        self.progress = state

    def update_navigation(self, *_):
        index = self.tabs.currentIndex()
        self.back_button.setEnabled(index > 0)
        self.next_button.setVisible(index < self.tabs.count() - 1)

    def step(self, direction):
        if self.busy():
            return
        self.tabs.setCurrentIndex(self.tabs.currentIndex() + direction)
        self.persist()

    def busy(self):
        return any(getattr(widget, "jobs", []) for widget in self.findChildren(QWidget))

    def finish(self):
        if not self.busy():
            self.save_sample()
            self.persist(complete=True)
            self.accept()

    def skip(self):
        if not self.busy():
            self.persist(complete=True)
            self.reject()

    def reject(self):
        if not self.busy():
            super().reject()

    def closeEvent(self, event):
        if self.busy():
            event.ignore()
        else:
            super().closeEvent(event)
