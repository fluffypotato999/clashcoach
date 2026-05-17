/**
 * @fileoverview User-configurable LLM endpoint settings.
 *
 * Persists the user's chosen API endpoint, key, and model name in
 * localStorage so any OpenAI-compatible inference server (Ollama,
 * OpenRouter, LM Studio, etc.) can be used for analysis.
 */

const STORAGE_KEY = 'declaw_model_config';

/** Settings that describe a user-configured LLM provider. */
export interface ModelConfig {
  baseUrl: string;
  apiKey: string;
  model: string;
}

/** A named preset the user can click to auto-fill the form. */
export interface ModelPreset {
  label: string;
  baseUrl: string;
  model: string;
  /** Placeholder API key shown in the field (never a real secret). */
  apiKeyPlaceholder: string;
}

export const MODEL_PRESETS: ModelPreset[] = [
  {
    label: 'Ollama (local)',
    baseUrl: 'http://localhost:11434/v1',
    model: 'qwen2.5:14b',
    apiKeyPlaceholder: 'ollama',
  },
  {
    label: 'OpenRouter',
    baseUrl: 'https://openrouter.ai/api/v1',
    model: 'qwen/qwen3-235b-a22b:free',
    apiKeyPlaceholder: 'sk-or-...',
  },
  {
    label: 'LM Studio',
    baseUrl: 'http://localhost:1234/v1',
    model: 'qwen2.5-14b-instruct',
    apiKeyPlaceholder: 'lm-studio',
  },
];

/**
 * Returns the saved ModelConfig from localStorage, or null if none exists.
 *
 * @returns The parsed config, or null on missing or malformed data.
 */
export function getModelConfig(): ModelConfig | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<ModelConfig>;
    if (!parsed.baseUrl || !parsed.model) return null;
    return { baseUrl: parsed.baseUrl, apiKey: parsed.apiKey ?? '', model: parsed.model };
  } catch {
    return null;
  }
}

/**
 * Persists a ModelConfig to localStorage.
 *
 * @param config - The config to save.
 */
export function saveModelConfig(config: ModelConfig): void {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(config));
}

/** Removes any saved ModelConfig from localStorage. */
export function clearModelConfig(): void {
  localStorage.removeItem(STORAGE_KEY);
}
