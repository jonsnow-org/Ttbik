// Sham Pro is the default model and Nova is retired (owner 2026-12-08). The old Nova engine code stays only until it is deleted (Stage 2 of
// docs/SHAM_PRO_PARITY_AND_NOVA_RETIREMENT.md); its own tests switch it back on with NOVA_LEGACY_ENGINE=1. Nothing in production sets that.
export const novaLegacy = (): boolean => (process.env.NOVA_LEGACY_ENGINE || "").trim() === "1";
/** The model id a chat uses when none is picked. */
export const defaultModelId = (): string => (novaLegacy() ? "coder" : "sham_v2");
