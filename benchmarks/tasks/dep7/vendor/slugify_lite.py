"""slugify-lite 2.0 (vendored): slugify(text, separator='-'), accents transliterated."""

import unicodedata


def slugify(text, separator="-", /):  # 2.0: keyword arguments removed
    normalised = unicodedata.normalize("NFKD", text)
    ascii_text = normalised.encode("ascii", "ignore").decode("ascii")
    out = []
    for ch in ascii_text.lower():
        if ch.isalnum():
            out.append(ch)
        elif ch in " _-":
            if out and out[-1] != separator:
                out.append(separator)
    return "".join(out).strip(separator)
