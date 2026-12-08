import json,re,collections,unicodedata
from pllex.formalize import _load_kp_units
from pllex.select import pilot_articles, block_text
blocks=pilot_articles(_load_kp_units())
text={b['unit']['id']:block_text(b) for b in blocks}
rules=json.load(open('data/formalize/rules.json'))
def norm(s): return re.sub(r'\s+',' ',re.sub(r'[\*_`]','',s)).strip().casefold()
ok=0; bad=[]
for r in rules:
    q=norm(r['source']).rstrip('…. ')
    if q and q in norm(text[r['unit']]): ok+=1
    else: bad.append(r)
print('quotes verbatim in own article',ok,'/',len(rules)); 
for r in bad[:5]: print(' BAD',r['id'],repr(r['source'][:120]))
cit=[c for r in rules for c in r['citations']]; ex=[e for r in rules for e in r['exceptions']]
print('citations',len(cit),'exceptions',len(ex))
print('rules with conditions',sum(1 for r in rules if r['conditions']),'deadlines',sum(1 for r in rules if r['deadlines']))
per=collections.Counter(r['unit'] for r in rules)
print('articles w/o rules',[b['unit']['n'] for b in blocks if b['unit']['id'] not in per])
print('rules/article min/max',min(per.values()),max(per.values()))
print('total article chars',sum(len(t) for t in text.values()))
