// Model names. Callers say `glm-5.3-flash` (model_override) or
// `local-openai:glm-5.3-flash` (the stored provider strings); OpenClaw says
// `local-openai/glm-5.3-flash`.
import { PROVIDER_ID } from "../gateway/config.js";

/** The model part of a name, or a refusal: a provider prefix with nothing after it names no model. */
function named(name: string): string {
  const n = name.trim();
  if (!n || n.startsWith("/") || n.endsWith("/")) throw new Error(`model name ${JSON.stringify(name)} names no model`);
  return n;
}

export function toModelRef(name: string): string {
  const n = name.trim();
  if (n.startsWith(`${PROVIDER_ID}:`) || n.startsWith(`${PROVIDER_ID}/`)) {
    return `${PROVIDER_ID}/${named(n.slice(PROVIDER_ID.length + 1))}`;
  }
  if (n.includes("/")) return named(n);
  return `${PROVIDER_ID}/${named(n)}`;
}

export function bareModel(ref: string): string {
  const n = ref.trim();
  for (const sep of [`${PROVIDER_ID}:`, `${PROVIDER_ID}/`]) {
    if (n.startsWith(sep)) return named(n.slice(sep.length));
  }
  return named(n);
}
