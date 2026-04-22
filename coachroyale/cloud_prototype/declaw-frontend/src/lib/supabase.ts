import { createClient } from '@supabase/supabase-js';

const supabaseUrl = import.meta.env.VITE_SUPABASE_URL || 'https://your-project.supabase.co';
const supabaseAnonKey = import.meta.env.VITE_SUPABASE_ANON_KEY || 'your-anon-key';

// Only nag in the Vite dev server — not during `vitest` (MODE === 'test').
if (import.meta.env.MODE === 'development') {
  const usingPlaceholder =
    !import.meta.env.VITE_SUPABASE_URL ||
    !import.meta.env.VITE_SUPABASE_ANON_KEY ||
    supabaseUrl.includes('your-project.supabase.co') ||
    supabaseAnonKey === 'your-anon-key';
  if (usingPlaceholder) {
    console.error(
      '[declaw] Supabase env missing or still using template defaults. Set VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY (see .env.example).',
    );
  }
}

export const supabase = createClient(supabaseUrl, supabaseAnonKey);
