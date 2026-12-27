export type LocalizedNumberOptions = {
  /** Use a comma as the decimal mark for fields that already follow that convention. */
  commaDecimal?: boolean;
  /** Value returned for empty or malformed input. */
  fallback?: number;
};

/**
 * Convert Arabic-Indic and Persian digits to Western digits, and normalize
 * Arabic decimal/thousands separators. The result remains text so callers
 * that use BigInt can preserve large integers without a Number conversion.
 */
export function normalizeLocalizedDigits(value: string): string {
  return String(value ?? "")
    .replace(/[٠-٩]/g, (digit) =>
      String(digit.charCodeAt(0) - "٠".charCodeAt(0)),
    )
    .replace(/[۰-۹]/g, (digit) =>
      String(digit.charCodeAt(0) - "۰".charCodeAt(0)),
    )
    .replace(/[٫﹒．]/g, ".")
    .replace(/[٬،，\u00A0\u202F\s]/g, "")
    .replace(/[−﹣－]/g, "-");
}

/**
 * A single comma (Western or Arabic) followed by one or two digits is read as
 * a decimal mark ("2،5" -> "2.5"). Three digits after it keep the thousands
 * meaning ("1,250" -> "1250").
 */
function readSingleCommaAsDecimal(value: string): string {
  const digits = String(value ?? "")
    .trim()
    .replace(/[٠-٩]/g, (digit) => String(digit.charCodeAt(0) - "٠".charCodeAt(0)))
    .replace(/[۰-۹]/g, (digit) => String(digit.charCodeAt(0) - "۰".charCodeAt(0)))
    .replace(/[−﹣－]/g, "-")
    .replace(/\s/g, "");
  const match = digits.match(/^([+-]?\d+)[،,](\d{1,2})$/);
  return match ? `${match[1]}.${match[2]}` : value;
}

/**
 * Parse numeric text entered with Western, Arabic-Indic or Persian digits.
 * Arabic decimal/thousands marks are normalized without changing the
 * calculator's downstream arithmetic or currency conventions.
 */
export function parseLocalizedNumber(
  value: string,
  options: LocalizedNumberOptions = {},
): number {
  const fallback = options.fallback ?? 0;
  let normalized = normalizeLocalizedDigits(
    options.commaDecimal ? value : readSingleCommaAsDecimal(value),
  );

  if (options.commaDecimal) {
    normalized = normalized.replace(/,/g, ".");
  } else {
    normalized = normalized.replace(/[,，]/g, "");
  }

  normalized = normalized.replace(/[^0-9.+\-eE]/g, "");

  if (
    !/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(normalized)
  ) {
    return fallback;
  }

  const parsed = Number(normalized);
  return Number.isFinite(parsed) ? parsed : fallback;
}

/**
 * For controlled inputs: map Arabic-Indic/Persian digits and the Arabic decimal
 * mark to Western ones while the user types, and leave everything else as is
 * (a comma may still be the user's decimal mark).
 */
export function toWesternDigits(value: string): string {
  return String(value ?? "")
    .replace(/[٠-٩]/g, (d) => String(d.charCodeAt(0) - "٠".charCodeAt(0)))
    .replace(/[۰-۹]/g, (d) => String(d.charCodeAt(0) - "۰".charCodeAt(0)))
    .replace(/٫/g, ".")
    .replace(/٬/g, "");
}
