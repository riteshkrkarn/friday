/** Popular models that users can download from the catalogue. */
export const CATALOGUE_MODELS = [
  { id: 'qwen3.5:0.8b', size: '~1 GB', desc: 'Qwen 3.5 0.8B: fast, lightweight' },
  { id: 'qwen3.5:2b', size: '~2.7 GB', desc: 'Qwen 3.5 2B' },
  { id: 'qwen3.5:4b', size: '~3.4 GB', desc: 'Qwen 3.5 4B: recommended default' },
  { id: 'qwen3.5:9b', size: '~6.6 GB', desc: 'Qwen 3.5 9B' },
  { id: 'qwen3.5:27b', size: '~17 GB', desc: 'Qwen 3.5 27B' },
  { id: 'qwen3.5:35b', size: '~24 GB', desc: 'Qwen 3.5 35B' },
  { id: 'qwen3.5:122b', size: '~81 GB', desc: 'Qwen 3.5 122B: largest' },
  { id: 'llama3.3:latest', size: '~4.9 GB', desc: 'Llama 3.3 8B' },
  { id: 'mistral:latest', size: '~4.1 GB', desc: 'Mistral 7B' },
  { id: 'gemma3:latest', size: '~3.3 GB', desc: 'Gemma 3 4B' },
  { id: 'deepseek-r1:7b', size: '~4.7 GB', desc: 'DeepSeek R1 7B' },
  { id: 'phi4:latest', size: '~9.1 GB', desc: 'Phi-4 14B' },
];

/** Cloud provider definitions */
export interface CloudProvider {
  name: string;
  envKey: string;
  models: Array<{ id: string; desc: string }>;
}

export const CLOUD_PROVIDERS: CloudProvider[] = [
  {
    name: 'NVIDIA NIM (Free Hosted)',
    envKey: 'NIM_API_KEY',
    models: [
      { id: 'nvidia/nemotron-3.5-super-vl-120b-a12b', desc: 'Nemotron 3.5 Super VL 120B: High-capacity vision-language' },
      { id: 'nvidia/nemotron-3.5-lightning-30b-a3b', desc: 'Nemotron 3.5 Lightning 30B: Fast MoE architecture' },
      { id: 'nvidia/nemotron-3-ultra-550b-a55b', desc: 'Nemotron 3 Ultra 550B: Flagship frontier reasoning' },
      { id: 'minimaxai/minimax-m3.1-flash', desc: 'MiniMax M3.1 Flash: High-speed conversational & agentic (Intel 29)' },
      { id: 'nvidia/nemotron-3.5-bolt-e4b', desc: 'Nemotron 3.5 Bolt E4B: Compact reasoning & agentic chat' },
      { id: 'nvidia/nemotron-3-nano-omni-30b-a3b-reasoning', desc: 'Nemotron 3 Nano 30B: Omni chain-of-thought reasoning' },
      { id: 'moonshotai/kimi-k3.1-pro', desc: 'Kimi K3.1 Pro: 3T-class 1M context agentic model (Intel 46)' },
      { id: 'z-ai/glm-5.3-flash', desc: 'GLM 5.3 Flash: Multimodal MoE with MLA attention (Intel 28)' },
      { id: 'mistralai/mistral-large-4-1t-a52b', desc: 'Mistral Large 4: 1T/52B-active MoE reasoning (Intel 26)' },
    ],
  },
  {
    name: 'Groq (Free Ultra-Fast)',
    envKey: 'GROQ_API_KEY',
    models: [
      { id: 'groq/openai/gpt-oss-120b', desc: 'GPT-OSS 120B: Flagship open reasoning on Groq' },
      { id: 'groq/qwen/qwen3.8-27b', desc: 'Qwen 3.8 27B: Multimodal & deep reasoning' },
      { id: 'groq/openai/gpt-oss-20b', desc: 'GPT-OSS 20B: Hyper-fast (~1000 tps) reasoning' },
      { id: 'groq/allam-2-7b', desc: 'Allam 2 7B: Ultra-lightweight conversational' },
    ],
  },
  {
    name: 'OpenAI',
    envKey: 'OPENAI_API_KEY',
    models: [
      { id: 'gpt-4o', desc: 'GPT-4o: fast, multimodal' },
      { id: 'gpt-4o-mini', desc: 'GPT-4o Mini: cheap, fast' },
      { id: 'o3-mini', desc: 'o3-mini: reasoning' },
    ],
  },
  {
    name: 'Anthropic',
    envKey: 'ANTHROPIC_API_KEY',
    models: [
      { id: 'claude-sonnet-4-6', desc: 'Claude Sonnet 4.6: balanced' },
      { id: 'claude-opus-4-6', desc: 'Claude Opus 4.6: most capable' },
      { id: 'claude-haiku-4-5', desc: 'Claude Haiku 4.5: fastest' },
    ],
  },
  {
    name: 'Google',
    envKey: 'GEMINI_API_KEY',
    models: [
      { id: 'gemini-3.8-flash', desc: 'Gemini 3.8 Flash: fast' },
      { id: 'gemini-3.1-pro-preview', desc: 'Gemini 3.1 Pro Preview: reasoning' },
      { id: 'gemini-3.1-flash-lite', desc: 'Gemini 3.1 Flash Lite: lightweight' },
    ],
  },
  {
    name: 'OpenRouter',
    envKey: 'OPENROUTER_API_KEY',
    models: [
      { id: 'openrouter/auto', desc: 'Auto: best model for the task' },
      { id: 'openrouter/anthropic/claude-sonnet-4.5', desc: 'Claude Sonnet 4.5 via OpenRouter' },
      { id: 'openrouter/deepseek/deepseek-r1-0528', desc: 'DeepSeek R1 via OpenRouter' },
    ],
  },
  {
    name: 'Atlas Cloud',
    envKey: 'ATLASCLOUD_API_KEY',
    models: [
      { id: 'atlascloud/openai/gpt-4.1-mini', desc: 'GPT-4.1 Mini via Atlas Cloud' },
      { id: 'atlascloud/deepseek-ai/deepseek-v3.2', desc: 'DeepSeek V3.2 via Atlas Cloud' },
      { id: 'atlascloud/Qwen/Qwen3-235B-A22B-Instruct-2507', desc: 'Qwen3 235B via Atlas Cloud' },
    ],
  },
];

