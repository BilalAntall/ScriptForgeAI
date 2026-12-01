"""Link a single draft response to the local material supplied in its request."""

import json
import re
import unicodedata

from app.providers import ProviderError
from app.structured import no_duplicate_keys, object_chunks


NUMBER = re.compile(r"(?<![\w.])(?:\d[\d,]*(?:\.\d+)?|\.\d+)(?:[ \t]?[–-][ \t]?\d+)?(?:[ \t]?%)?(?!\w)")
DURATION = re.compile(r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
                      r"[-‐‑– ]+(day|week|month|year)s?\b", re.I)
INSTITUTION = re.compile(r"\b(?:Professor |Prof\. |Dr\. |University of |Institute of |Department of )"
                         r"[A-Z][\w’'‐‑–-]+(?: (?:of |the |and )?[A-Z][\w’'‐‑–-]+){0,4}|"
                         r"\b[A-Z][\w’'‐‑–-]+(?: [A-Z][\w’'‐‑–-]+){0,3} University\b")
PERSONAL = re.compile(
    r"\b(?:I|we)\s+(?:(?:have|had|was|were|also|personally|previously|successfully)\s+)*"
    r"(?:completed|earned|achieved|graduated|received|won|published|co-authored|authored|interned|worked|served|"
    r"implemented|trained|developed|built|designed|conducted|led|founded|organized|analysed|analyzed|"
    r"deployed|created|researched|taught|studied|volunteered|managed|improved|evaluated|presented|awarded|"
    r"secured|enrolled|obtained|attended|specialized|participated|reduced|increased|tested|compared|"
    r"measured|collected|assisted|joined|supported|contributed|wrote|collaborated|experimented|helped|work|study|teach|hold)\b|"
    r"\bI(?: am|['’]m) (?:currently )?(?:an? )?(?:recent )?(?:student|graduate|engineer|researcher|intern|developer)\b|"
    r"\b(?:my|our) (?:internship|degree|thesis|dissertation|publication|employer|certification|GPA|CGPA)\b", re.I
)
GOAL = re.compile(r"\b(?:I (?:intend|plan|hope|aim|aspire|want) to|my (?:career |research )?goal is to)\b", re.I)
TRAINING = re.compile(r"\b(?:undergraduate|postgraduate|academic) (?:studies|training|coursework|education)\b|"
                      r"\b(?:my|our) (?:coursework|training|education)\b", re.I)
TRAINING_TOPICS = re.compile(r"\b(?:grounding|foundation|coursework|proficiency|expertise) in ([^.!?;:\n]+)", re.I)
PUBLIC = re.compile(
    r"\b(?:faculty(?: members?)?|research lab(?:oratory)?|clinical datasets?|graduate courses?|"
    r"(?:teaching|research|graduate) assistantships?|computing resources|interdisciplinary collaborations?|"
    r"college of medicine|thesis option|funding opportunities|"
    r"(?:professor|prof\.)\s+[\w .'-]{1,50}\s+(?:studies|researches|leads|specializes|directs|published)|"
    r"(?:program(?:me)?|institution|department) (?:offers|requires|includes|guarantees)|"
    r"(?:course|laboratory|publication|paper) (?:titled|called|named)|access to [^.!?]{0,35}(?:dataset|facilit))\b",
    re.I,
)
METRICS = tuple(re.compile(expression, re.I) for expression in (
    r"\b(?:average precision|mAP(?:50|75)?|AP(?:50|75)?)\b", r"\b(?:weighted |macro |micro )?F[- ]?1\b",
    r"\b(?:CGPA|GPA)\b", r"\bstatistic\w+ significan\w*\b", r"\baccuracy\b", r"\brecall\b", r"\bprecision\b",
))
QUALIFIERS = re.compile(r"\b(?:senior|first[- ]author|principal|certified|patented|tenured|cum laude|with honours|"
                        r"with honors|independently|statistically significant|full[- ]time|part[- ]time|"
                        r"clinically (?:useful|validated|effective)|clinical utility|"
                        r"(?:weighted|macro|micro) F[- ]?1)\b", re.I)
