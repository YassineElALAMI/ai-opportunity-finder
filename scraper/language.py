"""Keep readable offers, including non-English ads that explicitly allow English work."""
import re

from langdetect import DetectorFactory, LangDetectException, detect

DetectorFactory.seed = 0
ALLOWED = {"ar", "de", "en", "fr", "sv"}
ENGLISH_WORK = re.compile(
    r"\b(?:english (?:is (?:the )?(?:working|official) language|is sufficient|only)"
    r"|working language (?:is|:)?\s*english|work(?:ing)? in english"
    r"|english[- ]speaking (?:team|environment))\b", re.I)


def language_allowed(title, description):
    sample = " ".join((title or "", (description or "")[:1600])).strip()
    if not sample:
        return False
    if ENGLISH_WORK.search(sample):
        return True
    letters = sum(char.isalpha() for char in sample)
    if letters < 35:
        return True  # Too little text to classify reliably.
    try:
        return detect(sample) in ALLOWED
    except LangDetectException:
        return True
