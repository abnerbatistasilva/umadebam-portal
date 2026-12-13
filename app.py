from contextlib import closing
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
import json
import os
from pathlib import Path
import sqlite3
import unicodedata
from portal import configure_portal, import_timestamp, require_role
from zipfile import BadZipFile, ZipFile

from flask import Flask, redirect, render_template, request, url_for
from openpyxl import load_workbook

app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=6 * 1024 * 1024,
                  DATABASE=os.environ.get("PORTAL_DATABASE", Path(__file__).with_name("tesouraria.sqlite3")),
                  SHOW_LOGO=Path(__file__).with_name("static").joinpath("logo-umadebam.jpg").is_file())
MONTHS = ("Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
          "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro")


def normalized(value):
    return "".join(char for char in unicodedata.normalize("NFD", str(value).strip().lower())
                   if not unicodedata.combining(char))


def read_block(sheet, column, header, title, month):
    record = {"title": title, "month": month, "transactions": []}
    summary = {"entradas": "income", "saidas": "expenses",
               "positivo": "result", "negativo": "result", "igreja": "church",
               "especie": "cash", "total": "balance"}
    section = kind = None

    for row_number, row in enumerate(sheet.iter_rows(min_row=header + 1, min_col=column,
                                                     max_col=column + 2, values_only=True), header + 1):
        value, label, day = row
        marker, label_key = normalized(value), normalized(label)
        if marker in ("entradas", "saidas") and section is None:
            kind = marker
            continue
        if marker.startswith("balancete"):
            section = "monthly"
            continue
        if marker == "saldo" or marker.startswith("fechamento"):
            section = "balance"
            continue

        key = summary.get(label_key)
        if section == "monthly" and key in ("income", "expenses", "result"):
            target = key
        elif section == "balance" and key in ("church", "cash", "balance"):
            target = key
        else:
            target = None
        is_transaction = section is None and kind and label is not None and label_key != "total"
        if not target and not is_transaction:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{title}, linha {row_number}: valor ausente ou inválido. Recalcule e salve o arquivo no Excel.")
        cents = int((Decimal(str(value)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        if target:
            record[target] = cents
        else:
            if isinstance(day, (datetime, date)):
                day = day.strftime("%d/%m/%Y")
            record["transactions"].append({"kind": kind, "description": str(label),
                                           "day": str(day) if day is not None else "", "cents": cents})

    required = {"income", "expenses", "result"}
    if month:
        required.update(("church", "cash", "balance"))
    if not required.issubset(record):
        raise ValueError(f"Balancete incompleto em {title}. Confira a aba Planilha1.")
    return record


def read_spreadsheet(stream):
    with ZipFile(stream) as archive:
        if sum(item.file_size for item in archive.infolist()) > 30 * 1024 * 1024:
            raise ValueError("A planilha excede o tamanho permitido.")
    stream.seek(0)
    workbook = load_workbook(stream, read_only=True, data_only=True)
    try:
        if "Planilha1" not in workbook.sheetnames:
            raise ValueError("O arquivo precisa conter a aba Planilha1.")
        sheet = workbook["Planilha1"]
        month_numbers = {normalized(name): index for index, name in enumerate(MONTHS, 1)}
        headers = list(sheet.iter_rows(min_row=2, max_row=4, values_only=True))
        months = {}
        for column, value in enumerate(headers[0], 1):
            number = month_numbers.get(normalized(value))
            if number:
                if number in months:
                    raise ValueError("Há mais de um bloco com o mesmo mês na Planilha1.")
                months[number] = read_block(sheet, column, 2, MONTHS[number - 1], number)
        if not months:
            raise ValueError("Nenhum mês encontrado na segunda linha da aba Planilha1.")
        events = [read_block(sheet, column, 4, value, None)
                  for column, value in enumerate(headers[2], 1)
                  if normalized(value).startswith("conferencia")]
        return {"months": [months[number] for number in sorted(months)], "events": events}
    finally:
        workbook.close()


def connect():
    db = sqlite3.connect(app.config["DATABASE"])
    db.execute("CREATE TABLE IF NOT EXISTS published_report (id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
    return db


@app.template_filter("brl")
def format_money(cents):
    amount = f"{Decimal(abs(cents)) / 100:,.2f}".translate(str.maketrans(".,", ",."))
    return f"{'−' if cents < 0 else ''}R$ {amount}"


@app.get("/tesouraria")
@require_role("admin", "geral")
def dashboard():
    with closing(connect()) as db:
        row = db.execute("SELECT data FROM published_report WHERE id = 1").fetchone()
    report = json.loads(row[0]) if row else None
    current = selected = None
    if report:
        current = report["months"][-1]
        selected = next((month for month in report["months"]
                         if str(month["month"]) == request.args.get("mes")), current)
    return render_template("dashboard.html", report=report, current=current, selected=selected,
                           imported=request.args.get("importada"), error=request.args.get("erro"))


@app.post("/importar")
@require_role("admin")
def import_file():
    upload = request.files.get("planilha")
    if not upload or not upload.filename.lower().endswith(".xlsx"):
        return redirect(url_for("dashboard", erro="Selecione um arquivo .xlsx."))
    try:
        report = read_spreadsheet(upload.stream)
    except ValueError as error:
        return redirect(url_for("dashboard", erro=str(error)))
    except (BadZipFile, OSError, KeyError, SyntaxError, TypeError, IndexError, OverflowError):
        return redirect(url_for("dashboard", erro="Não foi possível ler esse arquivo Excel."))
    report["imported_at"] = import_timestamp()
    with closing(connect()) as db, db:
        db.execute("INSERT OR REPLACE INTO published_report VALUES (1, ?)",
                   (json.dumps(report, ensure_ascii=False),))
    return redirect(url_for("dashboard", importada="sim"))


configure_portal(app, connect)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000)
