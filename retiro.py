from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries

FIELDS = ("NOME COMPLETO", "WHATSAPP", "REGIÃO", "IGREJA")
MONTHS = ("MARÇO", "ABRIL", "MAIO", "JUNHO", "JULHO", "AGOSTO",
          "SETEMBRO", "OUTUBRO", "NOVEMBRO", "DEZEMBRO")
TABLES = ("Tabela3", "Tabela4", "Tabela5", "Tabela7")


def field(cell):
    value = cell.value
    fill = cell.fill.fgColor
    pending = cell.fill.patternType == "solid" and fill.type == "rgb" and fill.rgb[-6:].upper() == "FFFF00"
    return {"text": str(value).strip() if value is not None else "", "pending": pending}


def read_retreat(stream):
    try:
        with ZipFile(stream) as archive:
            if sum(item.file_size for item in archive.infolist()) > 30 * 1024 * 1024:
                raise ValueError("A planilha excede o tamanho permitido.")
        stream.seek(0)
        book = load_workbook(stream, data_only=True)
        try:
            if not {"PAGAMENTOS", "CONFIGURAÇÕES"}.issubset(book.sheetnames):
                raise ValueError("O arquivo precisa conter PAGAMENTOS e CONFIGURAÇÕES.")
            payments = book["PAGAMENTOS"]
            settings = book["CONFIGURAÇÕES"]
            headings = {str(cell.value).strip().upper(): cell.column - 1 for cell in payments[1]}
            if not set((*FIELDS, *MONTHS)).issubset(headings):
                raise ValueError("Confira os cabeçalhos de identificação e dos meses na aba PAGAMENTOS.")
            payment_table = payments.tables.get("Tabela2")
            total_rows = set()
            if payment_table and (payment_table.totalsRowCount or payment_table.totalsRowShown):
                last_row = range_boundaries(payment_table.ref)[3]
                count = payment_table.totalsRowCount or 1
                total_rows = set(range(last_row - count + 1, last_row + 1))

            people = []
            for row_number, row in enumerate(payments.iter_rows(min_row=2), 2):
                name = field(row[headings[FIELDS[0]]])["text"]
                if row_number in total_rows or not name or name.isdecimal():
                    continue
                people.append({"fields": [field(row[headings[key]]) for key in FIELDS],
                               "months": [field(row[headings[key]]) for key in MONTHS]})
            if not people:
                raise ValueError("A aba PAGAMENTOS está sem inscritos.")
            summaries = []
            for name in TABLES:
                if name not in settings.tables:
                    raise ValueError(f"A tabela {name} precisa estar na aba CONFIGURAÇÕES.")
                rows = [[field(cell) for cell in row] for row in settings[settings.tables[name].ref]]
                summaries.append({"headers": [item["text"] for item in rows[0]], "rows": rows[1:]})
            regions = sorted({person["fields"][2]["text"] for person in people} - {""})
            return {"months": MONTHS, "people": people, "summaries": summaries, "regions": regions}
        finally:
            book.close()
    except (BadZipFile, OSError, KeyError, SyntaxError, TypeError, IndexError, OverflowError) as error:
        raise ValueError("Não foi possível ler esse arquivo Excel.") from error
