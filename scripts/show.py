import json,sys
from pllex.formalize import _load_kp_units
from pllex.select import pilot_articles, block_text
blocks={b['unit']['n']:b for b in pilot_articles(_load_kp_units())}
rules=json.load(open('data/formalize/rules.json'))
for n in sys.argv[1:]:
    b=blocks[n]; print('=== ART',n,'\n',block_text(b)[:1800])
    for r in rules:
        if r['unit']==b['unit']['id']:
            print(' -',r['deontic'],r['actors'],'|',r['action'],'| cond',[c['key'] for c in r['conditions']],'| exc',r['exceptions'],'| dl',r['deadlines'])
