"""Write small text PDFs with the standard library only (Helvetica, one line per page).

Used by tests and the efficiency benchmark so neither needs a PDF-authoring dependency.
"""


def write_pdf(path, pages, size=(612, 792)):
    def escape(text):
        return text.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
    objects, kids = [], []
    number = 4  # 1 catalog, 2 pages, 3 font
    for text in pages:
        stream = f'BT /F1 12 Tf 40 {size[1] - 70} Td ({escape(text)}) Tj ET'.encode('latin-1')
        objects.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {size[0]} {size[1]}] '
                       f'/Resources << /Font << /F1 3 0 R >> >> /Contents {number + 1} 0 R >>'.encode())
        objects.append(b'<< /Length %d >>\nstream\n' % len(stream) + stream + b'\nendstream')
        kids.append(f'{number} 0 R')
        number += 2
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>',
               f'<< /Type /Pages /Kids [{" ".join(kids)}] /Count {len(pages)} >>'.encode(),
               b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'] + objects
    out, offsets = bytearray(b'%PDF-1.4\n'), []
    for index, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f'{index} 0 obj\n'.encode() + body + b'\nendobj\n'
    xref = len(out)
    out += f'xref\n0 {len(objects) + 1}\n0000000000 65535 f \n'.encode()
    out += b''.join(f'{offset:010d} 00000 n \n'.encode() for offset in offsets)
    out += f'trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode()
    with open(path, 'wb') as stream:
        stream.write(out)
    return path
