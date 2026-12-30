#!/usr/bin/env node
'use strict';
// Standalone, local Agent CLI. Node.js 22.13+.
const fs = require('node:fs');
const path = require('node:path');

const usage = `ZIAN-Papers Zotero
node agent-cli.cjs status | doctor | themes | search TEXT [--limit N] [--offset N] | paper ITEM_KEY [--full]
用只读连接查询插件自己的 SQLite 库。默认数据目录 D:/zotero_data，可设置 ZOTERO_DATA_DIR。
doctor 检查数据库存在性、可读性及 WAL 状态。paper --full 返回完整研究字段。数据库状态不代表 Zotero 在线。`;
function invalid() {
  process.exitCode = 2;
  throw Error(usage);
}
function parsePosInt(v, fallback, min, max) {
  if (v === undefined) return fallback;
  if (!/^\d+$/.test(v)) invalid();
  const n = Number(v);
  if (!Number.isSafeInteger(n) || n < min || n > max) invalid();
  return n;
}
async function main(argv) {
  const [cmd, arg, ...rest] = argv;
  if (!cmd || cmd === '--help' || cmd === 'help') return console.log(usage);
  if (!['status','doctor','themes','search','paper'].includes(cmd)) invalid();
  if (['status','doctor','themes'].includes(cmd) && argv.length !== 1) invalid();
  const dataDir = process.env.ZOTERO_DATA_DIR || 'D:/zotero_data';
  const file = path.join(dataDir,'zian','zian-store.sqlite');
  if (cmd === 'doctor') {
    const exists = fs.existsSync(file);
    const walExists = fs.existsSync(file + '-wal');
    const shmExists = fs.existsSync(file + '-shm');
    const result = { dataDir, dbPath: file, exists, walExists, shmExists, hostOnline: null, note: 'SQLite 只读检查不代表 Zotero 桌面宿主正在运行' };
    if (!exists) { process.exitCode = 1; return result; }
    const {DatabaseSync} = require('node:sqlite');
    const db = new DatabaseSync(file,{readOnly:true});
    try {
      const check = db.prepare('PRAGMA quick_check').get();
      const counts = db.prepare("SELECT count(*) AS papers, count(nullif(summary,'')) AS summarized, (SELECT count(*) FROM zian_themes) AS themes FROM zian_papers WHERE coalesce(removed_at,'')=''").get();
      return { ...result, integrity: Object.values(check || {})[0] || 'unknown', counts };
    } finally { db.close(); }
  }
  const {DatabaseSync} = require('node:sqlite');
  const db = new DatabaseSync(file,{readOnly:true});
  try {
    if (cmd==='status') return db.prepare("SELECT count(*) AS papers, count(nullif(summary,'')) AS summarized, (SELECT count(*) FROM zian_themes) AS themes FROM zian_papers WHERE coalesce(removed_at,'')=''").get();
    if (cmd==='themes') return db.prepare('SELECT theme,paper_count,analysis_at FROM zian_themes ORDER BY theme').all();
    if (!arg || !arg.trim()) invalid();
    if (cmd==='search') {
      let limit = 100, offset = 0, paged = false;
      for (let i = 0; i < rest.length; i += 2) {
        const k = rest[i], v = rest[i+1];
        if (k === '--limit') { limit = parsePosInt(v, 100, 1, 500); paged = true; }
        else if (k === '--offset') { offset = parsePosInt(v, 0, 0, 1000000); paged = true; }
        else invalid();
      }
      const where = "coalesce(removed_at,'')='' AND instr(lower(coalesce(title,'')||' '||coalesce(theme,'')||' '||coalesce(doi,'')),lower(?))>0";
      const rows = db.prepare(`SELECT item_key,title,year,theme FROM zian_papers WHERE ${where} ORDER BY updated_at DESC LIMIT ? OFFSET ?`).all(arg, limit, offset);
      if (!paged) return rows;
      const total = db.prepare(`SELECT count(*) AS n FROM zian_papers WHERE ${where}`).get(arg).n;
      return { total, offset, limit, rows };
    }
    const full = rest.length === 1 && rest[0] === '--full';
    if (rest.length > 0 && !full) invalid();
    const cols = full
      ? 'item_key,library_id,arxiv_id,title,authors,year,venue,doi,published_date,pdf_url,keywords,abstract,citation_count,influential_citation_count,theme,core_question,manual_phenomena,manual_solutions,ai_phenomena,ai_method_solutions,summary,extraction_json,summary_provider,summary_model,summary_at,note_html_at,updated_at'
      : 'item_key,title,doi,theme,abstract,core_question,summary';
    const item = db.prepare(`SELECT ${cols} FROM zian_papers WHERE item_key=? AND coalesce(removed_at,'')=''`).get(arg);
    if(!item) throw Error('未找到论文');
    return item;
  } finally { db.close(); }
}
main(process.argv.slice(2)).then(data=>{
  if (data !== undefined) console.log(JSON.stringify(data));
}).catch(error=>{
  process.exitCode ||= 1;
  console.error(JSON.stringify({error:error.cause?.code || error.message}));
});
