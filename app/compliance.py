import re


def check_document(text, brief):
    from app.content import words

    rows = []

    def add(name, status, detail, *, blocking=False):
        rows.append(dict(name=name, status=status, detail=detail, blocking=blocking))

    def normalized(value):
        return " ".join(re.findall(r"\w+", str(value).casefold()))

    plain = re.sub(r"(?m)^\s{0,3}#{1,6}[ \t]+", "", text)
    plain = re.sub(r"\[([^\]]+)\]\([^\n)]+\)", r"\1", plain)
    plain = re.sub(r"(\*\*|__|[`])", "", plain)
    for key, name, count in (("word_limit", "Word limit", len(words(plain))),
                             ("character_limit", "Character limit", len(plain))):
        limit = str(brief.get(key) or "")
        if limit.isascii() and limit.isdigit() and 0 < len(limit) <= 7 and int(limit) > 0:
            maximum = int(limit)
            add(name, "pass" if count <= maximum else "fail",
                f"{count} / {maximum}" if count <= maximum else f"{name} exceeded ({count} / {maximum}).",
                blocking=True)
    headings = {normalized(caption) for caption in re.findall(r"(?m)^\s{0,3}#{1,6}\s+([^\n]+)", text)}
    for caption in str(brief.get("required_headings") or "").splitlines():
        title = normalized(caption)
        if title:
            found = title in headings
            add(f"Heading · {caption}", "pass" if found else "fail",
                "Heading present." if found else f"Missing required Markdown heading ‘{caption}’.", blocking=True)
    body = f" {normalized(plain)} "
    for key, name in (("organization", "Institution or organisation"), ("programme", "Programme"),
                      ("supervisors", "Supervisor"), ("intake", "Intake")):
        value = normalized(brief.get(key) or "")
        if value:
            found = f" {value} " in body
            add(name, "pass" if found else "review", "Exact target wording found. Check any other mentions."
                if found else "Exact target wording was not found. Check whether it is needed.")
    for question in str(brief.get("required_questions") or "").splitlines():
        if question.strip():
            add("Required question", "review", question.strip())
    for key, name in (("formatting", "Formatting"), ("instructions", "Original instructions"),
                      ("ai_policy", "Institution AI policy")):
        value = str(brief.get(key) or "").strip()
        if value:
            add(name, "review", value)
    return rows


def failures(rows):
    return [row["detail"] for row in rows if row["status"] == "fail" and row["blocking"]]


def suggest_requirements(instructions):
    """Extract only explicit cues. Programmes often phrase requirements differently."""
    suggestions = {}
    marker = r"(?:maximum(?:\s+of)?|up\s+to|at\s+most|no\s+more\s+than|limit\s+(?:of|is)|not\s+exceed)"
    for noun, key in (("words", "word_limit"), ("characters", "character_limit")):
        match = re.search(rf"(?i){marker}\s*[: ]*([\d,]+)\s*{noun}\b", instructions)
        if match is None:
            match = re.search(rf"(?i){noun[:-1]}\s+limit\s*(?::|of|is)\s*([\d,]+)", instructions)
        if match:
            raw = match[1].replace(",", "")
            if raw.isascii() and raw.isdigit() and len(raw) <= 7 and int(raw):
                suggestions[key] = raw
    for title, key in (("required headings", "required_headings"), ("required sections", "required_headings")):
        match = re.search(rf"(?im)^\s*{title}\s*:\s*([^\n]+)", instructions)
        if match:
            suggestions[key] = "\n".join(part.strip() for part in re.split(r"[;,]", match[1]) if part.strip())
    policy = [line.strip() for line in instructions.splitlines()
              if re.search(r"\b(?:generative AI|AI assistance|artificial intelligence|AI tools)\b", line, re.I)]
    if policy:
        suggestions["ai_policy"] = "\n".join(policy)[:1000]
    return suggestions
