"""Image metadata, lossless crops and pixel comparisons without model calls."""
from functools import reduce
from io import BytesIO

from PIL import Image, ImageChops, ImageDraw
from media_common import bounded, output_path, source, write_new

SHEET_BYTES = 280_000  # below agentic_guard's default 300 KB image limit


def image_info(filename):
    p = source(filename)
    with Image.open(p) as im:
        return {'path': str(p), 'width': im.width, 'height': im.height, 'format': im.format,
                'mode': im.mode, 'frames': getattr(im, 'n_frames', 1), 'bytes': p.stat().st_size}


def crop_image(filename, output, box):
    p = source(filename)
    target = output_path(output, [p])
    with Image.open(p) as im:
        w, h = im.size
        left, top, right, bottom = box
        if not 0 <= left < right <= w or not 0 <= top < bottom <= h:
            raise ValueError('Invalid crop bounds')
        cropped = im.crop(tuple(box))
        buffer = BytesIO()
        cropped.save(buffer, format='PNG')
        write_new(target, buffer.getvalue())
    return {'path': str(target), 'source_size': [w, h], 'bounds': box,
            'coordinates': 'pixels-top-left', 'format': 'PNG'}


def diff_images(first, second, output=None, tolerance=0):
    bounded(tolerance, minimum=0, maximum=255)
    a, b = source(first), source(second)
    target = output_path(output, [a, b]) if output else None
    with Image.open(a) as ia, Image.open(b) as ib:
        if ia.size != ib.size:
            return {'identical': False, 'same_dimensions': False, 'first_size': list(ia.size),
                    'second_size': list(ib.size), 'note': 'No pixel comparison across unequal dimensions.'}
        delta = ImageChops.difference(ia.convert('RGBA'), ib.convert('RGBA'))
        mask = reduce(ImageChops.lighter, delta.split()).point(lambda x: 255 if x > tolerance else 0)
        changed = mask.histogram()[255]
        if target:
            buf = BytesIO()
            mask.save(buf, format='PNG')
            write_new(target, buf.getvalue())
        return {'identical': changed == 0, 'same_dimensions': True, 'changed_pixels': changed,
                'changed_fraction': changed / (ia.width * ia.height), 'bounds': mask.getbbox(),
                'tolerance': tolerance, 'diff': str(target) if target else None,
                'coordinates': 'pixels-top-left', 'note': 'Pixel equality is not a correctness judgment.'}


def sheet_images(files, output, width=240, columns=0):
    """Tile several images into one small numbered PNG, so one cheap view replaces many."""
    bounded(width, minimum=64, maximum=600)
    if not 2 <= len(files) <= 24:
        raise ValueError('A sheet takes 2 to 24 images')
    sources = [source(f) for f in files]
    target = output_path(output, sources)
    columns = columns or min(len(sources), 4)
    if not 1 <= columns <= 8:
        raise ValueError('--columns must be 1 to 8')
    tiles = []
    for p in sources:
        with Image.open(p) as im:
            im = im.convert('RGB')
            tiles.append(im.resize((width, max(1, round(im.height * width / im.width)))))
    rows = [tiles[i:i + columns] for i in range(0, len(tiles), columns)]
    heights = [max(t.height for t in row) for row in rows]
    sheet = Image.new('RGB', (columns * width, sum(heights)), 'white')
    draw, y = ImageDraw.Draw(sheet), 0
    for r, row in enumerate(rows):
        for c, tile in enumerate(row):
            x = c * width
            sheet.paste(tile, (x, y))
            draw.rectangle((x, y, x + 22, y + 14), fill='black')
            draw.text((x + 3, y + 2), str(r * columns + c + 1), fill='white')
        y += heights[r]
    buffer = BytesIO()
    sheet.save(buffer, format='PNG', optimize=True)
    if buffer.tell() > SHEET_BYTES:
        # Busy screenshots compress poorly; a 256-colour palette keeps UI legible and the sheet
        # under the Read guard's image limit, so the one image meant to be read is not blocked.
        buffer = BytesIO()
        sheet.quantize(256).save(buffer, format='PNG', optimize=True)
    write_new(target, buffer.getvalue())
    return {'output': str(target), 'size': list(sheet.size), 'columns': columns, 'tile_width': width,
            'tiles': {str(i + 1): str(p) for i, p in enumerate(sources)},
            'note': 'Tiles are numbered top-left; Read this one image instead of each source.'}
