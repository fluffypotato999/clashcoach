// n8n Workflow B — "Format JSONL" node
// Converts Ollama Generate CoT output into ShareGPT-format JSONL lines
// ready for the Append to JSONL node (which reads item.json.line).
//
// Post-filter sanity checks applied per pair:
//   1. Non-empty question and answer
//   2. Non-empty think block (CoT required — pairs without reasoning are noise)
//   3. Answer ≥ 50 characters (very short answers add nothing useful)
//   4. Answer not a restatement of the question (word overlap < 70%)
//
// Deploy: run pipeline/patch_n8n_workflow_b.py on fluffy to push this to n8n.

const MIN_ANSWER_LENGTH = 50;
const MAX_RESTATEMENT_RATIO = 0.7;

// Common English stop-words excluded from the overlap calculation so that
// overlap is measured on meaningful content words only.
const STOP_WORDS = new Set([
  'the','a','an','is','are','was','were','be','been','being','have','has',
  'had','do','does','did','will','would','could','should','may','might',
  'can','to','of','in','on','at','for','with','by','from','that','this',
  'it','its','you','your','we','our','they','their','what','when','how',
  'why','which','who','and','or','but','if','then','so','as','up','out',
]);

function contentWords(str) {
  return str.toLowerCase().split(/\s+/).filter(w => w.length > 3 && !STOP_WORDS.has(w));
}

function restatementRatio(question, answer) {
  const qWords = new Set(contentWords(question));
  if (qWords.size === 0) return 0;
  const aWords = contentWords(answer);
  const overlap = aWords.filter(w => qWords.has(w)).length;
  return overlap / qWords.size;
}

const items = $input.all();
const results = [];
let skipped = 0;

for (const item of items) {
  const raw = item.json.message?.content || '';

  // Strip <think> wrapper if present — Qwen3.5 internal CoT, not the training CoT
  const afterThink = raw.includes('</think>')
    ? raw.slice(raw.lastIndexOf('</think>') + 8).trim()
    : raw.trim();

  // Parse JSON array (or single object fallback)
  let pairs = [];
  const arrMatch = afterThink.match(/\[[\s\S]*\]/);
  const objMatch = afterThink.match(/\{[\s\S]*\}/);
  if (arrMatch) {
    try { pairs = JSON.parse(arrMatch[0]); } catch (_) {}
  } else if (objMatch) {
    try { pairs = [JSON.parse(objMatch[0])]; } catch (_) {}
  }

  for (const p of pairs) {
    const question = (p.question || '').trim();
    const think    = (p.think    || '').trim();
    const answer   = (p.answer   || '').trim();

    // --- Sanity checks ---
    if (!question || !answer)                          { skipped++; continue; }
    if (!think)                                        { skipped++; continue; }
    if (answer.length < MIN_ANSWER_LENGTH)             { skipped++; continue; }
    if (restatementRatio(question, answer) > MAX_RESTATEMENT_RATIO) { skipped++; continue; }

    // Serialize the full ShareGPT record into item.json.line
    // (the Append to JSONL node reads this field verbatim and writes it as one line)
    results.push({
      json: {
        line: JSON.stringify({
          conversations: [
            { from: 'human', value: question },
            { from: 'gpt',   value: `<think>\n${think}\n</think>\n${answer}` },
          ],
        }),
      },
    });
  }
}

if (skipped > 0) {
  console.log(`[format-jsonl] Filtered ${skipped} low-quality pair(s)`);
}

return results;
