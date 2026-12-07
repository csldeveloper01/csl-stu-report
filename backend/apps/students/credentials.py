import re


def normalize_registration_number(raw: str) -> str:
    """Trim whitespace and normalize registration numbers consistently to uppercase."""
    return re.sub(r"\s+", "", str(raw or "")).upper()


def extract_name_alpha_chars(full_name: str) -> str:
    """Return alphabetic characters from student's full name preserving original casing."""
    return "".join(ch for ch in str(full_name or "").strip() if ch.isalpha())


def validate_student_credential_inputs(registration_number: str, full_name: str) -> tuple[str, str]:
    """Validate normalized registration number (>= 4 chars) and full name (>= 3 alpha chars)."""
    reg_clean = normalize_registration_number(registration_number)
    if len(reg_clean) < 4:
        raise ValueError("Registration number must contain at least 4 non-space characters.")
    alpha_name = extract_name_alpha_chars(full_name)
    if len(alpha_name) < 3:
        raise ValueError("Full name must contain at least 3 alphabetic letters to generate initial credentials.")
    return reg_clean, alpha_name


def generate_student_initial_password(registration_number: str, full_name: str) -> str:
    """Generate initial student password: Last 4 chars of RegNo + '-' + First 3 letters of Full Name."""
    reg_clean, alpha_name = validate_student_credential_inputs(registration_number, full_name)
    return f"{reg_clean[-4:]}-{alpha_name[:3]}"
