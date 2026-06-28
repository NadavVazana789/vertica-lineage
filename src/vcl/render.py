from __future__ import annotations
import re

# Only the dot form {{ params.KEY }} (optional inner whitespace) is supported.
_PARAM_RE = re.compile(r"\{\{\s*params\.(\w+)\s*\}\}")


def render_params(text: str, params: dict) -> tuple[str, list[str]]:
    """Substitute {{ params.KEY }} from `params`. A KEY absent from `params` is
    left verbatim and recorded in the returned missing-keys list (deduped,
    first-seen order). `:binds` and all other text are untouched."""
    missing: list[str] = []

    def repl(m: re.Match) -> str:
        key = m.group(1)
        if key in params:
            return str(params[key])
        if key not in missing:
            missing.append(key)
        return m.group(0)

    return _PARAM_RE.sub(repl, text), missing
