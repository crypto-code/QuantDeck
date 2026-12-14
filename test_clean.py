import os
from posixpath import isdir
import unicodedata

# Mapping of common problematic Unicode characters -> ASCII equivalents
REPLACEMENTS = {
    # Quotes
    "\u2018": "'",
    "\u2019": "'",
    "\u201a": "'",
    "\u201b": "'",
    "\u2032": "'",
    "\u2035": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u201e": '"',
    "\u201f": '"',
    "\u2033": '"',
    "\u2036": '"',
    # Dashes & hyphens
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2015": "-",
    "\u2212": "-",
    "─": "-",
    "└": "|",
    "├": "|",
    # Ellipsis
    "\u2026": "...",
    # Spaces & invisible chars
    "\u00a0": " ",  # non-breaking space
    "\u2000": " ",
    "\u2001": " ",
    "\u2002": " ",
    "\u2003": " ",
    "\u2004": " ",
    "\u2005": " ",
    "\u2006": " ",
    "\u2007": " ",
    "\u2008": " ",
    "\u2009": " ",
    "\u200a": " ",
    "\u202f": " ",
    "\u205f": " ",
    "\u3000": " ",
    "\u200b": "",  # zero-width space
    "\u200c": "",
    "\ufeff": "",
    # Bullets & symbols
    "\u2022": "*",
    "\u2023": "*",
    "\u2043": "*",
    "\u25e6": "*",
    "\u2219": "*",
    # Arrows
    "\u2190": "<-",
    "\u2192": "->",
    "\u2194": "<->",
    "\u21d0": "<=",
    "\u21d2": "=>",
    "\u21d4": "<=>",
    # Math-ish symbols
    "\u00d7": "x",
    "\u2715": "x",
    "\u00f7": "/",
    "\u2260": "!=",
    "\u2264": "<=",
    "\u2265": ">=",
    "\u2248": "~=",
    "\u221e": "infinity",
    # Currency
    "\u20ac": "EUR",
    "\u00a3": "GBP",
    "\u00a5": "JPY",
    "\u20b9": "INR",
    "\u0024": "$",
    # Misc
    "\u00b0": " deg ",
    "\u2122": "TM",
    "\u00ae": "(R)",
    "\u00a9": "(C)",
    # Fractions
    "\u00bc": "1/4",
    "\u00bd": "1/2",
    "\u00be": "3/4",
}


def normalize_text(text):
    # Apply manual replacements
    for bad, good in REPLACEMENTS.items():
        text = text.replace(bad, good)

    # Normalize but KEEP Unicode (including emojis)
    normalized = unicodedata.normalize("NFKC", text)

    return normalized


def is_text_file(filepath):
    if (
        "node_module" in filepath
        or filepath.endswith(".json")
        or "sop-viewer" in filepath
    ):
        return False
    if filepath.endswith(".md") or filepath.endswith(".py") or filepath.endswith(".sh"):
        return True
    try:
        with open(filepath, "rb") as f:
            chunk = f.read(1024)
        return b"\x00" not in chunk
    except:
        return False


def process_file(filepath):
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()

        cleaned = normalize_text(content)

        if cleaned != content:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(cleaned)
            print(f"Cleaned: {filepath}")
        else:
            pass
            # print(f"No changes: {filepath}")

    except Exception as e:
        pass
        # print(f"Skipped (error): {filepath} -> {e}")


def process_folder(folder_path):
    if os.path.isdir(folder_path):
        for root, _, files in os.walk(folder_path):
            for name in files:
                filepath = os.path.join(root, name)
                if is_text_file(filepath):
                    process_file(filepath)
                else:
                    pass
                    # print(f"Skipped (binary): {filepath}")
    else:
        filepath = folder_path
        if is_text_file(filepath):
            process_file(filepath)


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        print("Usage: python test_clean.py <folder_path>")
        sys.exit(1)

    folder = sys.argv[1]
    process_folder(folder)
