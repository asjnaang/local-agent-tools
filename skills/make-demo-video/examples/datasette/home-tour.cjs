// About 30 seconds at SPEED=1: the Datasette home page of the synthetic agent-sessions demo.
// Sample setup: see the datasette-demo README (pinned datasette, make_data.py, metadata.json).
module.exports = async (t) => {
  const { page } = t;
  await t.goto('/', { dwell: 0.5 });
  await t.title('Agent sessions in Datasette', 'A 30-second look at the home page', { dwell: 4 });
  await t.chapter('The home page', 'One database of synthetic agent sessions');
  await t.point(page.locator('h1'), { dwell: 3 });
  await t.point(page.locator('h2 a[href$="/agent_sessions"]'), { dwell: 3, label: 'The agent_sessions database' });
  await t.chapter('Its tables', 'Sessions and their tool calls');
  await t.sweep('a[href$="/agent_sessions/sessions"], a[href$="/agent_sessions/tool_calls"]', { dwell: 3 });
  await t.chapter('Open a table', 'Facets show where the sessions come from');
  await t.point(page.locator('a[href$="/agent_sessions/sessions"]'), { click: true, dwell: 3 });
  await t.point(page.locator('.facet-info').first(), { dwell: 4, label: 'Facets by agent, outcome and project' });
};