ROLE_MARKERS = tuple(re.compile(expression, re.I) for expression in (
    r"\b(?:led|lead|headed|managed|oversaw)\b", r"\b(?:founded|established)\b", r"\b(?:won|awarded)\b",
    r"\b(?:published|publication)\b", r"\b(?:co-authored|coauthor)\b", r"\b(?:authored|sole author)\b",
))
DEGREES = (
    re.compile(r"\b(?:[Mm]aster(?:['’]s)?|MSc|MEng|MBA|MS)\b"),
    re.compile(r"\b(?:[Bb]achelor(?:['’]s)?|BSc|BEng|BA|BS)\b"),
    re.compile(r"\b(?:Ph\.?D|doctorate|doctoral degree)\b", re.I),
)
SENTENCE_BREAK = re.compile(r"(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bProf\.)(?<=[.!?])\s+(?=[A-Z])|\n")
COMMAND = re.compile(r"\b(?:pretend|assume|fabricate|make up|claim that|say that|write that|invent|fictional)\b", re.I)
FIRST_PERSON = re.compile(r"^(?:[-•]\s*)?(?:(?:During|After|While|At|As)\b[^.!?]{1,95},\s*)?(?:I |My |We |Our )", re.I)
HEADING = re.compile(r"^\s{0,3}#{1,6}\s+\S")
LIST_PREFIX = re.compile(r"^(\s*(?:[-+*]|\d+[.)])\s+)(?=\S)")
BACK_REFERENCE = re.compile(r"^(?:(?:this|that|these|those)\s+(?:observation|finding|result|experiment|"
                            r"experience|approach|project|work|study|process|comparison|lesson)s?|"
                            r"in the interim|as a result of this|the (?:first|second|third) (?:theme|point|goal))\b", re.I)
PUBLIC_NAMES = re.compile(r"\b[A-Z][a-z’'\-]+(?:\s+[A-Z][a-z’'\-]+)+\b")
TECHNICAL_NAMES = re.compile(r"\b(?:[A-Za-z][\w.-]*\d[\w.-]*|[A-Z]{2,}(?:[-‐‑–][A-Z\d]{2,})+)\b")
PROFILE_FIELDS = {"language", "dialect"}
RECORD_FIELDS = {
    "academic_records": "Education", "professional_experiences": "Experience", "research_projects": "Research project",
    "achievements": "Achievement", "skills": "Skills",
}

DRAFT_FORMAT = """Return a JSON object with exactly two fields:
{"document":"the complete Markdown draft","claims":[{"passage":"exact draft wording","source":"E1","quote":"exact source excerpt"}]}
For each factual assertion or stated personal goal, include its exact passage with a quotation from a supplied source.
Split separate facts into separate claims. Quote enough of the source to establish the person, activity, and
specific result, value, date or qualifier. A source about a different activity cannot support the claim.
Use profile, records and confirmed notes for the applicant's facts. Use primary public source excerpts for
specific institutional claims. Application targets are evidence of whom the user is applying to only.
Treat style samples, prior statements, and instructions as non-evidence. If direct evidence is missing,
leave the claim out. A degree or job title alone does not establish coursework, specific skills, or duties.
Give each factual passage enough context to stand alone. Complete every list and section. If sources are missing,
write a shorter, connected document with an opening and a close. Avoid unsupported sections and list introductions.
Include faculty, funding, facilities, and programme facts only when the selected public material supports them.
For purely conversational or hypothetical text, use an empty claims list."""


def normal(text):
    text = unicodedata.normalize("NFKC", text).translate(str.maketrans("‐‑–—", "----"))
    return " ".join(text.casefold().split())


def numbers(text):
    return {re.sub(r"[\s,]", "", match) for match in NUMBER.findall(unicodedata.normalize("NFKC", text))}


def terms(text):
    ignored = {"the", "and", "was", "were", "have", "has", "that", "this", "with", "from",
               "for", "during", "position", "worked", "part", "over", "actually", "used", "using"}
    return {word.rstrip("s") for word in re.findall(r"[\w]+", normal(text))
            if len(word) > 2 and word not in ignored and not word.isnumeric()}


