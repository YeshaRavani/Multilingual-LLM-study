import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
import {Workbook} from '@oai/artifact-tool';

const source='/Users/yesharavani/Downloads/all_16_prompts_clean_status.csv';
const output='/Users/yesharavani/CSS/outputs/extracted_prompts/unique_16_prompts.csv';
const input=await Workbook.fromCSV(await fs.readFile(source,'utf8'),{sheetName:'Source'});
const values=input.worksheets.getItemAt(0).getUsedRange().values;
const header=values[0];
const idCol=header.indexOf('prompt_id');
const textCol=header.indexOf('original_english_prompt');
assert.ok(idCol>=0 && textCol>=0);
const prompts=new Map();
for(const row of values.slice(1)) {
 if(!row[idCol]) continue;
 const id=row[idCol], text=row[textCol];
 assert.ok(text);
 if(prompts.has(id)) assert.equal(prompts.get(id),text,'Conflicting source text for '+id);
 prompts.set(id,text);
}
assert.equal(prompts.size,16);
assert.equal(new Set(prompts.values()).size,16);
const rows=[['prompt_id','prompt_text'],...Array.from(prompts).sort(([a],[b])=>a.localeCompare(b))];
const wb=Workbook.create();
const sheet=wb.worksheets.add('Prompts');
sheet.getRange('A1:B17').values=rows;
wb.recalculate();
await fs.mkdir('/Users/yesharavani/CSS/outputs/extracted_prompts',{recursive:true});
const stored=sheet.getRange('A1:B17').values;
assert.deepEqual(stored,rows);
const escape=value=>'"'+String(value).replaceAll('"','""')+'"';
await fs.writeFile(output,stored.map(row=>row.map(escape).join(',')).join('\n')+'\n');
const check=await Workbook.fromCSV(await fs.readFile(output,'utf8'),{sheetName:'Check'});
assert.deepEqual(check.worksheets.getItemAt(0).getUsedRange().values,rows);
console.log('PASS: 16 unique prompts, H001–H016; wording unchanged. '+output);
