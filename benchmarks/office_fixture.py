"""Write Office fixtures for the benchmarks and tests (kept under benchmarks/ so a base run has it): a 40-slide deck and a multi-sheet workbook with a hidden sheet.

Needs python-pptx and openpyxl (installed with requirements-office.lock).
"""


def write_deck(path, slides=40, needle_slide=27):
    from pptx import Presentation
    deck = Presentation()
    for i in range(1, slides + 1):
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text = f'Slide {i}: quarterly operating review'
        slide.placeholders[1].text = ('Churn target for 2027: 3.5 percent of accounts' if i == needle_slide else
                                      'Revenue grew in every region.\nHeadcount stayed flat.\n'
                                      'Supplier contracts were renewed without exceptions.')
    deck.save(str(path))


def write_workbook(path, rows=400):
    """Visible sheets Prices and Regions; a hidden sheet Old prices holds a superseded SKU-7 price."""
    from openpyxl import Workbook
    book = Workbook()
    prices = book.active
    prices.title = 'Prices'
    prices.append(['sku', 'price', 'currency', 'status'])
    for i in range(1, rows):
        prices.append([f'SKU-{i}', round(i * 1.5, 2), 'EUR', 'active'])
    regions = book.create_sheet('Regions')
    regions.append(['region', 'manager', 'warehouse'])
    for i in range(1, rows):
        regions.append([f'Region {i}', f'Manager {i}', f'Warehouse {i % 9}'])
    old = book.create_sheet('Old prices')
    old.append(['sku', 'price'])
    old.append(['SKU-7', 99.25])
    old.sheet_state = 'hidden'
    book.save(str(path))
