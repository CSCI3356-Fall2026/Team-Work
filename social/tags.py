import re


HASHTAG_PATTERN = re.compile(r"(?<![\w#])#(\w{1,50})(?!\w)", re.UNICODE)


def extract_hashtags(text):
    """Return unique, case-insensitive hashtags in their order of appearance."""
    return list(dict.fromkeys(match.casefold() for match in HASHTAG_PATTERN.findall(text)))
