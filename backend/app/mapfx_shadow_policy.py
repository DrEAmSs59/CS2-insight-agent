"""Opt-in, session-scoped shadow atlas settings. No direct filesystem writes."""
import re


SETTING = "lb_dynamic_shadow_resolution_base_cmp_shadowmapsize"
MANAGED_LINE = f'"{SETTING}" "true" // CS2 Insight MapFX dynamic shadows'


def apply_policy(text: str, *, enabled: bool = False, managed: bool = True) -> str:
    """Let the engine respect light shadow sizes for this session."""
    if enabled is False:
        return text
    if enabled is not True:
        raise ValueError("Shadow policy requires a boolean opt-in")
    if SETTING in text.lower():
        raise ValueError("Shadow size policy already present")

    # Only accept the known multi-line layout. Keep all other bytes intact.
    headers = list(re.finditer(r'(?im)^[ \t]*(?:"ConVars"|ConVars)(?=[\s{])', text))
    blocks = list(re.finditer(
        r'(?im)^([ \t]+)(?:"ConVars"|ConVars)[ \t]*(\r?\n)\1\{[ \t]*(?=\r?\n)', text
    ))
    if len(headers) != 1 or len(blocks) != 1:
        raise ValueError("Expected a single stock ConVars block")
    block = blocks[0]
    indent, newline = block.groups()
    depth = 0
    closed = False
    for brace in re.finditer(r'(?m)^[ \t]*([{}])[ \t]*\r?$', text):
        if block.start() < brace.start() < block.end() and depth != 1:
            raise ValueError("ConVars must be a direct child of GameInfo")
        depth += 1 if brace[1] == "{" else -1
        if depth < 0:
            raise ValueError("Unbalanced GameInfo")
        if brace.start() >= block.end() and depth == 1 and brace[1] == "}":
            closed = True
    if depth or not closed:
        raise ValueError("Incomplete GameInfo")
    value = MANAGED_LINE if managed else f'"{SETTING}" "true"'
    return text[:block.end()] + newline + indent * 2 + value + text[block.end():]
