// The routes read their model addresses from environment variables (NOVA_MEDIA_STUDIO_URL ...). The models now run on Hugging Face Spaces and GitHub runners
// whose addresses change, so this keeps those variables current from the public endpoint registry (src/lib/modelEndpoints.ts): every minute, a model with a
// FRESH live record gets its URL and derived token written into process.env; a model without one keeps whatever the server was configured with.
import { liveEndpoint, type EndpointModel } from "@/lib/modelEndpoints";

/** model -> [url variables, token variables] */
export const ENV_MAP: Record<EndpointModel, [string[], string[]]> = {
  nova: [["NOVA_STUDIO_URLS"], ["NOVA_LIGHTNING_TOKEN"]],
  shampro: [["SHAM_V2_URL"], ["SHAM_V2_LIGHTNING_TOKEN"]],
  sham1: [["SHAM_V1_LIGHTNING_URLS"], ["SHAM_V1_LIGHTNING_TOKEN"]],
  media: [["NOVA_MEDIA_STUDIO_URL", "NOVA_IMAGE_STUDIO_URL"], ["NOVA_MEDIA_LIGHTNING_TOKEN", "NOVA_IMAGE_LIGHTNING_TOKEN"]],
  computer: [["NOVA_COMPUTER_STUDIO_URL", "COMPUTER_STUDIO_URL"], ["NOVA_COMPUTER_LIGHTNING_TOKEN"]],
  qalam: [["QALAM_HOST_URL"], []],      // Qalam's key is derived from CRON_SECRET on both sides (src/lib/qalamHost.ts), no token variable
};

export async function syncEndpointEnv(): Promise<string[]> {
  const set: string[] = [];
  for (const model of Object.keys(ENV_MAP) as EndpointModel[]) {
    const live = await liveEndpoint(model).catch(() => null);
    if (!live) continue;
    const [urls, tokens] = ENV_MAP[model];
    for (const u of urls) process.env[u] = live.url;
    for (const t of tokens) if (live.token) process.env[t] = live.token;
    set.push(model);
  }
  return set;
}

let started = false;
export function startEnvSync(): void {
  if (started || process.env.NODE_ENV === "test") return;
  started = true;
  const tick = () => { void syncEndpointEnv().catch(() => undefined); };
  tick();
  const timer = setInterval(tick, 60_000);
  (timer as { unref?: () => void }).unref?.();
}
