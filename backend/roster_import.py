"""Bounded CSV/XLSX roster parsing, with no formula evaluation."""
import csv
from io import BytesIO, StringIO
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException
from openpyxl import load_workbook

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 1000


def student_record(npm, name):
    if not isinstance(npm, str) or not re.fullmatch(r'[0-9]{5,20}', npm.strip()):
        raise ValueError('NPM harus teks berisi 5–20 digit. Format kolom NPM Excel sebagai Text.')
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 150:
        raise ValueError('Nama wajib diisi, maksimal 150 karakter.')
    return {'npm': npm.strip(), 'name': name.strip()}


def parse_roster(content, filename):
    if len(content) > MAX_BYTES:
        raise HTTPException(413, 'Ukuran impor maksimal 2 MB.')
    try:
        suffix = Path(filename).suffix.lower()
        if suffix == '.csv':
            text = content.decode('utf-8-sig')
            reader = csv.reader(StringIO(text), delimiter=';' if ';' in text.splitlines()[0] else ',')
            return validate_rows(reader)
        if suffix == '.xlsx':
            # Reject oversized expanded archives before openpyxl parses XML.
            with ZipFile(BytesIO(content)) as archive:
                if len(archive.infolist()) > 100 or sum(i.file_size for i in archive.infolist()) > 20 * 1024 * 1024:
                    raise ValueError('Isi Excel terlalu besar.')
            workbook = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
            try:
                return validate_rows(workbook.active.iter_rows(values_only=True))
            finally:
                workbook.close()
        raise ValueError('Gunakan CSV UTF-8 atau Excel .xlsx; .xls tidak didukung.')
    except HTTPException:
        raise
    except (ValueError, UnicodeError, BadZipFile, KeyError, IndexError, OSError, csv.Error) as exc:
        raise HTTPException(422, str(exc) or 'File impor tidak valid.') from exc
    except Exception as exc:
        # Malformed XML/workbook errors must be client errors, not server crashes.
        raise HTTPException(422, 'Struktur file Excel tidak valid atau tidak dapat dibaca.') from exc


def validate_rows(reader):
    reader = iter(reader)
    header = next(reader, None)
    if not header or len(header) != 2 or [str(x).strip().lower() for x in header] != ['npm', 'name']:
        raise ValueError('Header wajib tepat: npm,name (atau npm;name).')
    students, seen = [], set()
    for index, row in enumerate(reader, 2):
        if index > MAX_ROWS + 1:
            raise ValueError('Maksimal 1000 baris mahasiswa per impor.')
        if not any(value is not None and str(value).strip() for value in row):
            continue
        if len(row) != 2:
            raise ValueError(f'Baris {index}: harus berisi npm dan name.')
        try:
            student = student_record(*row)
        except ValueError as exc:
            raise ValueError(f'Baris {index}: {exc}') from exc
        if student['npm'] in seen:
            raise ValueError(f'Baris {index}: NPM duplikat dalam file.')
        seen.add(student['npm'])
        students.append(student)
    if not students:
        raise ValueError('File tidak berisi mahasiswa.')
    return students