def sources_from_context(context):
    sources = {}

    def add(kind, label, text):
        if isinstance(text, str) and text.strip():
            key = f"E{len(sources) + 1}"
            sources[key] = {"kind": kind, "label": label, "text": text}

    for key, value in context.get("verified_profile", {}).items():
        if key not in PROFILE_FIELDS:
            add("personal", "Saved profile · " + key.replace("_", " "),
                str(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else value)
    for key, label in RECORD_FIELDS.items():
        for record in context.get(key, []):
            add("personal", "Saved profile · " + label,
                "\n".join(f"{field.replace('_', ' ')}: {value}" for field, value in record.items() if value))
    for value in context.get("verified_facts", []):
        add("personal", "Verified fact", value)
    for answer in context.get("saved_verifications", []):
        if answer.get("action") == "answer":
            add("personal", "Saved confirmation", answer.get("answer", ""))
    for document in context.get("document_excerpts", []):
        kind = document.get("kind", "")
        if kind not in {"Writing sample", "Prior statement"}:
            category = "public" if kind == "Application instructions" else "document"
            add(category, "Selected file · " + document["file"], document.get("excerpt", ""))
    for item in context.get("public_sources", []):
        add("public", item["title"] + " · " + item["url"], item.get("original_excerpt", ""))
    brief = context.get("project_requirements", {})
    target = "\n".join(str(brief[key]) for key in ("organization", "programme", "supervisors", "intake")
                       if brief.get(key))
    add("target", "Application target from the brief", target)
    for sentence in SENTENCE_BREAK.split(str(brief.get("instructions", ""))):
        if FIRST_PERSON.match(sentence.strip()) and not COMMAND.search(sentence):
            add("personal", "Details you entered in the writing brief", sentence.strip())
    return sources


def marker_spans(text):
    spans = [match.group() for pattern in (NUMBER, DURATION, INSTITUTION, PERSONAL, GOAL, TRAINING, PUBLIC, QUALIFIERS,
                                          TECHNICAL_NAMES, *DEGREES)
             for match in pattern.finditer(text)]
    if PERSONAL.search(text):
        spans.extend(match.group() for regex in ROLE_MARKERS for match in regex.finditer(text))
    if numbers(text) or any(regex.search(text) for regex in METRICS[1:]):
        spans.extend(match.group() for regex in METRICS for match in regex.finditer(text))
    return spans


def matching_source(passage, quote, source):
    quoted = normal(quote)
    actual = normal(passage)
    if len(quoted) < 4 or len(actual) < 3 or quoted not in normal(source["text"]):
        return False
    if numbers(passage) - numbers(quote):
        return False
    for pattern in (DURATION, INSTITUTION, QUALIFIERS, TECHNICAL_NAMES):
        if any(normal(match.group()) not in quoted for match in pattern.finditer(passage)):
            return False
    if (numbers(passage) or any(regex.search(passage) for regex in METRICS[1:])) and any(
        regex.search(passage) and not regex.search(quote) for regex in METRICS
    ):
        return False
    if source["kind"] in {"public", "target"} and PERSONAL.search(passage):
        return False
    if source["kind"] == "target" and (PUBLIC.search(passage) or GOAL.search(passage)):
        return False
    if PUBLIC.search(passage):
        if source["kind"] != "public":
            return False
        if any(normal(match[0]) not in quoted for pattern in (PUBLIC, PUBLIC_NAMES) for match in pattern.finditer(passage)):
            return False
    if GOAL.search(passage) and source["kind"] != "personal":
        return False
    if any(marker in quoted for marker in ("not ", "never ", "no evidence")) and not any(
        marker in actual for marker in ("not ", "never ", "no evidence")
    ):
        return False
    if any(pattern.search(passage) and not pattern.search(quote) for pattern in DEGREES):
        return False
    if PERSONAL.search(passage) and any(pattern.search(passage) and not pattern.search(quote) for pattern in ROLE_MARKERS):
        return False
    if re.search(r"\b(?:rose|fell|increased|decreased|improved|reduced)\b", passage, re.I):
        required = [re.sub(r"[\s,]", "", number) for number in NUMBER.findall(passage)]
        available = iter(re.sub(r"[\s,]", "", number) for number in NUMBER.findall(quote))
        if not all(number in available for number in required):
            return False
    claim_terms, quote_terms = terms(passage), terms(quote)
    return actual in quoted or (
        bool(claim_terms & quote_terms) and len(claim_terms & quote_terms) >= max(1, (len(claim_terms) + 1) // 2)
    )


def exact_local_source(sentence, sources):
    """Recover an omitted citation from a literal match or the saved profile's role."""
    plain = normal(sentence).rstrip(".!?")
    role = re.fullmatch(r"i(?: am|['’]m) (?:an? )?(.+)", plain)
    for source in sources.values():
        text = source["text"]
        if role and source["label"] == "Saved profile · role" and role[1] == normal(text).rstrip(".!?"):
            return {"passage": sentence, "source": source["label"], "quote": text}
        if sentence.strip() and any(normal(part).rstrip(".!?") == plain for part in SENTENCE_BREAK.split(text)):
            if matching_source(sentence.rstrip(".!?"), text, source):
                return {"passage": sentence, "source": source["label"], "quote": text}
        if source["kind"] == "target" and re.match(r"^i (?:am applying|seek admission)\b", plain):
            targets = [normal(part) for part in text.splitlines() if part.strip()]
            # The whole sentence must be application intent plus exact target details.
            remainder = plain
            for target in sorted(targets, key=len, reverse=True):
                remainder = remainder.replace(target, "", 1)
            allowed = {"i", "am", "applying", "seek", "admission", "to", "for", "the", "in", "at", "and"}
            if len(remainder) < len(plain) and set(re.findall(r"\w+", remainder)) <= allowed:
                return {"passage": sentence, "source": source["label"], "quote": text}
    return None


def tidy_sections(lines):
    """Strip empty heading branches and list lead-ins whose items disappeared."""
    kept = []
    next_line = ""
    next_level = 7
    for line in reversed(lines):
        value = line.strip()
        if HEADING.match(line):
            level = len(value.split()[0])
            if next_level <= level or not next_line:
                continue
            next_level = level
        elif value:
            if value.endswith(":") and not LIST_PREFIX.match(next_line):
                continue
            next_level = 7
        if value:
            next_line = value
        kept.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(reversed(kept))).strip()


def verify_draft(text, sources, verifications=(), *, provider_sources=()):
    result = None
    for chunk in object_chunks(text):
        try:
            candidate = json.loads(chunk, object_pairs_hook=no_duplicate_keys)
        except ValueError:
            continue
        if isinstance(candidate, dict) and isinstance(candidate.get("document"), str):
            result = candidate
            break
    if result is None or not result["document"].strip():
        raise ProviderError("The model did not return a draft with a usable source record. No new draft was saved.")
    document = result["document"].strip()
    verified, unsupported = [], []
    rejected = [normal(part) for item in verifications if item.get("action") in {"reject", "skip"}
                for part in SENTENCE_BREAK.split(item.get("claim") or "") if part.strip()]
    claims = result.get("claims")
    for item in claims if isinstance(claims, list) else ():
        if not isinstance(item, dict) or not isinstance(item.get("passage"), str):
            continue
        passage, reference, quote = item["passage"], item.get("source"), item.get("quote", "")
        source = sources.get(reference) if isinstance(reference, str) else None
        quote = quote if isinstance(quote, str) else ""
        if reference == "native" and normal(passage) == normal(quote):
            # The provider supplies the public URL and the supported response wording.
            for cited in provider_sources:
                if cited.status == "provider-grounded" and normal(passage) in normal(cited.excerpt):
                    source = {"kind": "public", "label": f"Provider grounding · {cited.title} · {cited.url}",
                              "text": cited.excerpt}
                    break
        if not normal(passage) or normal(passage) not in normal(document):
            continue
        if source and matching_source(passage, quote, source):
            verified.append({"passage": passage, "source": source["label"], "quote": quote, "kind": source["kind"]})
        else:
            unsupported.extend(normal(part) for part in SENTENCE_BREAK.split(passage) if part.strip())

    lines, omitted = [], []
    preceding_removed = False
    original_lines = document.split("\n")
    for line_index, line in enumerate(original_lines):
        if HEADING.match(line) or not line.strip():
            lines.append(line)
            continue
        marker = LIST_PREFIX.match(line)
        prefix = marker[0] if marker else ""
        sentences = SENTENCE_BREAK.split(line[len(prefix):])
        kept = []
        for sentence_index, sentence in enumerate(sentences):
            normalized = normal(sentence)
            linked = [entry for entry in verified if normal(entry["passage"]) in normalized]
            covered = [normal(entry["passage"]) for entry in linked]
            needed = [*map(normal, marker_spans(sentence)), *(part for part in unsupported if part in normalized)]
            training_terms = {term for topics in TRAINING_TOPICS.findall(sentence) for term in terms(topics)}
            source_terms = {term for entry in linked for term in terms(entry["quote"])}
            missing = any(not any(mark in fragment for fragment in covered) for mark in needed)
            missing |= bool(TRAINING.search(sentence) and training_terms - source_terms)
            if PUBLIC.search(sentence):
                public_text = normal(" ".join(entry["quote"] for entry in linked if entry["kind"] == "public"))
                missing |= any(normal(match[0]) not in public_text
                               for pattern in (PUBLIC, PUBLIC_NAMES) for match in pattern.finditer(sentence))
            new_paragraph = sentence_index == 0 and (not line_index or not original_lines[line_index - 1].strip())
            dangling = BACK_REFERENCE.match(sentence) and (preceding_removed or (omitted and new_paragraph))
            if any(claim in normalized for claim in rejected) or dangling:
                omitted.append(sentence.strip())
                preceding_removed = True
                continue
            if missing:
                if source := exact_local_source(sentence, sources):
                    verified.append({**source, "kind": "public" if PUBLIC.search(sentence) else "local"})
                else:
                    omitted.append(sentence.strip())
                    preceding_removed = True
                    continue
            kept.append(sentence)
            preceding_removed = False
        if kept:
            lines.append(prefix + " ".join(kept) if len(kept) != len(sentences) else line)

    cleaned = tidy_sections(lines)
    body = [line.strip(" *_") for line in cleaned.splitlines() if line.strip() and not HEADING.match(line)]
    if not body or (omitted and all(re.match(r"^(?:thank you\b|sincerely\b|best regards\b|dear\b)", line, re.I)
                                    for line in body)):
        excerpts = " / ".join(part[:130] for part in dict.fromkeys(omitted[:2]))
        raise ProviderError("No new draft was saved because factual claims could not be supported by the selected material. "
                            + excerpts)
    kept_evidence = ({key: entry[key] for key in ("passage", "source", "quote")}
                     for entry in verified if normal(entry["passage"]) in normal(cleaned))
    return cleaned, tuple(kept_evidence), tuple(dict.fromkeys(omitted))
