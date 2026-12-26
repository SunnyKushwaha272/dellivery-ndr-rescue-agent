import re

PHONE_RE = re.compile(r'(?<!\d)(?:\+?91[- ]?)?[6-9]\d{9}(?!\d)')
EMAIL_RE = re.compile(r'\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b')
PIN_RE = re.compile(r'(?<!\d)\d{6}(?!\d)')


def mask_for_llm(text: str) -> str:
    """Remove direct identifiers before any optional third-party LLM call."""
    # Anything that looks like an address is withheld completely.
    if PIN_RE.search(text or '') or re.search(
            r'(?i)\b(flat|house|plot|road|street|nagar|colony|sector|apartments?|near|lane|gali)\b|पता|मकान|गली|सड़क|முகவரி|தெரு|வீடு', text or ''):
        return '[ADDRESS MESSAGE]'
    text = re.sub(r'(?i)\b(my name is|i am|mera naam|मेरा नाम|என் பெயர்)\s+\S+(\s+\S+)?', r'\1 [NAME]', text or '')
    value = PHONE_RE.sub('[PHONE]', text or '')
    value = EMAIL_RE.sub('[EMAIL]', value)
    value = PIN_RE.sub('[PINCODE]', value)
    # Address-like fragments are removed conservatively.
    value = re.sub(r'(?i)\b(flat|house|h\.?no\.?|plot|door\s*no\.?)\s*[\w/-]+(?:[ ,]+[\w/-]+){0,5}', '[ADDRESS]', value)
    return value


def contains_abuse(text: str) -> bool:
    terms = ('idiot', 'useless', 'stupid', 'shut up', 'abuse')
    return any(term in (text or '').lower() for term in terms)
