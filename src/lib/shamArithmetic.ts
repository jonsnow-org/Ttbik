// Sham Pro's own arithmetic lane (model code, owner 2026-12-08: "wrong arithmetic" must be fixed).
// A message that is nothing but a calculation ("كم يساوي 17 × 23؟", "what is (12+8)/4") is computed exactly here instead of being guessed by the language model
// (which answered 401 for 17 × 23). Anything that is not a plain calculation returns null and goes to the model as before.
const AR_DIGITS = "٠١٢٣٤٥٦٧٨٩";
const norm = (s: string): string =>
  s.replace(/[٠-٩]/g, (d) => String(AR_DIGITS.indexOf(d))).replace(/[۰-۹]/g, (d) => String(d.charCodeAt(0) - 0x06f0))
    .replace(/٫/g, ".").replace(/[٬,](?=\d{3}\b)/g, "")
    .replace(/[×✕✖⨯·]/g, "*").replace(/[÷∕]/g, "/").replace(/[−–—]/g, "-").replace(/\^/g, "**");

const WORD_OPS: [RegExp, string][] = [
  [/\b(?:زائد|زايد|plus)\b|زائد/g, "+"], [/\b(?:ناقص|minus)\b|ناقص/g, "-"],
  [/(?:مضروب(?:ا|ًا)?\s+في|ضرب|مضروبة\s+في|times|multiplied\s+by)/g, "*"], [/(?:مقسوم(?:ا|ًا)?\s+على|تقسيم|divided\s+by)/g, "/"],
  [/\b(?:أس|اس|power)\b/g, "**"],
];
const PREFIX = /^(?:من\s+فضلك\s+)?(?:(?:كم|ما)\s+(?:يساوي|هو\s+ناتج|ناتج)|احسب(?:\s+لي)?|ما\s+ناتج|ناتج|what\s+is|what's|calculate|compute|solve|كم\s+ناتج|كم)\s*/i;
const SUFFIX = /\s*(?:\?|؟|=|\.|!)*\s*(?:أجب\s+بالرقم\s+فقط|بالرقم\s+فقط|answer\s+with\s+the\s+number\s+only)?\s*[.؟?!]*\s*$/i;

type Tok = { t: "n"; v: number } | { t: "o"; v: string };
function tokenize(src: string): Tok[] | null {
  const out: Tok[] = []; let i = 0;
  while (i < src.length) {
    const c = src[i];
    if (c === " ") { i++; continue; }
    if (/[0-9.]/.test(c)) { let j = i; while (j < src.length && /[0-9.]/.test(src[j])) j++; const v = Number(src.slice(i, j)); if (!Number.isFinite(v)) return null; out.push({ t: "n", v }); i = j; continue; }
    if (src.startsWith("**", i)) { out.push({ t: "o", v: "**" }); i += 2; continue; }
    if ("+-*/()%".includes(c)) { out.push({ t: "o", v: c }); i++; continue; }
    return null;
  }
  return out;
}
/** Precedence climbing: + - < * / < ** (right) < unary minus; `%` after a number = /100. Returns null on any malformed input. */
function evaluate(toks: Tok[]): number | null {
  let p = 0;
  const peek = () => toks[p];
  const isOp = (v: string) => { const t = peek(); return t?.t === "o" && t.v === v; };
  const primary = (): number | null => {
    const t = peek();
    if (!t) return null;
    if (t.t === "n") { p++; let v = t.v; while (isOp("%")) { p++; v /= 100; } return v; }
    if (isOp("(")) { p++; const v = sum(); if (v === null || !isOp(")")) return null; p++; return v; }
    if (isOp("-")) { p++; const v = power(); return v === null ? null : -v; }
    if (isOp("+")) { p++; return power(); }
    return null;
  };
  const power = (): number | null => { const a = primary(); if (a === null) return null; if (isOp("**")) { p++; const b = power(); return b === null ? null : a ** b; } return a; };
  const prod = (): number | null => {
    let a = power(); if (a === null) return null;
    while (isOp("*") || isOp("/")) { const op = (peek() as { v: string }).v; p++; const b = power(); if (b === null) return null; a = op === "*" ? a * b : a / b; }
    return a;
  };
  const sum = (): number | null => {
    let a = prod(); if (a === null) return null;
    while (isOp("+") || isOp("-")) { const op = (peek() as { v: string }).v; p++; const b = prod(); if (b === null) return null; a = op === "+" ? a + b : a - b; }
    return a;
  };
  const v = sum();
  return v !== null && p === toks.length ? v : null;
}

const fmt = (v: number): string => {
  if (!Number.isFinite(v)) return "";
  const r = Math.round(v * 1e9) / 1e9;
  if (Math.abs(r) >= 1e21) return "";
  return Number.isInteger(r) ? String(r) : String(r);
};

/** The exact answer of a message that is only a calculation, else null. */
export function solveArithmetic(text: string): string | null {
  let s = norm(String(text || "")).trim();
  if (!s || s.length > 120) return null;
  s = s.replace(PREFIX, "").replace(SUFFIX, "").trim();
  for (const [re, op] of WORD_OPS) s = s.replace(re, ` ${op} `);
  s = s.replace(/\s+/g, " ").replace(/\s*x\s*(?=[\d(])/gi, " * ");
  if (!/\d/.test(s) || !/[-+*/%]/.test(s.replace(/^-/, ""))) return null;       // a lone number is not a calculation
  const toks = tokenize(s);
  if (!toks) return null;
  const v = evaluate(toks);
  if (v === null) return null;
  const out = fmt(v);
  return out || null;
}
