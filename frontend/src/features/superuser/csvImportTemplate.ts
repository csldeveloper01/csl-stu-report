export const MAX_IMPORT_FILE_SIZE_MB = Number(import.meta.env.VITE_MAX_IMPORT_FILE_SIZE_MB) || 10;
export const MAX_IMPORT_FILE_SIZE_BYTES = MAX_IMPORT_FILE_SIZE_MB * 1024 * 1024;

const ALLOWED_EXTENSIONS = ['.csv', '.xlsx', '.xlsm'] as const;

const DISALLOWED_MIME_PREFIXES = ['image/', 'video/', 'audio/'];
const DISALLOWED_EXACT_MIMES = new Set([
  'application/pdf',
  'application/json',
  'application/zip',
  'application/x-zip-compressed',
  'text/html',
  'application/javascript',
]);

export const SAMPLE_CSV_ROWS: Array<Record<string, string>> = [
  { full_name: 'Arun Kumar', registration_number: '26CS1048', email: '', mobile_number: '', department: 'Computer Science' },
  { full_name: 'Maria Joseph', registration_number: '23CSEABX', email: 'maria.joseph@example.com', mobile_number: '9876500002', department: 'Information Technology' },
  { full_name: 'Karthik Rajan', registration_number: '26CSE0003', email: '', mobile_number: '0987650003', department: 'Computer Science' },
  { full_name: 'Meera Iyer', registration_number: '26CSE0004', email: 'meera.iyer@example.com', mobile_number: '', department: '' },
  { full_name: 'Pranav Menon', registration_number: '26CSE0005', email: 'pranav.menon@example.com', mobile_number: '9876500005', department: 'Electronics' },
  { full_name: 'Sneha Verma', registration_number: '26CSE0006', email: '', mobile_number: '', department: 'Computer Science' },
  { full_name: 'Vikram Joshi', registration_number: '26CSE0007', email: 'vikram.joshi@example.com', mobile_number: '9876500007', department: 'Information Technology' },
  { full_name: 'Ananya Reddy', registration_number: '26CSE0008', email: 'ananya.reddy@example.com', mobile_number: '9876500008', department: 'Computer Science' },
  { full_name: 'Rohan Kulkarni', registration_number: '26CSE0009', email: '', mobile_number: '0987650009', department: 'Electronics' },
  { full_name: 'Nandini Das', registration_number: '26CSE0010', email: 'nandini.das@example.com', mobile_number: '9876500010', department: 'Computer Science' },
];

export function buildSampleCsvContent(): string {
  const header = 'full_name,registration_number,email,mobile_number,department';
  const lines = SAMPLE_CSV_ROWS.map(
    (r) => `${r.full_name},${r.registration_number},${r.email},${r.mobile_number},${r.department}`
  );
  return `${header}\n${lines.join('\n')}\n`;
}

export function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export async function validateImportFile(file: File): Promise<string | null> {
  const lowerName = file.name.toLowerCase();
  const hasAllowedExt = ALLOWED_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
  if (!hasAllowedExt) {
    return 'Unsupported file format. Please upload a .csv file (or an .xlsx / .xlsm workbook).';
  }

  const mime = (file.type || '').toLowerCase().trim();
  if (mime) {
    if (
      DISALLOWED_MIME_PREFIXES.some((prefix) => mime.startsWith(prefix)) ||
      DISALLOWED_EXACT_MIMES.has(mime)
    ) {
      return `Unsupported file type (${mime}). Please select a valid CSV file.`;
    }
    if (lowerName.endsWith('.csv') && mime.includes('spreadsheetml')) {
      return 'File extension (.csv) does not match Excel MIME metadata. Please upload a genuine CSV file.';
    }
  }

  if (file.size === 0) {
    return 'The selected file is empty (0 bytes). Add student records before uploading.';
  }

  if (file.size > MAX_IMPORT_FILE_SIZE_BYTES) {
    return `File size (${formatFileSize(file.size)}) exceeds the ${MAX_IMPORT_FILE_SIZE_MB} MB upload limit.`;
  }

  if (lowerName.endsWith('.csv') && file.size <= 1024 * 1024 && typeof file.text === 'function') {
    try {
      const content = await file.text();
      if (!content.replace(/\uFEFF/g, '').trim()) {
        return 'The selected CSV file contains no data rows.';
      }
    } catch {
      // Allow server-side decoding (e.g. UTF-16) if browser text() fails
    }
  }

  return null;
}
