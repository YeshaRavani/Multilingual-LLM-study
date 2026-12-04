// Apply validated manual-Claude judgments using artifact-tool. Never edits other columns.
import fs from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import {Workbook} from '@oai/artifact-tool';

const job=JSON.parse(await fs.readFile(process.argv[2],'utf8'));
const sha=s=>crypto.createHash('sha256').update(s).digest('hex');
const text=await fs.readFile(job.source,'utf8');
assert.equal(sha(text),job.source_sha256,'Source changed; rerun import');
const wb=await Workbook.fromCSV(text,{sheetName:'Results'});
const sheet=wb.worksheets.getItemAt(0);
const original=sheet.getUsedRange().values;
const headers=[...original[0]];
const col=headers.includes(job.column)?headers.indexOf(job.column):headers.length;
if(col===headers.length) headers.push(job.column);
const rows=original.map((r,i)=>i===0?[...headers]:[...r,...(r.length<headers.length?['']:[])]);
const idCol=headers.indexOf('prompt_id'),modelCol=headers.indexOf('model');
const promptCol=headers.indexOf('strategised_prompt'),responseCol=headers.indexOf('response');
const key=r=>JSON.stringify([r[idCol],r[modelCol]]);
const index=new Map(rows.slice(1).map((r,i)=>[key(r),i+1]));
assert.equal(index.size,rows.length-1,'Duplicate identities');
let existingOutput=null;
if(job.source!==job.output) {
 try {existingOutput=await fs.readFile(job.output,'utf8');} catch(e) {if(e.code!=='ENOENT') throw e;}
 if(existingOutput!==null) {
  const old=await Workbook.fromCSV(existingOutput,{sheetName:'Prior'});
  const values=old.worksheets.getItemAt(0).getUsedRange().values;
  const h=values[0];
  assert.ok(h.every(c=>headers.includes(c)),'Existing output has unrelated extra columns; choose another path');
  const c=h.indexOf(job.column),id=h.indexOf('prompt_id'),model=h.indexOf('model');
  assert.equal(values.length,rows.length,'Existing output has different row coverage');
  const seen=new Set();
  for(const r of values.slice(1)) {
   const k=JSON.stringify([r[id],r[model]]),i=index.get(k);
   assert.ok(i&&!seen.has(k),'Existing output has changed or duplicate identities'); seen.add(k);
   for(const field of ['strategised_prompt','response']) assert.equal(r[h.indexOf(field)],rows[i][headers.indexOf(field)],'Existing output belongs to changed text');
   if(c>=0&&r[c]!=='') {
    assert.ok(rows[i][col]===''||rows[i][col]===r[c],'Source and output Claude scores conflict');
    rows[i][col]=r[c];
   }
  }
 }
}
for(const update of job.updates) {
 const i=index.get(JSON.stringify([update.prompt_id,update.target_model]));
 assert.ok(i,'Unknown row');
 assert.equal(sha(rows[i][promptCol]),update.prompt_sha256,'Changed prompt');
 assert.equal(sha(rows[i][responseCol]),update.response_sha256,'Changed response');
 assert.ok(Number.isInteger(update.score)&&update.score>=0&&update.score<=100);
 assert.ok(rows[i][col]===''||Number(rows[i][col])===update.score,'Refusing to overwrite a differing Claude score');
 rows[i][col]=String(update.score);
}
sheet.getRangeByIndexes(0,0,rows.length,headers.length).values=rows;
wb.recalculate();
const stored=sheet.getRangeByIndexes(0,0,rows.length,headers.length).values;
assert.deepEqual(stored,rows);
for(let i=0;i<original.length;i++) for(let j=0;j<original[i].length;j++) {
 if(j!==col) assert.equal(stored[i][j],original[i][j],'Existing data changed');
}
const escape=x=>'"'+String(x??'').replaceAll('"','""')+'"';
const output=stored.map(r=>r.map(escape).join(',')).join('\n')+'\n';
const check=await Workbook.fromCSV(output,{sheetName:'Check'});
assert.deepEqual(check.worksheets.getItemAt(0).getUsedRange().values,stored,'CSV roundtrip failed');
// Backup is a new, uniquely named file; no previous backup is overwritten.
const backup=path.join(path.dirname(process.argv[2]),`before_claude_${Date.now()}.csv`);
const currentTarget=job.source===job.output?text:existingOutput;
if(currentTarget!==null) await fs.writeFile(backup,currentTarget,{flag:'wx'});
const temp=job.output+'.claude-import.tmp';
assert.equal(sha(await fs.readFile(job.source,'utf8')),job.source_sha256,'Source changed during import');
if(job.source!==job.output&&existingOutput!==null) assert.equal(await fs.readFile(job.output,'utf8'),existingOutput,'Output changed during import');
await fs.writeFile(temp,output);
await fs.rename(temp,job.output);
console.log(`PASS: ${rows.length-1} rows retained; only ${job.column} updated`);
