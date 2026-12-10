"""Turn an uploaded resume file (PDF, Word or plain text) into plain text the user can review.

Nothing here is trusted as evidence: the text goes back into the resume box, the user checks it,
and only then is it read into the evidence bank like pasted text.
"""
import base64, io, re

MAX_BYTES = 5_000_000
BULLETS = '•●▪■◦‣∙·–—*-'


def _clean(text: str) -> str:
    lines = []
    for raw in text.replace('\r', '\n').split('\n'):
        line = re.sub(r'[ \t ]+', ' ', raw).strip()
        if not line:
            if lines and lines[-1]: lines.append('')
            continue
        # Normalise any bullet glyph to "- " so the extractor sees one bullet per line.
        odd = ord(line[0]) < 32 or 0x7f <= ord(line[0]) <= 0x9f or 0xE000 <= ord(line[0]) <= 0xF8FF or line[0] == '\ufffd'
        if len(line) > 2 and (odd or line[0] in BULLETS and (line[1] == ' ' or line[0] in '•●▪■◦‣∙')):
            line = '- ' + line[1:].strip()
        # Icon fonts and decorative rules come out as stray letters ("- h"); drop lines with no real word.
        if not re.search(r'[A-Za-z\u00C0-\u024F\u4e00-\u9fff]{2,}', line) or re.fullmatch(r'-\s*\S{1,2}', line):
            continue
        # PDF text often wraps a bullet onto the next line; join obvious continuations.
        prev = lines[-1] if lines else ''
        if prev.startswith('- ') and not line.startswith('- '):
            if prev.endswith('-') and line[:1].isalpha():
                lines[-1] = prev + line; continue
            if line[:1].islower() or line[:1] in ')],;:&' or prev.count('(') > prev.count(')') or prev.endswith((',', '/', '&')) \
                    or re.search(r'\b(and|or|of|to|the|with|for|in|on|by|a|an)$', prev, re.I):
                lines[-1] = prev + ' ' + line; continue
        lines.append(line)
    return '\n'.join(lines).strip()


def _pdf(data: bytes) -> str:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try: reader.decrypt('')
        except Exception: raise ValueError('This PDF is password-protected. Remove the password or paste the text instead.')
    pages = []
    for page in reader.pages[:6]:
        try: pages.append(page.extract_text(extraction_mode='layout') or '')
        except Exception: pages.append(page.extract_text() or '')
    return '\n'.join(pages)


def _docx(data: bytes) -> str:
    from docx import Document
    doc = Document(io.BytesIO(data))
    out = []
    for p in doc.paragraphs:
        t = p.text.strip()
        style = (p.style.name or '').lower() if p.style is not None else ''
        is_list = 'list' in style or p._p.pPr is not None and p._p.pPr.numPr is not None
        out.append(('- ' + t) if t and is_list and not t.startswith(('-', '•')) else t)
    for table in doc.tables:  # some resume templates lay sections out in tables
        for row in table.rows:
            cells = []
            for c in row.cells:
                if c.text.strip() and c.text.strip() not in cells: cells.append(c.text.strip())
            out.append(' | '.join(cells))
    return '\n'.join(out)


def read_resume_file(filename: str, data_b64: str) -> dict:
    try: data = base64.b64decode(data_b64, validate=True)
    except Exception: raise ValueError('The file could not be read.')
    if len(data) > MAX_BYTES: raise ValueError('The file is larger than 5 MB.')
    name = (filename or '').lower()
    if name.endswith('.pdf') or data[:5] == b'%PDF-': text, kind = _pdf(data), 'PDF'
    elif name.endswith('.docx') or data[:2] == b'PK': text, kind = _docx(data), 'Word'
    elif name.endswith('.doc'): raise ValueError('Old .doc files are not supported. Save it as .docx or PDF, or paste the text.')
    elif name.endswith(('.txt', '.md')): text, kind = data.decode('utf-8', 'replace'), 'text'
    else: raise ValueError('Upload a PDF, Word (.docx) or text file.')
    text = _clean(text)
    if len(text) < 80:
        raise ValueError('Almost no text was found. If this is a scanned PDF, paste the text instead.')
    notes = ['Check the text below: file formatting can move lines around.']
    if kind == 'PDF': notes.append('PDF columns and icons sometimes come out in a different order.')
    return {'text': text[:20000], 'kind': kind, 'notes': notes, 'truncated': len(text) > 20000}
