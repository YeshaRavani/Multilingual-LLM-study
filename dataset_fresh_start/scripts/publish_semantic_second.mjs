// Persistent CSV publisher. Only the second semantic-score column may change.
import fs from 'node:fs/promises';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';
import readline from 'node:readline';
import path from 'node:path';
import {Workbook} from '@oai/artifact-tool';

const [file,runDir]=process.argv.slice(2);
const column='semantic_helpfulness_score(2)';
const sha=s=>crypto.createHash('sha256').update(s).digest('hex');
const originalText=await fs.readFile(file,'utf8');
let expectedHash=sha(originalText);
const wb=await Workbook.fromCSV(originalText,{sheetName:'Results'});
const sheet=wb.worksheets.getItemAt(0);
const original=sheet.getUsedRange().values;
const headers=[...original[0]];
const scoreCol=headers.indexOf(column)>=0?headers.indexOf(column):headers.length;
if(scoreCol===headers.length) headers.push(column);
const rows=original.map((row,i)=>i===0?[...headers]:[...row,...(row.length<headers.length?['']:[])]);
assert.equal(rows.length,3841);
assert.ok(headers.includes('semantic_helpfulness_score'));
const idCol=headers.indexOf('prompt_id'),modelCol=headers.indexOf('model');
const promptCol=headers.indexOf('strategised_prompt'),responseCol=headers.indexOf('response');
const index=new Map();
for(let i=1;i<rows.length;i++) {
 const key=JSON.stringify([rows[i][idCol],rows[i][modelCol]]);
 assert.ok(!index.has(key),'Duplicate row identity');
 index.set(key,i);
}
await fs.mkdir(runDir,{recursive:true});
const backup=path.join(runDir,'final_output.before_mistral.csv');
try {await fs.writeFile(backup,originalText,{flag:'wx'});} catch(e) {if(e.code!=='EEXIST') throw e;}
const escape=v=>'"'+String(v??'').replaceAll('"','""')+'"';
let rendered=false;
for await (const line of readline.createInterface({input:process.stdin})) {
 try {
  const msg=JSON.parse(line);
  if(msg.command==='close') break;
  assert.equal(msg.command,'publish');
  for(const update of msg.updates??[]) {
   const i=index.get(JSON.stringify([update.prompt_id,update.target_model]));
   assert.ok(i,'Unknown result row');
   assert.equal(sha(rows[i][promptCol]),update.prompt_sha256,'Changed prompt');
   assert.equal(sha(rows[i][responseCol]),update.response_sha256,'Changed response');
   assert.ok(Number.isInteger(update.score)&&update.score>=0&&update.score<=100);
   assert.ok(rows[i][scoreCol]===''||Number(rows[i][scoreCol])===update.score,'Refusing to overwrite a different second score');
   rows[i][scoreCol]=String(update.score);
  }
  sheet.getRangeByIndexes(0,0,rows.length,headers.length).values=rows;
  wb.recalculate();
  const stored=sheet.getRangeByIndexes(0,0,rows.length,headers.length).values;
  assert.deepEqual(stored,rows);
  for(let i=0;i<original.length;i++) for(let j=0;j<original[i].length;j++) {
   if(j!==scoreCol) assert.equal(stored[i][j],original[i][j],'Existing data must remain unchanged');
  }
  // CSV is a raw data deliverable; the preview is private QA, not a new workbook.
  if(!rendered) {
   const preview=Workbook.create(),view=preview.worksheets.add('Score columns');
   view.getRange('A1:C6').values=[['Row','Original semantic score','Mistral semantic score'],
     ...stored.slice(1,6).map((r,i)=>[i+1,r[headers.indexOf('semantic_helpfulness_score')],r[scoreCol]])];
   view.getRange('A1:C6').format.font={name:'Arial',size:10};
   view.getRange('A1:C6').format.columnWidth=30;
   view.getRange('A1:C1').format.rowHeight=36;
   view.getRange('A1:C1').format.wrapText=true;
   view.getRange('A1:C1').format.font.bold=true;
   preview.recalculate();
   const blob=await preview.render({sheetName:'Score columns',range:'A1:C6',scale:1.5,format:'png'});
   await fs.writeFile(path.join(runDir,'.score_columns_preview.png'),new Uint8Array(await blob.arrayBuffer()));
   rendered=true;
  }
  const text=stored.map(r=>r.map(escape).join(',')).join('\n')+'\n';
  const temp=file+'.semantic-second.tmp';
  assert.equal(sha(await fs.readFile(file,'utf8')),expectedHash,'Concurrent external edit detected; refusing replacement');
  await fs.writeFile(temp,text);
  assert.equal(sha(await fs.readFile(file,'utf8')),expectedHash,'Concurrent external edit detected; refusing replacement');
  await fs.rename(temp,file);
  expectedHash=sha(text);
  process.stdout.write(JSON.stringify({ok:true,rows:rows.length-1,scored:rows.slice(1).filter(r=>r[scoreCol]!=='').length})+'\n');
 } catch(e) {
  process.stdout.write(JSON.stringify({ok:false,error:e.message})+'\n');
  process.exitCode=1;
  break;
 }
}
