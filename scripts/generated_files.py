"""Require repository-generated files to identify their ownership in the path."""

from pathlib import Path
import re

# Package managers and Next.js require these conventional filenames.
STANDARD_NAMES = {"pnpm-lock.yaml", "services/operations/uv.lock", "services/web/next-env.d.ts"}
COMMENT = re.compile(r"^(?://|#|/\*+|\*)")
GENERATED_HEADER = re.compile(r"^(?:Code )?[Gg]enerated (?:by|from)\b")


def has_generated_header(source):
    if source.startswith('"""Generated plain published'):
        return True
    for line in source.splitlines()[:5]:
        prefix = COMMENT.match(line)
        if prefix:
            text = line[prefix.end() :].lstrip()
            if GENERATED_HEADER.match(text) or "DO NOT EDIT" in text:
                return True
    return False


def clear_location(path):
    path = Path(path)
    return "generated" in path.name or "generated" in path.parts[:-1]


def violation(path, source, classified=False):
    """Check classified outputs and recognise generated headers outside the inventory."""
    generated = classified or has_generated_header(source)
    if (
        generated
        and "generated" in Path(path).parts[:-1]
        and re.search(r"(^|[_.-])generated([_.-]|$)", Path(path).name)
    ):
        return "generated folder already identifies ownership; remove the redundant filename marker"
    if generated and path not in STANDARD_NAMES and not clear_location(path):
        return "generated file must have 'generated' in its filename or live under a 'generated' folder"
    return None
