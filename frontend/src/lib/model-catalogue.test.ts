import { describe, expect, it } from 'vitest';
import { modelDisplayName } from './model-catalogue';

describe('modelDisplayName', () => {
  it('uses the catalogue name without the provider path or description', () => {
    expect(modelDisplayName('groq/openai/gpt-oss-120b')).toBe('GPT-OSS 120B');
    expect(modelDisplayName('cloudflare/openai/gpt-oss-120b')).toBe('GPT-OSS 120B (Cloudflare)');
    expect(modelDisplayName('cloudflare/openai/gpt-oss-20b')).toBe('GPT-OSS 20B (Cloudflare)');
    expect(modelDisplayName('cloudflare/zai-org/glm-4.7-flash')).toBe('GLM-4.7 Flash (Cloudflare)');
    expect(modelDisplayName('cloudflare/qwen/qwen3.8-27b')).toBe('Qwen3.8 27B (Cloudflare)');
    expect(modelDisplayName('vaaya/openai/gpt-oss-120b:free')).toBe('GPT-OSS 120B (Vaaya)');
    expect(modelDisplayName('vaaya/openai/gpt-oss-20b:free')).toBe('GPT-OSS 20B (Vaaya)');
    expect(modelDisplayName('vaaya/google/gemma-4-26b-a4b-it:free')).toBe('Gemma 4 26B A4B (Vaaya)');
    expect(modelDisplayName('vaaya/deepseek/deepseek-v4.1-flash:free')).toBe('DeepSeek V4.1 Flash (Vaaya)');
    expect(modelDisplayName('qwen3.5:4b')).toBe('Qwen 3.5 4B');
  });

  it('keeps custom model tags and offers a choice when no model is selected', () => {
    expect(modelDisplayName('local/group/custom:1b')).toBe('custom:1b');
    expect(modelDisplayName('')).toBe('Choose a model');
  });
});
