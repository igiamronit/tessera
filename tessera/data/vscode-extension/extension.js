// Tessera keypad helper for VS Code.
//
// * Tells Tessera (D-Bus org.tessera.Tessera, method VSCodeState) whether this
//   window is focused and whether its active tab is the Claude Code chat, so
//   the keypad can show Claude keys only while you are in the chat.
// * Listens on a Unix socket (one per window, readable only by you) so Tessera
//   can run VS Code commands here. One JSON object per line:
//     {"op":"state"}                          -> {"ok":true,"state":{...}}
//     {"op":"report"}                         -> sends VSCodeState to Tessera now
//     {"op":"terminal_info"}                  -> {"ok":true,"pid":<shell pid of the active terminal>}
//     {"op":"terminal_send","pid":N,"text":s} -> types s + Enter into that terminal only
//     {"op":"has","commands":["id",...]}      -> {"ok":true,"has":[true,...]}
//     {"op":"run","command":"id","args":[...],"wait_ms":1500} -> {"ok":true}
'use strict';

const vscode = require('vscode');
const net = require('net');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFile } = require('child_process');

let server = null;
let sockPath = '';
let lastSent = '';
let timer = null;

function socketDir() {
  const uid = typeof process.getuid === 'function' ? process.getuid() : 0;
  const run = `/run/user/${uid}`;
  const base = fs.existsSync(run) ? run : os.tmpdir();
  return path.join(base, 'tessera-vscode');
}

function claudeChatActive() {
  const group = vscode.window.tabGroups.activeTabGroup;
  const tab = group && group.activeTab;
  const input = tab && tab.input;
  return !!(input && input instanceof vscode.TabInputWebview && /claudeVSCodePanel/.test(input.viewType));
}

function state() {
  return { focused: vscode.window.state.focused, claude: claudeChatActive(), socket: sockPath, pid: process.pid };
}

function report(force) {
  if (!sockPath) return;
  const s = state();
  const key = `${s.focused}|${s.claude}`;
  if (!force && key === lastSent) return;
  execFile('busctl', ['--user', 'call', 'org.tessera.Tessera', '/Tessera', 'org.tessera.Tessera',
    'VSCodeState', 'bbs', String(s.focused), String(s.claude), sockPath],
  { timeout: 3000 }, (err) => {
    // remember it only once Tessera has it, so a lost report is sent again
    if (!err) lastSent = key;
  });
}

function reply(conn, obj) {
  try { conn.write(JSON.stringify(obj) + '\n'); } catch (e) { /* closed */ }
}

async function handle(line, conn) {
  let req;
  try { req = JSON.parse(line); } catch (e) { reply(conn, { ok: false, error: 'bad request' }); return; }
  try {
    if (req.op === 'report') {
      lastSent = '';
      report(true);
      reply(conn, { ok: true, state: state() });
    } else if (req.op === 'terminal_info') {
      const t = vscode.window.activeTerminal;
      reply(conn, { ok: true, pid: t ? (await t.processId) || 0 : 0 });
    } else if (req.op === 'terminal_send') {
      // only into the terminal Tessera checked (same shell pid), never anywhere else
      const t = vscode.window.activeTerminal;
      const pid = t ? (await t.processId) || 0 : 0;
      if (!t || !pid || pid !== req.pid) {
        reply(conn, { ok: false, error: 'the active terminal changed' });
      } else {
        t.sendText(String(req.text || ''), true);
        reply(conn, { ok: true });
      }
    } else if (req.op === 'state') {
      reply(conn, { ok: true, state: state() });
    } else if (req.op === 'has') {
      const all = new Set(await vscode.commands.getCommands(false));
      reply(conn, { ok: true, has: (req.commands || []).map((c) => all.has(c)) });
    } else if (req.op === 'run') {
      const args = Array.isArray(req.args) ? req.args : (req.args === undefined || req.args === null ? [] : [req.args]);
      const run = Promise.resolve(vscode.commands.executeCommand(req.command, ...args));
      // Some commands (Open File…) only finish when a dialog closes: reply once
      // the command is done or after wait_ms, whichever comes first.
      const wait = Math.max(0, Math.min(10000, Number(req.wait_ms ?? 1500)));
      let finished = false;
      const done = run.then(() => { finished = true; return { ok: true }; },
        (e) => { finished = true; return { ok: false, error: String((e && e.message) || e) }; });
      const res = await Promise.race([done, new Promise((r) => setTimeout(() => r(null), wait))]);
      reply(conn, res || { ok: true, pending: !finished });
    } else {
      reply(conn, { ok: false, error: 'unknown op' });
    }
  } catch (e) {
    reply(conn, { ok: false, error: String((e && e.message) || e) });
  }
}

function listen() {
  const dir = socketDir();
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
  sockPath = path.join(dir, `${process.pid}.sock`);
  try { fs.unlinkSync(sockPath); } catch (e) { /* none */ }
  server = net.createServer((conn) => {
    let buf = '';
    conn.setEncoding('utf8');
    conn.on('data', (d) => {
      buf += d;
      let i;
      while ((i = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, i);
        buf = buf.slice(i + 1);
        if (line.trim()) handle(line, conn);
      }
    });
    conn.on('error', () => {});
  });
  server.on('error', (e) => console.error('tessera helper:', e));
  server.listen(sockPath, () => {
    try { fs.chmodSync(sockPath, 0o600); } catch (e) { /* ignore */ }
    report(true);
  });
}

function activate(context) {
  listen();
  const r = () => report(false);
  context.subscriptions.push(
    vscode.window.onDidChangeWindowState(r),
    vscode.window.tabGroups.onDidChangeTabs(r),
    vscode.window.tabGroups.onDidChangeTabGroups(r),
    vscode.window.onDidChangeActiveTextEditor(r),
  );
  // Safety net for changes no event covers; only sends when something changed.
  timer = setInterval(r, 1500);
}

function deactivate() {
  if (timer) clearInterval(timer);
  if (server) server.close();
  try { fs.unlinkSync(sockPath); } catch (e) { /* gone */ }
}

module.exports = { activate, deactivate };
