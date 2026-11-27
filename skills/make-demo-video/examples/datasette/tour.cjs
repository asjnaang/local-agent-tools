// Full Datasette tour, about 8.5 minutes at SPEED=1 and 11 at SPEED=1.3, over the synthetic agent-sessions demo database.
// Every dwell leaves room for narration; SPEED scales them all. Selectors come from the served HTML.
const SESSIONS = '/agent_sessions/sessions';
const SQL = 'select agent, count(*) as sessions, round(avg(cache_hit_pct), 1) as cache_pct\n'
  + 'from sessions group by agent order by cache_pct desc';

module.exports = async (t) => {
  const { page } = t;
  const facet = (col, value) => page.locator(`.facet-agent_sessions-sessions-${col} li a`, { hasText: value });

  await t.goto('/', { dwell: 0.5 });
  await t.title('Exploring agent sessions with Datasette',
    'Browse, filter, query and chart a SQLite database from the browser. All data is synthetic.', { dwell: 8 });

  await t.chapter('One database, two tables', 'Datasette turns a SQLite file into a website');
  await t.point('h1', { dwell: 6 });
  await t.point('h2 a[href$="/agent_sessions"]', { dwell: 6, label: 'agent_sessions.db', sub: '400 sessions and 8,506 tool calls' });
  await t.sweep(`a[href$="${SESSIONS}"], a[href$="/agent_sessions/tool_calls"]`, { dwell: 6 });

  await t.chapter('The sessions table', 'Every row is one coding-agent session');
  await t.point(`a[href$="${SESSIONS}"]`, { click: true, dwell: 4 });
  await t.expect('table.rows-and-columns', 'the sessions table');
  await t.point('h3', { dwell: 6, label: 'Row count and current sort' });
  await t.sweep('table.rows-and-columns th', { max: 11, dwell: 2.6 });
  await t.point('table.rows-and-columns th a:text-is("minutes")', { click: true, dwell: 6, label: 'Click a column to sort by it' });
  await t.scroll(500); await t.wait(5); await t.scroll(-500);

  await t.chapter('Facets', 'Counts per value, one click to filter');
  await t.goto(SESSIONS, { dwell: 2 });
  await t.sweep('.facet-info-name', { max: 3, dwell: 5 });
  await t.sweep('.facet-agent_sessions-sessions-agent li a', { max: 4, dwell: 3 });
  await t.point(facet('agent', 'claude'), { click: true, dwell: 6, label: 'Filter to one agent' });
  await t.point(facet('outcome', 'done'), { click: true, dwell: 6, label: 'Facets combine', sub: 'claude sessions that finished' });
  await t.point('h3', { dwell: 6 });

  await t.chapter('Filters', 'Any column, any operator');
  await t.goto(SESSIONS, { dwell: 2 });
  await t.select(page.locator('.filters select[name="_filter_column"]').last(), 'minutes', { label: 'Pick a column' });
  await t.select(page.locator('.filters select[name="_filter_op"]').last(), 'gt', { label: 'Pick an operator' });
  await t.type(page.locator('.filters input.filter-value').last(), '60', { dwell: 2 });
  await t.point('.filters input[value="Apply"]', { click: true, dwell: 6, label: 'Sessions longer than an hour' });
  await t.expect('table.rows-and-columns', 'filtered rows');
  await t.point('.suggested-facets a:text-is("model")', { click: true, dwell: 6, label: 'Suggested facets', sub: 'one click adds another facet' });
  await t.scroll(400); await t.wait(5); await t.scroll(-400);

  await t.chapter('A single row', 'Every row has its own page and URL');
  await t.goto(`${SESSIONS}/21`, { dwell: 4 });
  await t.point('h1', { dwell: 5 });
  await t.sweep('table.rows-and-columns th', { max: 11, dwell: 2.2 });
  await t.point('a[href*="tool_calls"]', { dwell: 5, label: 'Links from other tables', sub: 'the tool calls of this session' });
  await t.point('a[href*="tool_calls"]', { click: true, dwell: 5 });
  await t.expect('table.rows-and-columns', 'tool calls of session 21');

  await t.chapter('Tool calls', 'Which tools ran locally, and how much output they made');
  await t.goto('/agent_sessions/tool_calls', { dwell: 3 });
  await t.sweep('.facet-info-name', { max: 2, dwell: 5 });
  await t.sweep('.facet-agent_sessions-tool_calls-tool li a', { max: 6, dwell: 2.6 });
  await t.point(page.locator('.facet-agent_sessions-tool_calls-runs_local li a', { hasText: '1' }), { click: true, dwell: 6, label: 'Only calls that ran on the machine' });
  await t.scroll(600); await t.wait(5); await t.scroll(-600);

  await t.chapter('Custom SQL', 'Write any read-only query in the browser');
  await t.goto('/agent_sessions', { dwell: 3 });
  await t.point('h3', { dwell: 4, label: 'The SQL editor' });
  await t.type('.CodeMirror', SQL, { dwell: 4 });
  await t.point('input[value="Run SQL"]', { click: true, dwell: 4 });
  await t.expect('table.rows-and-columns', 'SQL result table');
  await t.sweep('table.rows-and-columns tbody tr', { max: 4, dwell: 3.5 });
  await t.point('.CodeMirror', { dwell: 5, label: 'The query lives in the URL', sub: 'so it can be shared or bookmarked' });

  await t.chapter('Saved queries', 'Named queries from metadata.json');
  await t.goto('/agent_sessions', { dwell: 2 });
  await t.point('h2#queries', { dwell: 4 });
  await t.point('a[href$="/local_share_by_agent"]', { click: true, dwell: 5 });
  await t.expect('table.rows-and-columns', 'saved query result');
  await t.sweep('table.rows-and-columns tbody tr', { max: 4, dwell: 4 });

  await t.chapter('Charts', 'The datasette-vega plugin charts any result');
  await t.point('button:text-is("Show charting options")', { click: true, dwell: 3 });
  await t.point('label:text-is("Bar")', { click: true, dwell: 2.5, label: 'Bar chart' });
  await t.select('select[name="x_column"]', 'agent', { label: 'X: agent' });
  await t.select('select[name="x_type"]', 'nominal');
  await t.select('select[name="y_column"]', 'local_pct', { label: 'Y: share of output kept local' });
  await t.select('select[name="y_type"]', 'quantitative');
  await t.expect('[class*="vega"] canvas, [class*="vega"] svg.marks', 'the chart');
  await t.point('[class*="vega"] canvas, [class*="vega"] svg.marks', { dwell: 10, label: 'Gemini keeps the most output local in this data' });

  await t.chapter('Export and the JSON API', 'Every page is also data');
  await t.point('a:text-is("json")', { dwell: 4, label: 'JSON and CSV links on every table and query' });
  await t.point('a:text-is("CSV")', { dwell: 4 });
  await t.goto('/agent_sessions/local_share_by_agent.json?_shape=array', { dwell: 10 });
  await t.note('The same result as a JSON array: add ?_shape=array to any URL');
  await t.wait(6);
  await t.goto(`${SESSIONS}.json?agent=grok&_size=3&_shape=array`, { dwell: 3 });
  await t.note('Filters work in the API too: agent=grok, first 3 rows');
  await t.wait(10);

  await t.chapter('Plugins and settings', 'Introspection pages under /-/');
  await t.goto('/-/plugins', { dwell: 3 });
  await t.point('pre', { dwell: 8, label: 'Installed plugins', sub: 'pinned with hashes in the sample folder' });
  await t.goto('/-/settings', { dwell: 3 });
  await t.point('pre', { dwell: 8, label: 'Server settings' });
  await t.goto('/-/versions', { dwell: 3 });
  await t.point('pre', { dwell: 6, label: 'Versions of Datasette, Python and SQLite' });

  await t.goto('/', { dwell: 1 });
  await t.title('That was Datasette', 'Tables, facets, filters, SQL, charts and a JSON API from one SQLite file', { dwell: 8 });
};
