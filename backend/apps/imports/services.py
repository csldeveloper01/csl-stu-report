import csv
import io
import re
from pathlib import Path

import openpyxl
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from rest_framework.exceptions import ValidationError

from apps.accounts.models import User
from apps.students.credentials import (
    generate_student_initial_password,
    normalize_registration_number,
    validate_student_credential_inputs,
)
from apps.students.models import StudentProfile

SUPPORTED_ENCODINGS = ["utf-8-sig", "utf-16", "utf-8", "cp1252", "iso-8859-1"]
COMMON_DELIMITERS = [",", ";", "\t", "|"]


def _stringify_cell(value) -> str:
    """Convert CSV/XLSX cell values cleanly to string while preserving leading zeros."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value).strip()
    return str(value).strip()


def decode_csv_bytes(raw_bytes: bytes) -> tuple[str, str]:
    """Decode CSV bytes trying UTF-8 BOM, UTF-16, UTF-8, Windows-1252, and ISO-8859-1."""
    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw_bytes.decode("utf-16"), "utf-16"

    for enc in ["utf-8-sig", "utf-8", "utf-16", "cp1252", "iso-8859-1"]:
        try:
            text = raw_bytes.decode(enc)
            if "\x00" in text and enc != "utf-16":
                continue
            return text, enc
        except UnicodeDecodeError:
            continue
    raise ValidationError("Unable to decode CSV file. Supported encodings: UTF-8, UTF-16, Windows-1252, ISO-8859-1.")


def detect_delimiter(sample_text: str) -> str:
    try:
        dialect = csv.Sniffer().sniff(sample_text[:4096], delimiters="".join(COMMON_DELIMITERS))
        if dialect.delimiter in COMMON_DELIMITERS:
            return dialect.delimiter
    except csv.Error:
        pass
    first_line = sample_text.splitlines()[0] if sample_text.splitlines() else ""
    best = max(COMMON_DELIMITERS, key=lambda d: first_line.count(d))
    return best if first_line.count(best) > 0 else ","


def parse_uploaded_tabular_file(file_path: str, file_type: str, sheet_name: str | None = None) -> dict:
    """Parse CSV or XLSX file into headers, rows (list of dicts), sheets, encoding, and delimiter."""
    if file_type == "CSV":
        raw_bytes = Path(file_path).read_bytes()
        text, encoding = decode_csv_bytes(raw_bytes)
        delimiter = detect_delimiter(text)
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        raw_rows = [r for r in reader if any(str(cell or "").strip() for cell in r)]
        if not raw_rows:
            raise ValidationError("The uploaded CSV file is empty.")
        headers = [str(h or "").strip() or f"Column_{idx + 1}" for idx, h in enumerate(raw_rows[0])]
        rows = []
        for row_vals in raw_rows[1:]:
            row_dict = {headers[i]: (str(row_vals[i]).strip() if i < len(row_vals) and row_vals[i] is not None else "") for i in range(len(headers))}
            rows.append(row_dict)
        return {
            "encoding": encoding,
            "delimiter": delimiter,
            "available_sheets": [],
            "selected_sheet": "",
            "headers": headers,
            "rows": rows,
        }

    # XLSX
    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    try:
        sheets = list(wb.sheetnames)
        if not sheets:
            raise ValidationError("The uploaded XLSX workbook contains no sheets.")
        target_sheet = sheet_name if (sheet_name and sheet_name in sheets) else sheets[0]
        ws = wb[target_sheet]
        raw_rows = []
        for row in ws.iter_rows(values_only=True):
            if any(cell is not None and _stringify_cell(cell) for cell in row):
                raw_rows.append([_stringify_cell(cell) for cell in row])
        if not raw_rows:
            raise ValidationError(f"Worksheet '{target_sheet}' is empty.")
        headers = [h or f"Column_{idx + 1}" for idx, h in enumerate(raw_rows[0])]
        rows = []
        for row_vals in raw_rows[1:]:
            row_dict = {headers[i]: (row_vals[i] if i < len(row_vals) else "") for i in range(len(headers))}
            rows.append(row_dict)
        return {
            "encoding": "xlsx",
            "delimiter": "",
            "available_sheets": sheets,
            "selected_sheet": target_sheet,
            "headers": headers,
            "rows": rows,
        }
    finally:
        wb.close()


def guess_column_mapping(headers: list[str]) -> dict:
    """Suggest initial mapping for full_name, registration_number, email, and mobile_number."""
    mapping = {"full_name": "", "registration_number": "", "email": "", "mobile_number": ""}
    for h in headers:
        norm = h.lower().replace("_", " ").replace("-", " ").strip()
        if not mapping["email"] and ("email" in norm or "mail" in norm):
            mapping["email"] = h
        elif not mapping["registration_number"] and any(
            k in norm for k in ("reg", "registration", "roll", "usn", "student id", "id no")
        ):
            mapping["registration_number"] = h
        elif not mapping["mobile_number"] and any(
            k in norm for k in ("mobile", "phone", "contact", "cell", "whatsapp", "tel")
        ):
            mapping["mobile_number"] = h
        elif not mapping["full_name"] and ("name" in norm or "student" in norm):
            mapping["full_name"] = h
    return mapping


def extract_mobile_digits(raw_mobile, *, required: bool = False) -> tuple[str | None, str | None]:
    """Validate optional/required mobile number string and return normalized digits preserving leading zeros."""
    mobile_str = _stringify_cell(raw_mobile)
    if mobile_str.startswith("'"):
        mobile_str = mobile_str[1:].strip()
    if not mobile_str:
        if required:
            return None, "Mobile number is required."
        return "", None
    if not re.fullmatch(r"[\d\s\-\+\(\)]+", mobile_str):
        return None, "Mobile number contains invalid characters."
    digits = "".join(ch for ch in mobile_str if ch.isdigit())
    if len(digits) < 8 or len(digits) > 15:
        return None, "Mobile number must contain between 8 and 15 digits."
    return digits, None


def generate_student_import_password(registration_number: str, full_name: str) -> str:
    """Generate initial student password: Last 4 chars of RegNo + '-' + First 3 letters of Full Name."""
    return generate_student_initial_password(registration_number, full_name)


def validate_import_rows(rows: list[dict], column_mapping: dict) -> list[dict]:
    """Validate mapped rows for required fields (full_name, registration_number) and optional email/mobile."""
    name_col = column_mapping.get("full_name", "")
    reg_col = column_mapping.get("registration_number", "")
    email_col = column_mapping.get("email", "")
    mobile_col = column_mapping.get("mobile_number", "")

    if not name_col or not reg_col:
        raise ValidationError(
            "Column mapping must specify full_name and registration_number (email and mobile_number are optional)."
        )

    candidate_emails = {
        _stringify_cell(raw.get(email_col, "")).lower()
        for raw in rows
        if email_col and _stringify_cell(raw.get(email_col, ""))
    }
    candidate_regs = {
        normalize_registration_number(_stringify_cell(raw.get(reg_col, "")))
        for raw in rows
        if _stringify_cell(raw.get(reg_col, ""))
    }
    existing_emails = (
        set(User.objects.filter(email__in=candidate_emails).values_list("email", flat=True))
        if candidate_emails
        else set()
    )
    existing_regs = (
        set(StudentProfile.objects.filter(registration_number__in=candidate_regs).values_list("registration_number", flat=True))
        if candidate_regs
        else set()
    )
    seen_emails = set()
    seen_regs = set()

    validated = []
    for idx, raw in enumerate(rows, start=2):  # Row 1 is header
        full_name = _stringify_cell(raw.get(name_col, ""))
        reg_no = normalize_registration_number(_stringify_cell(raw.get(reg_col, "")))
        email = _stringify_cell(raw.get(email_col, "")).lower() if email_col else ""
        mobile_raw = _stringify_cell(raw.get(mobile_col, "")) if mobile_col else ""

        errors = []
        status = "VALID"

        if not full_name:
            errors.append("Full name is required.")
        if not reg_no:
            errors.append("Registration number is required.")
        if full_name and reg_no:
            try:
                validate_student_credential_inputs(reg_no, full_name)
            except ValueError as exc:
                errors.append(str(exc))
        elif reg_no:
            try:
                validate_student_credential_inputs(reg_no, "AAA")
            except ValueError as exc:
                errors.append(str(exc))

        if email:
            try:
                validate_email(email)
            except DjangoValidationError:
                errors.append("Invalid email address format.")

        if mobile_raw:
            _, mobile_err = extract_mobile_digits(mobile_raw, required=False)
            if mobile_err:
                errors.append(mobile_err)

        if errors:
            status = "INVALID"
        else:
            if email:
                if email in existing_emails:
                    errors.append("An account with this email already exists in the system.")
                    status = "DUPLICATE"
                elif email in seen_emails:
                    errors.append("Duplicate email within the uploaded file.")
                    status = "DUPLICATE"

            if reg_no in existing_regs:
                errors.append("A student with this registration number already exists in the system.")
                status = "DUPLICATE"
            elif reg_no in seen_regs:
                errors.append("Duplicate registration number within the uploaded file.")
                status = "DUPLICATE"

        if email:
            seen_emails.add(email)
        if reg_no:
            seen_regs.add(reg_no)

        validated.append(
            {
                "row_number": idx,
                "raw_data": raw,
                "full_name": full_name[:150],
                "registration_number": reg_no[:64],
                "email": email[:255],
                "status": status,
                "error_message": " ".join(errors),
            }
        )
    return validated
