import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
import {Workbook} from '@oai/artifact-tool';
const dir='/Users/yesharavani/CSS/outputs/extracted_prompts';
const records=JSON.parse(await fs.readFile(dir+'/.original_multilingual_rows.json','utf8'));
const columns=['variant_id','prompt_id','language','prompt_text','review_status'];
assert.equal(records.length,128);
assert.equal(new Set(records.map(r=>r.variant_id)).size,128);
assert.equal(new Set(records.map(r=>r.prompt_id)).size,16);
for(const language of new Set(records.map(r=>r.language))) assert.equal(records.filter(r=>r.language===language).length,16);
const original=await Workbook.fromCSV(await fs.readFile(dir+'/unique_16_prompts.csv','utf8'),{sheetName:'Original'});
const originals=new Map(original.worksheets.getItemAt(0).getUsedRange().values.slice(1));
for(const r of records) {
 assert.ok(r.prompt_text.trim());
 if(r.language==='English') assert.equal(r.prompt_text,originals.get(r.prompt_id));
}
const rows=[columns,...records.map(r=>columns.map(c=>r[c]))];
const wb=Workbook.create(), sheet=wb.worksheets.add('Prompts');
sheet.getRange('A1:E129').values=rows;
wb.recalculate();
const values=sheet.getRange('A1:E129').values;
assert.deepEqual(values,rows);
const escape=v=>'"'+String(v).replaceAll('"','""')+'"';
const file=dir+'/dataset_H_original_multilingual.csv';
await fs.writeFile(file,values.map(r=>r.map(escape).join(',')).join('\n')+'\n');
const check=await Workbook.fromCSV(await fs.readFile(file,'utf8'),{sheetName:'Check'});
assert.deepEqual(check.worksheets.getItemAt(0).getUsedRange().values,rows);
console.log('PASS: 128 rows, 16 IDs, 8 languages, unchanged English originals. '+file);
