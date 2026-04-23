const DEFAULT_ALLOWED_ORIGINS = [
  'https://app.declaw.fi',
  'https://declaw-fi.pages.dev',
  'https://coachroyale.gg',
];

const SYSTEM_PROMPT =
  'You are a Clash Royale game analyst. Provide concise, actionable insights. Keep responses under 150 words. Use bullet points.';

function parseAllowedOrigins(env) {
  const raw = (env && env.ALLOWED_ORIGINS) || '';
  const list = String(raw)
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
  return list.length > 0 ? list : DEFAULT_ALLOWED_ORIGINS;
}

function getCorsHeaders(request, env) {
  const allowedOrigins = parseAllowedOrigins(env);
  const origin = request.headers.get('Origin') || '';
  const allowedOrigin = allowedOrigins.includes(origin) ? origin : '';
  return {
    'Access-Control-Allow-Origin': allowedOrigin,
    'Access-Control-Allow-Methods': 'POST, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type',
    'Access-Control-Max-Age': '86400',
  };
}

function buildUserPrompt(prompt, playerData, type) {
  const context = playerData ? `\nPlayer data: ${JSON.stringify(playerData)}` : '';

  switch (type) {
    case 'quick_stats':
      return `Analyze these Clash Royale player stats and give a quick performance summary.${context}\n\n${prompt}`;
    case 'deck_tips':
      return `Give tactical tips for this Clash Royale deck and playstyle.${context}\n\n${prompt}`;
    case 'battle_summary':
      return `Summarize this Clash Royale battle and highlight key moments.${context}\n\n${prompt}`;
    default:
      return `${prompt}${context}`;
  }
}

export default {
  async fetch(request, env) {
    const corsHeaders = getCorsHeaders(request, env);

    if (request.method === 'OPTIONS') {
      return new Response(null, { status: 204, headers: corsHeaders });
    }

    if (request.method !== 'POST') {
      return new Response(JSON.stringify({ error: 'Method not allowed' }), {
        status: 405,
        headers: { ...corsHeaders, 'Content-Type': 'application/json' },
      });
    }

    try {
      const { prompt, playerData, type } = await request.json();

      if (!prompt) {
        return new Response(JSON.stringify({ error: 'Missing required field: prompt' }), {
          status: 400,
          headers: { ...corsHeaders, 'Content-Type': 'application/json' },
        });
      }

      const userMessage = buildUserPrompt(prompt, playerData, type);

      const result = await env.AI.run('@cf/qwen/qwen3-30b-a3b-fp8', {
        messages: [
          { role: 'system', content: SYSTEM_PROMPT },
          { role: 'user', content: userMessage },
        ],
        max_tokens: 512,
      });

      return new Response(JSON.stringify({ success: true, result: result.response }), {
        status: 200,
        headers: { ...corsHeaders, 'Content-Type': 'application/json' },
      });
    } catch (err) {
      return new Response(
        JSON.stringify({ error: 'Internal server error', message: err.message }),
        {
          status: 500,
          headers: { ...corsHeaders, 'Content-Type': 'application/json' },
        },
      );
    }
  },
};
