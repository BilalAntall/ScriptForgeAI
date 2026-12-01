import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="session")
def qt():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])
