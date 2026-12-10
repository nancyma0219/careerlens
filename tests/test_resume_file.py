import base64, io, json, pathlib
import pytest
from docx import Document
from resume_file import read_resume_file

RESUME = json.loads((pathlib.Path(__file__).parents[1] / 'samples/demo.json').read_text())['resume']
b64 = lambda b: base64.b64encode(b).decode()

def test_docx_bullets_become_lines():
    d = Document()
    for line in RESUME.split('\n'):
        if line.startswith('- '): d.add_paragraph(line[2:], style='List Bullet')
        else: d.add_paragraph(line)
    buf = io.BytesIO(); d.save(buf)
    out = read_resume_file('alex.docx', b64(buf.getvalue()))
    assert out['kind'] == 'Word'
    assert '- Built SQL queries and a Tableau dashboard' in out['text']
    assert 'Data Analyst Intern — Northwind Health' in out['text']

def test_pdf_text_and_bullet_glyphs():
    pytest.importorskip('reportlab')
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    buf = io.BytesIO(); c = canvas.Canvas(buf, pagesize=letter); y = 760
    for line in RESUME.split('\n')[:14]:
        c.drawString(40, y, line.replace('- ', '• ', 1)); y -= 14
    c.save()
    out = read_resume_file('alex.pdf', b64(buf.getvalue()))
    assert out['kind'] == 'PDF' and 'EXPERIENCE' in out['text']
    assert any(l.startswith('- Built SQL queries') for l in out['text'].split('\n'))

def test_rejects_unknown_and_empty():
    with pytest.raises(ValueError): read_resume_file('a.png', b64(b'\x89PNG' + b'0' * 200))
    with pytest.raises(ValueError): read_resume_file('a.txt', b64(b'hi'))
    with pytest.raises(ValueError): read_resume_file('a.doc', b64(b'x' * 200))
