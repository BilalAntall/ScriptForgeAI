import re
from difflib import SequenceMatcher
from uuid import uuid4


def segments(text):
    """Keep Markdown paragraph boundaries and surrounding whitespace verbatim."""
    return re.split(r"(\n[ \t]*\n(?:[ \t]*\n)*)", text)


def paragraph_ids(text, parent_text="", parent_ids=None):
    before, after = segments(parent_text)[::2], segments(text)[::2]
    parent_ids = parent_ids or []
    ids = [uuid4().hex[:12] for _ in after]
    for op, start, stop, left, right in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if op == "equal" or (op == "replace" and stop - start == right - left):
            for offset in range(min(right - left, len(parent_ids) - start)):
                ids[left + offset] = parent_ids[start + offset]
    return ids
