"""Languages by their codes, as YouTube uses them, and by their names, as people do."""

import re

ANY = "any"  # whatever is spoken
DEFAULT = "en"
NAMES = {
    "af": "Afrikaans", "am": "Amharic", "ar": "Arabic", "as": "Assamese", "az": "Azerbaijani", "be": "Belarusian", "bg": "Bulgarian", "bn": "Bangla", "ca": "Catalan",
    "cs": "Czech", "da": "Danish", "de": "German", "el": "Greek", "en": "English", "es": "Spanish", "et": "Estonian", "eu": "Basque", "fa": "Persian", "fi": "Finnish",
    "fil": "Filipino", "fr": "French", "gl": "Galician", "gu": "Gujarati", "he": "Hebrew", "hi": "Hindi", "hr": "Croatian", "hu": "Hungarian", "hy": "Armenian",
    "id": "Indonesian", "is": "Icelandic", "it": "Italian", "ja": "Japanese", "ka": "Georgian", "kk": "Kazakh", "km": "Khmer", "kn": "Kannada", "ko": "Korean", "lt": "Lithuanian",
    "lv": "Latvian", "mk": "Macedonian", "ml": "Malayalam", "mn": "Mongolian", "mr": "Marathi", "ms": "Malay", "my": "Burmese", "ne": "Nepali", "nl": "Dutch", "no": "Norwegian",
    "or": "Odia", "pa": "Punjabi", "pl": "Polish", "pt": "Portuguese", "ro": "Romanian", "ru": "Russian", "sa": "Sanskrit", "sd": "Sindhi", "si": "Sinhala", "sk": "Slovak",
    "sl": "Slovenian", "sq": "Albanian", "sr": "Serbian", "sv": "Swedish", "sw": "Swahili", "ta": "Tamil", "te": "Telugu", "th": "Thai", "tr": "Turkish", "uk": "Ukrainian",
    "ur": "Urdu", "uz": "Uzbek", "vi": "Vietnamese", "zh": "Chinese", "zu": "Zulu",
}
_OLD = {"iw": "he", "in": "id", "ji": "yi", "nb": "no", "nn": "no", "tl": "fil"}  # YouTube still says iw for Hebrew
_CODES = {name.casefold(): code for code, name in NAMES.items()} | {"bengali": "bn"}


def base(code: str) -> str:
    """en-US, en-orig and en-eEY6OEpapPo are all en."""
    short = code.strip().lower().replace("_", "-").split("-")[0]
    return _OLD.get(short, short)


def code_of(said: str | None) -> str | None:
    """From what somebody types, or from the name YouTube gives: en, en-GB, English, any."""
    said = (said or "").strip()
    if found := _CODES.get(said.casefold()):
        return found
    return base(said) if said.casefold() == ANY or re.fullmatch(r"[A-Za-z]{2,3}(?:[-_][\w-]+)?", said) else None


def name_of(code: str | None) -> str | None:
    return NAMES.get(base(code), code) if code else None
