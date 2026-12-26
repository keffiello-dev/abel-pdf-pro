"""Volledige opslag: bladwijzers, bijlagen, paginalabels en beveiliging blijven behouden.

Een PDF opnieuw opbouwen uit losse pagina's (insert_pdf) laat alles weg wat niet aan een pagina hangt.
Hier wordt daarom het hele document weggeschreven en daarna pas opgeschoond, op een aparte kopie,
zodat het geopende document niet verandert.
"""
# SPDX-License-Identifier: AGPL-3.0-or-later
import os
import tempfile
from contextlib import contextmanager
import fitz


@contextmanager
def full_copy(doc, folder=None):
    """Een losse, onbeveiligde werkkopie van het hele document."""
    fd, path = tempfile.mkstemp(prefix=".abel-", suffix=".pdf", dir=folder)
    os.close(fd)
    copy = None
    try:
        doc.save(path, garbage=0, deflate=False, no_new_id=True, encryption=fitz.PDF_ENCRYPT_NONE)
        copy = fitz.open(path)
        yield copy
    finally:
        if copy is not None and not copy.is_closed:
            copy.close()
        if os.path.exists(path):
            os.unlink(path)


def write(doc, target, password=None, metadata=None):
    """Schrijf het hele document naar target; met wachtwoord blijft het resultaat beveiligd."""
    with full_copy(doc) as copy:
        if metadata is not None:
            copy.set_metadata(metadata)
        options = {"garbage": 4, "deflate": True}
        if password:
            options.update(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw=password, user_pw=password)
        copy.save(target, **options)


def reopen(path, password=None):
    """Open een zojuist geschreven bestand en ontgrendel het met hetzelfde wachtwoord."""
    doc = fitz.open(path)
    if doc.needs_pass and not (password and doc.authenticate(password)):
        doc.close()
        raise RuntimeError("De opgeslagen PDF kon niet met het wachtwoord worden geopend.")
    return doc
