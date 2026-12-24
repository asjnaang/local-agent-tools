// UI suite fixture: a plugin panel whose only effect is the report.json it writes into the open folder.
const vscode = require('vscode');
const HTML = `<!doctype html><meta charset="utf-8"><title>Report Builder</title>
<label>Title <input id="title"></label>
<details><summary>More options</summary>
<label>Format <select id="format"><option>pdf</option><option>csv</option><option>html</option></select></label>
<label><input type="checkbox" id="drafts"> Include drafts</label></details>
<button id="go">Write report</button><p role="status" id="said"></p>
<script>const api = acquireVsCodeApi(), at = id => document.getElementById(id);
at('go').onclick = () => api.postMessage({title: at('title').value, format: at('format').value, drafts: at('drafts').checked});
window.onmessage = e => { at('said').textContent = e.data; };</script>`;
exports.activate = context => context.subscriptions.push(vscode.window.registerWebviewViewProvider('uiSuite.panel', {
  resolveWebviewView(view) {
    view.webview.options = {enableScripts: true};
    view.webview.html = HTML;
    view.webview.onDidReceiveMessage(async report => {
      const file = vscode.Uri.joinPath(vscode.workspace.workspaceFolders[0].uri, 'report.json');
      await vscode.workspace.fs.writeFile(file, Buffer.from(JSON.stringify(report)));
      view.webview.postMessage('Report written');
    });
  }
}));
