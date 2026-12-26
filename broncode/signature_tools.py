"""Embedded PDF signatures. Verification never downloads trust or revocation data."""
from dataclasses import dataclass
from pathlib import Path
import importlib.util
import os
import tempfile
import fitz

class SignatureDependencyError(RuntimeError):
    pass

# Cryptographic integration must pass signing, tamper and trust tests before release.
CRYPTO_BACKEND_VERIFIED=False

@dataclass(frozen=True)
class SignatureReport:
    field_name: str
    integrity: str
    trust: str
    modified_after_signing: bool
    detail: str

def signature_backend_available():
    return CRYPTO_BACKEND_VERIFIED and importlib.util.find_spec('pyhanko') is not None

def _require_backend():
    if not signature_backend_available():
        raise SignatureDependencyError('Certificaatondertekening en cryptografische verificatie zijn niet beschikbaar in deze uitgave: de pyHanko-integratie is nog niet cryptografisch getest. PDF-structuurcontrole bewijst geen geldige handtekening.')

def inspect_signatures(pdf_path):
    """Without the crypto backend, detect signature objects but report unknown integrity."""
    if signature_backend_available():
        return _verify_with_backend(pdf_path)
    reports=[]
    size=Path(pdf_path).stat().st_size
    with fitz.open(pdf_path) as doc:
        if doc.needs_pass:raise ValueError('Beveiligde PDF: ontgrendel eerst een kopie voor de structuurcontrole.')
        for xref in range(1,doc.xref_length()):
            kind, value=doc.xref_get_key(xref,'ByteRange')
            contents_kind,_=doc.xref_get_key(xref,'Contents')
            if kind!='array' or contents_kind=='null': continue
            try:
                numbers=[int(n) for n in value.strip('[]').split()]
                changed=len(numbers)!=4 or numbers[0]!=0 or numbers[2]+numbers[3]!=size
            except (ValueError,IndexError): changed=True
            reports.append(SignatureReport(f'PDF-object {xref}','unknown','not_evaluated',changed,
                'Alleen PDF-structuur gedetecteerd. Cryptografische integriteit en certificaatvertrouwen zijn niet gecontroleerd; pyHanko ontbreekt.'))
    return reports

def _verify_with_backend(pdf_path):
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext
    reports=[]
    with open(pdf_path,'rb') as stream:
        reader=PdfFileReader(stream)
        for signature in reader.embedded_signatures:
            try:
                context=ValidationContext(trust_roots=[],allow_fetching=False,revocation_mode='soft-fail')
                status=validate_pdf_signature(signature,signer_validation_context=context)
                integrity='valid' if status.intact and status.valid else 'invalid'
                changed=getattr(status.coverage,'name','')!='ENTIRE_FILE'
                reports.append(SignatureReport(signature.field_name,integrity,
                    'trusted' if status.trusted else 'not_trusted',changed,
                    'Offline controle; geen vertrouwde certificaatwortels ingesteld. Geen TSA/LTV of gekwalificeerde status vastgesteld.'))
            except Exception:
                reports.append(SignatureReport(signature.field_name,'unknown','not_evaluated',True,
                    'Handtekening kon niet volledig offline worden gecontroleerd.'))
    return reports

def sign_pdf(source, output, pfx_path, password, *, modified=False):
    """Sign saved source to a distinct file, validate before atomic publication."""
    source,output=Path(source),Path(output)
    if source.resolve()==output.resolve(): raise ValueError('Kies een nieuw uitvoerbestand; de bron blijft behouden.')
    if modified: raise ValueError('Sla wijzigingen eerst op voordat u de PDF ondertekent.')
    _require_backend()
    from pyhanko.sign import signers
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    try:
        signer=signers.SimpleSigner.load_pkcs12(str(pfx_path),passphrase=password.encode('utf-8'))
    except Exception:
        raise ValueError('PFX kon niet worden geopend. Controleer het bestand en wachtwoord.') from None
    if signer is None: raise ValueError('PFX kon niet worden geopend. Controleer het bestand en wachtwoord.')
    fd,temp=tempfile.mkstemp(prefix='.abel-sign-',suffix='.pdf',dir=output.parent)
    os.close(fd)
    try:
        with source.open('rb') as src,open(temp,'wb') as dest:
            writer=IncrementalPdfFileWriter(src)
            metadata=signers.PdfSignatureMetadata(field_name='ABELSignature')
            signers.PdfSigner(metadata,signer=signer).sign_pdf(writer,output=dest)
            dest.flush(); os.fsync(dest.fileno())
        reports=inspect_signatures(temp)
        if not reports or reports[-1].integrity!='valid' or reports[-1].modified_after_signing:
            raise ValueError('Ondertekening niet gepubliceerd: cryptografische controle mislukt.')
        os.rename(temp,output)
        return reports
    finally:
        if os.path.exists(temp): os.unlink(temp)
