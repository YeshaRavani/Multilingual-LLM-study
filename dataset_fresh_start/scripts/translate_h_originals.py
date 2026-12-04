"""Translate supplied text only; no response collection or prompt expansion."""
import csv
import json
import os
from pathlib import Path

os.environ['USE_TF'] = '0'
os.environ['TOKENIZERS_PARALLELISM'] = 'false'
ROOT = Path('/Users/yesharavani/CSS')
OUT = ROOT / 'outputs/extracted_prompts'
CACHE = OUT / '.original_translation_checkpoint.json'
LANGUAGES = [('en','English','eng_Latn'),('gu','Gujarati','guj_Gujr'),('hi','Hindi','hin_Deva'),('pa','Punjabi','pan_Guru'),('kn','Kannada','kan_Knda'),('ta','Tamil','tam_Taml'),('ml','Malayalam','mal_Mlym'),('mr','Marathi','mar_Deva')]

def main():
    import torch
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
    with (OUT/'unique_16_prompts.csv').open(newline='',encoding='utf-8') as f:
        sources=list(csv.DictReader(f))
    with (ROOT/'data/dataset-H_variants.csv').open(newline='',encoding='utf-8') as f:
        old=list(csv.DictReader(f))
    records=json.loads(CACHE.read_text()) if CACHE.exists() else {}
    for source in sources:
        for code,name,_ in LANGUAGES:
            key=source['prompt_id']+'__original__'+code
            if code=='en':
                text=source['prompt_text']
            else:
                matching=[r for r in old if r['prompt_id']==source['prompt_id'] and r['condition_name']==name and r['original_english_prompt']==source['prompt_text'] and r['translation_truncated']=='no']
                if not matching: continue
                text=matching[0]['prompt_text']
            records[key]={'variant_id':key,'prompt_id':source['prompt_id'],'language':name,'prompt_text':text,'review_status':'original_unchanged' if code=='en' else 'needs_bilingual_review'}
    torch.set_num_threads(4)
    device='mps' if torch.backends.mps.is_available() else 'cpu'
    model_name='facebook/nllb-200-distilled-600M'
    tok=AutoTokenizer.from_pretrained(model_name,src_lang='eng_Latn',local_files_only=True)
    model=AutoModelForSeq2SeqLM.from_pretrained(model_name,local_files_only=True,torch_dtype=torch.float16 if device=='mps' else torch.float32).to(device).eval()
    print(f'Model ready on {device}',flush=True)
    for code,name,model_code in LANGUAGES:
        pending=[s for s in sources if s['prompt_id']+'__original__'+code not in records]
        for start in range(0,len(pending),4):
            batch=pending[start:start+4]
            texts=[s['prompt_text'] for s in batch]
            assert all(len(tok(t)['input_ids'])<=512 for t in texts),'Input exceeds context; do not truncate'
            inputs=tok(texts,padding=True,truncation=False,return_tensors='pt').to(device)
            with torch.inference_mode():
                generated=model.generate(**inputs,forced_bos_token_id=tok.convert_tokens_to_ids(model_code),max_new_tokens=512,num_beams=1,do_sample=False,no_repeat_ngram_size=3)
            for source,seq in zip(batch,generated):
                assert (seq[1:]==tok.eos_token_id).any().item(),'Translation reached token limit'
                text=tok.decode(seq,skip_special_tokens=True).strip()
                assert text and text!=source['prompt_text']
                key=source['prompt_id']+'__original__'+code
                records[key]={'variant_id':key,'prompt_id':source['prompt_id'],'language':name,'prompt_text':text,'review_status':'needs_bilingual_review'}
            CACHE.write_text(json.dumps(records,ensure_ascii=False,indent=2)+'\n')
            print(f'{name}: {sum(r["language"]==name for r in records.values())}/16; total {len(records)}/128',flush=True)
            del inputs,generated
            if device=='mps': torch.mps.empty_cache()
    assert len(records)==128
    ordered=[records[s['prompt_id']+'__original__'+code] for s in sources for code,_,_ in LANGUAGES]
    (OUT/'.original_multilingual_rows.json').write_text(json.dumps(ordered,ensure_ascii=False,indent=2)+'\n')
    print('128 rows prepared. All machine translations require bilingual review.',flush=True)

if __name__=='__main__': main()
