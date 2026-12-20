"""Hilfen für Text aus Formularen"""


def to_lf(value: str) -> str:
    """Browser senden Textfelder mit CRLF (HTML-Standard), SSH und Ansible erwarten LF"""
    return (value or "").replace("\r\n", "\n").replace("\r", "\n")