const modelNames = new Map(
  [...CATALOGUE_MODELS, ...CLOUD_PROVIDERS.flatMap(provider => provider.models)]
    .map(model => [model.id, model.desc.split(':')[0]] as const),
);
// Workers AI uses an account ID and token configured together on the server.
const workersAI = {
  'openai/gpt-oss-120b': 'GPT-OSS 120B',
  'openai/gpt-oss-20b': 'GPT-OSS 20B',
  'meta/llama-3.3-70b-instruct-fp8-fast': 'Llama 3.3 70B FP8 Fast',
  'meta/llama-4-scout-17b-16e-instruct': 'Llama 4 Scout 17B',
  'meta/llama-3.2-11b-vision-instruct': 'Llama 3.2 11B Vision',
  'zai-org/glm-4.7-flash': 'GLM-4.7 Flash',
  'ibm-granite/granite-4.0-h-micro': 'Granite 4.0 H Micro',
  'qwen/qwen3.8-27b': 'Qwen3.8 27B',
  'qwen/qwen2.5-coder-32b-instruct': 'Qwen2.5 Coder 32B',
  'google/gemma-4-26b-a4b-it': 'Gemma 4 26B A4B',
  'aisingapore/gemma-sea-lion-v4-27b-it': 'Gemma SEA-LION v4 27B',
  'mistralai/mistral-small-3.1-24b-instruct': 'Mistral Small 3.1 24B',
  'daily-co/phonellm-mini-alpha-2': 'PhoneLLM Mini Alpha 2',
  'mistral/mistral-7b-instruct-v0.2-lora': 'Mistral 7B Instruct v0.2 LoRA',
};
for (const [id, name] of Object.entries(workersAI)) {
  modelNames.set(`cloudflare/${id}`, `${name} (Cloudflare)`);
}

// Vaaya's free tier shares a backend ledger. Never strip the :free suffix.
const vaaya = {
  'openai/gpt-oss-120b:free': 'GPT-OSS 120B',
  'openai/gpt-oss-20b:free': 'GPT-OSS 20B',
  'deepseek/deepseek-v4.1-flash:free': 'DeepSeek V4.1 Flash',
  'google/gemma-4-26b-a4b-it:free': 'Gemma 4 26B A4B',
};
for (const [id, name] of Object.entries(vaaya)) {
  modelNames.set('vaaya/' + id, name + ' (Vaaya)');
}

const prepaid = {
  'nabh/gpt-oss-20b': 'GPT-OSS 20B (Nabh)',
  'freemodel/deepseek-v4.1-flash-1017': 'DeepSeek V4.1 Flash 1017 (FreeModel)',
  'freemodel/glm-5.3-flash': 'GLM-5.3 Flash (FreeModel)',
  'freemodel/claude-haiku-5.5': 'Claude Haiku 5.5 (FreeModel)',
  'freemodel/gpt-6.2-astra': 'GPT-6.2 Astra (FreeModel)',
  'freemodel/gpt-6-luna': 'GPT-6 Luna (FreeModel)',
  'freemodel/grok-4.7': 'Grok 4.7 (FreeModel)',
  'sarvam/sarvam-105b': 'Sarvam 105B (Sarvam)',
  'sarvam/deepseekv4.1-flash-1214': 'DeepSeek V4.1 Flash 1214 (Sarvam)',
  'sarvam/qwen38-27b': 'Qwen 3.8 27B (Sarvam)',
};
for (const [id, name] of Object.entries(prepaid)) modelNames.set(id, name);

/** Display only. Keep provider-qualified IDs for selection and routing. */
export function modelDisplayName(id: string): string {
  if (!id) return 'Choose a model';
  return modelNames.get(id) ?? id.slice(id.lastIndexOf('/') + 1);
}
