import json,csv,sys,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
import cfg
D_=cfg.DELIVER
for p in cfg.PANELS:
    g=cfg.load(f'{p}_graph.json')
    with open(f'{D_}/{p}_wires.csv','w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f); w.writerow(['wire','gauge_awg','color','field_wire','end_a','end_b','more_ends','net','sheets','zones'])
        for x in g['wires']:
            ends=[(f"{e.get('device')}{'['+e['func']+']' if e.get('func') else ''}:{e.get('pin')}" if e['kind']!='junction' else f"junction:{e.get('net')}") for e in x['ends']]
            w.writerow([x['number'],x['gauge'],x['color'],'yes' if x['field'] else '',ends[0] if ends else '',ends[1] if len(ends)>1 else '',' | '.join(ends[2:]),x['net'],' '.join(map(str,sorted(set(x['sheets'])))),' '.join(x['zones'])])
    with open(f'{D_}/{p}_devices.csv','w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f); w.writerow(['tag','category','part_numbers','description','in_panel_bom','sheets','pins','functions','equipment_bom_models','on_pid','pdf_swallow_docs'])
        for t,d in sorted(g['devices'].items()):
            w.writerow([t,d['category'],' ; '.join(d.get('pn') or []),(d['bom'][0]['description'] if d.get('bom') else ''),'yes' if d['in_bom'] else '',' '.join(map(str,d['sheets'])),' '.join(d['pins']),' ; '.join(d['functions']),' ; '.join(d.get('models') or []),{True:'yes',False:'no',None:''}[d.get('on_pid')],' ; '.join(f"{x['doc_number'] or 'NOT UPLOADED'} {x['file']}" for x in d.get('datasheets',[]))])
    with open(f'{D_}/{p}_nets.csv','w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f); w.writerow(['net','name','signals','wires','pins','sheets'])
        for n in g['nets']:
            w.writerow([n['id'],n['name'],' '.join(n['signals']),' '.join(n['wires']),' | '.join(n['pins']),' '.join(map(str,n['sheets']))])
    v=cfg.load(f'{p}_validation.json') if os.path.exists(cfg.path(f'{p}_validation.json')) else dict(rows=[])
    with open(f'{D_}/{p}_fieldwiring_vs_asbuilt.csv','w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f); w.writerow(['wire','field_device','field_wiring_pdf_terminal','asbuilt_panel_end','asbuilt_field_end','field_wiring_gauge','asbuilt_gauge','status','field_wiring_page','field_wiring_ref'])
        for r in v['rows']:
            w.writerow([r['wire'],r['field_device'],r['fw_panel'],' | '.join(r.get('graph_panel',[])),' | '.join(r.get('graph_field',[])),r['fw_gauge'],r.get('graph_gauge',''),r['status'],r['fw_page'],r['fw_ref']])
    json.dump(g,open(f'{D_}/{p}_panel_graph.json','w',encoding='utf-8'),indent=1)
# load budget across panels
with open(f'{D_}/load_budget.csv','w',newline='',encoding='utf-8-sig') as f:
    w=csv.writer(f); w.writerow(['panel','breaker','rating_a','load_a','device','amps','basis','estimate','transient'])
    for p in cfg.PANELS:
        if not os.path.exists(cfg.path(f'{p}_dschecks.json')): continue
        ds=cfg.load(f'{p}_dschecks.json')
        for r in ds['ac_breakers']:
            for k,a in r['loads'].items(): w.writerow([p,r['breaker'],r['rating'],r['load'],k,a,'drawing FLA','',''])
        for r in ds['dc_breakers']:
            for i in r['items']: w.writerow([p,r['breaker'],r['rating'],r['load'],i['device'],i['amps'],i['basis'],'yes' if i['estimate'] else '','yes' if i.get('transient') else ''])
print('exported to',D_)
