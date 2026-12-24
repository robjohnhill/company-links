"""Name and postcode matching keys, as DuckDB SQL expressions.

Each function takes a SQL expression (usually a column) and returns a SQL
expression for its key, so a whole table is keyed in one set-based statement.
"""
from __future__ import annotations

# REQ-CH-019: suffix in the name -> short form.
_SUFFIXES = {
    "LTD": ("LIMITED", "LTD", "CYFYNGEDIG", "CYF"),
    "PLC": ("PUBLIC LIMITED COMPANY", "PLC", "CWMNI CYFYNGEDIG CYHOEDDUS", "CCC"),
    "LLP": ("LIMITED LIABILITY PARTNERSHIP", "LLP",
            "PARTNERIAETH ATEBOLRWYDD CYFYNGEDIG", "PAC"),
    "CIC": ("COMMUNITY INTEREST COMPANY", "CIC"),
    "LP": ("LIMITED PARTNERSHIP", "LP"),
}

# Unicode white space; RE2's \s alone is ASCII only.
_SPACE = r"\s\x{0B}\x{85}\p{Z}"


def name_key_sql(expr: str) -> str:
    """SQL for `name_key` (REQ-CH-018, REQ-CH-019)."""
    text = f"replace(upper({expr}), '&', ' AND ')"
    text = rf"regexp_replace({text}, '[\p{{Pd}}/]', ' ', 'g')"
    # Keep letters, combining marks, digits and white space.
    text = rf"regexp_replace({text}, '[^\p{{L}}\p{{M}}\p{{Nd}}{_SPACE}]', '', 'g')"
    words = (f"list_filter(string_split_regex({text}, '[{_SPACE}]+'), "
             "lambda word: word <> '' AND word <> 'THE')")
    joined = f"array_to_string({words}, ' ')"

    # Longest phrase first; only the first matching branch applies.
    pairs = sorted(((suffix, short) for short, suffixes in _SUFFIXES.items()
                    for suffix in suffixes),
                   key=lambda pair: -len(pair[0].split()))
    branches = " ".join(
        rf"WHEN regexp_matches(s, '(^| ){suffix}$') "
        rf"THEN regexp_replace(s, '(^| ){suffix}$', '\1{short}')"
        for suffix, short in pairs)
    # The one-item list names the cleaned text `s`, so it is computed once.
    return f"list_transform([{joined}], lambda s: CASE {branches} ELSE s END)[1]"


def postcode_key_sql(expr: str) -> str:
    """SQL for `postcode_key`; null if not a UK postcode (REQ-CH-020, REQ-CH-023)."""
    compact = f"upper(replace({expr}, ' ', ''))"
    return (
        f"list_transform([{compact}], lambda p: CASE WHEN regexp_full_match("
        "p, '[A-Z]{1,2}[0-9][A-Z0-9]?[0-9][A-Z]{2}') "
        r"THEN regexp_replace(p, '(.{3})$', ' \1') END)[1]"
    )
